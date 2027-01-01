# -*- coding: utf-8 -*-
"""Keeps Kodi's video library in step with Silo's movie and TV libraries.

A sync pages each library's catalog cards (cheap: up to 200 per request) and
compares each card's fingerprint with the one stored when it was last written.
Only new or changed titles are fetched in full; a card whose title is
unchanged but whose watch state moved only updates Kodi's playcount and
resume point. Titles that left Silo are removed from Kodi.
"""
import hashlib
import json
import os
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from contextlib import contextmanager
from urllib.parse import quote, urlencode
from concurrent.futures import ThreadPoolExecutor

from . import aftercredits, fileio, mapping
from .api import ApiError, SignedOut
from .kodidb import COLLECTION_TAG

# meta key prefix: a title's details_fingerprint as last written by resync_item (quiet_unless_shown_changed)
DETAILS_KEY = 'details:'
# meta key prefix: a movie library whose films have been written with their Dolby Vision profile
# in its current form (v2: with the compatibility number, 7.6; v3: badges kept without it, as
# Skyline adds the profile only when its option is on); a new form writes them once more
DV_BACKFILL = 'dv_profile_v3:'
# meta key: Dolby Vision episodes whose details name no profile (fill_episode_profiles)
DV_NONE = 'dv_none'
# meta key: what the season bookkeeping of 0.67.0 and before left was repaired, once (repair_seasons)
SEASONS_REPAIRED = 'seasons_repaired'
# meta key: the films and shows written before their trailers were, still to get one (fill_trailers)
TRAILERS_LEFT = 'trailers_left'
# meta key: the shows written before their taglines were, still to get one (fill_taglines)
TAGLINES_LEFT = 'taglines_left'
EPISODE_DV_BATCH = 100  # episodes' details fetched and written per transaction
EPISODE_DV_PAUSE = 2  # seconds between batches: about 3,800 details at once met Silo's rate limit

MOVIE_LIBRARY_TYPES = ('movies', 'mixed')
SHOW_LIBRARY_TYPES = ('series', 'tv', 'tvshows', 'mixed')
# A library page: the libraries whose rows it shows, and Kodi's kind for its titles.
LIBRARY_PAGES = OrderedDict([('movies', (MOVIE_LIBRARY_TYPES, 'movie')), ('series', (SHOW_LIBRARY_TYPES, 'tvshow'))])
LIBRARY_ROWS = 8  # the rows a skin has slots for on one (Skyline's PAGE_ROWS)
# Silo's "Because you enjoy ..." rows (SiloClient.tastes), which only its For You page has: each is of films
# and shows alike, so Movies gets its films and Shows its shows.
TASTE = 'taste:'  # + the taste's key, then Kodi's kind: such a row's id
TASTE_TYPE = 'because_you_enjoy'
TASTE_ROWS = 2  # on a page, at most
TASTE_TITLES = 10  # a page's share of a taste is a row from this many
# Titles, and seasons, written per transaction: each commit to Kodi's
# database cost the SHIELD about a third of a second, so fewer is faster.
BATCH = 50
BOX_SET_CHECKS = 400  # films a sync asks Silo about, at most
BOX_SET_RECHECK = 24 * 3600  # seconds until a film is asked about again
SEASON_BATCH = 50
FETCH_WORKERS = 4
# Silo's cards a scan reads between its checks for the service stopping
# (scanning): each costs a lookup in the add-on's database.
SCAN_CHECK = 100
# Meta: the "library id:type" pairs whose labels were checked against a
# title's best copy (relabel). Before 0.18.1 a title with a 1080p and a 4K
# copy was written from the first one Silo listed, often the 1080p one.
RELABELLED = 'relabelled_best_copy'
UHD_WIDTH = 3000  # Kodi's stored width at or above this is a 4K label


# Rows about what to watch next: a show card there means its next episode.
NEXT_EPISODE_SECTIONS = ('continue_watching', 'next_up', 'next_in_series')


def collection_cards(tab):
    """A library's Collections tab as [{'id', 'title', 'poster', 'count'}], in
    Silo's order: grouped collections first (by group), then the ungrouped."""
    by_id = {c.get('id'): c for c in tab.get('collections') or []}
    ordered = []
    for group in tab.get('groups') or []:
        ordered += group.get('collections') or []
    ordered += (tab.get('ungrouped') or {}).get('collections') or []
    if not ordered:
        ordered = tab.get('collections') or []
    cards, seen = [], set()
    for card in ordered:
        if card.get('id') in seen or not card.get('item_count'):
            continue
        seen.add(card.get('id'))
        full = by_id.get(card.get('id'), card)
        cards.append({'id': card['id'], 'title': card.get('title') or full.get('title') or '',
                      'poster': card.get('poster_url') or full.get('poster_url') or '',
                      'count': card.get('item_count') or 0})
        if card.get('creator_profile_id') is not None or full.get('creator_profile_id') is not None:
            cards[-1]['personal'] = True
    return cards


def also_in_cards(answer, server_url):
    """The library collections a title is in (Silo's "Also in", silo-server
    #4528) as collection_cards gives them, each knowing its library. A
    personal collection has no library page to open, so is left out."""
    server = server_url.rstrip('/')
    cards = []
    for card in answer.get('items') or []:
        if card.get('source') != 'library' or card.get('library_id') is None or not card.get('item_count'):
            continue
        poster = card.get('poster_url') or ''
        cards.append({'id': card['id'], 'title': card.get('title') or '', 'count': card['item_count'],
                      'poster': server + poster if poster.startswith('/') else poster,
                      'library': str(card['library_id'])})
    return cards


def home_row_items(page, section, db):
    """A Silo home row's cards as [{'type', 'kodi_id', 'tint'}] in Silo's order.
    Titles not synced to Kodi (other media types, excluded libraries) are left
    out. tint is the card's ambient page tint for a Silo-style skin. In Continue
    Watching and Next Up an episode also has its card's 'backdrop' and
    'content_id': Silo's apps show the season backdrop there, else the
    series', instead of the episode still."""
    next_episode = (page.get('section_type') or section) in NEXT_EPISODE_SECTIONS
    items = []
    for card in page.get('items') or []:
        row = None
        if card.get('type') == 'series' and next_episode and card.get('play_content_id'):
            row = db.get(card['play_content_id'])
        row = row or db.get(card.get('content_id'))
        if row and row['kind'] in ('movie', 'episode', 'tvshow') and row.get('kodi_id'):
            item = {'type': row['kind'], 'kodi_id': row['kodi_id'],
                    'tint': mapping.card_tint(card)}
            if next_episode and row['kind'] == 'episode' and card.get('backdrop_url'):
                item.update(backdrop=card['backdrop_url'], content_id=row['content_id'])
            if next_episode:
                # Removable from the row (the context menu's "Remove from Continue Watching").
                item['dismiss'] = True
            if next_episode and row['kind'] == 'episode':
                # Silo's third caption line: its time left, else "Next Episode".
                item['next'] = True
            items.append(item)
    return items


def taste_counts(rows, db):
    """The tastes page_sections chooses from: Silo's rows (SiloClient.tastes)
    with how many of each one's titles Kodi has, by kind."""
    tastes = []
    for row in rows:
        kinds = [item['type'] for item in home_row_items(row, TASTE_TYPE, db)]
        tastes.append({'key': row['key'], 'title': row['title'],
                       'counts': {kind: kinds.count(kind) for _, kind in LIBRARY_PAGES.values()}})
    return tastes


def without_continue_watching(sections, home_sections):
    """A library's rows for its page: without its Continue Watching when Home
    has one, whose films and shows are the same."""
    at_home = any(section.get('section_type') == 'continue_watching' for section in home_sections)
    return [section for section in sections if not at_home or section.get('section_type') != 'continue_watching']


def page_sections(page, libraries, library_sections, tastes=()):
    """A library page's rows as [(section, library)]: its libraries' own, one
    library after another, and after Recommended for You (else last) the
    profile's tastes with the most titles for the page (Silo makes a stronger
    taste's row longer). They take only slots the page has free: none of
    Silo's own rows goes for one."""
    types, kind = LIBRARY_PAGES[page]
    rows = [(section, library) for library in libraries if (library.get('type') or '').lower() in types
            for section in library_sections.get(str(library['id'])) or []]
    free = min(TASTE_ROWS, LIBRARY_ROWS - len(rows))
    if not rows or free <= 0:
        return rows
    enough = [taste for taste in tastes if taste['counts'].get(kind, 0) >= TASTE_TITLES]
    chosen = sorted(enough, key=lambda taste: -taste['counts'][kind])[:free]
    at = next((place for place, (section, _) in enumerate(rows, 1)
               if section.get('section_type') == 'recommended_for_you'), len(rows))
    library = rows[at - 1][1]
    return rows[:at] + [({'id': '%s%s:%s' % (TASTE, taste['key'], kind), 'title': taste['title'],
                          'section_type': TASTE_TYPE}, library) for taste in chosen] + rows[at:]


def taste_items(page, section, db):
    """A taste row's titles of its page's kind (home_row_items), in Silo's order."""
    kind = section.rsplit(':', 1)[-1]
    return [item for item in home_row_items(page, TASTE_TYPE, db) if item['type'] == kind]


# The skin's pages and row slots. Rows beyond MAX_ROWS are left out.
MAX_ROWS = 18  # Silo's Home has up to 18 rows
WIDE_SECTIONS = ('continue_watching', 'next_up', 'next_in_series')
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'


# A library's rows that Kodi's own library can list in Silo's order: these
# load as native Kodi lists (about 0.2 s on a SHIELD, against 0.7 s for a
# plugin row). The rest come through the plugin.
NATIVE_ORDERS = {'recently_added': ('dateadded', 'descending', None),
                 'random': ('random', 'ascending', None),
                 'continue_watching': ('lastplayed', 'descending', 'inprogress')}
NATIVE_LIMIT = 25


def native_path(section, library):
    """A Kodi library path for a library's row, or None. Kodi's lists ignore
    the path's own order, so the order is native_sort's, for the skin."""
    kind = (library or {}).get('type', '').lower()
    content = 'movies' if kind == 'movies' else 'tvshows' if kind in ('series', 'tv', 'tvshows') else None
    order = NATIVE_ORDERS.get(section.get('section_type'))
    if not content or not order or not library.get('name'):
        return None
    method, direction, only = order
    if only and content != 'movies':  # a series' Continue Watching is Silo's next-up episodes
        return None
    rules = [{'field': 'tag', 'operator': 'is', 'value': [library['name']]}]
    if only == 'inprogress':
        rules.append({'field': 'inprogress', 'operator': 'true', 'value': []})
    query = {'type': content, 'rules': {'and': rules}}
    return 'videodb://%s/titles/?xsp=%s' % (content, quote(json.dumps(query, separators=(',', ':')), safe=''))


def native_sort(section):
    """(sort, order, limit) for a skin's list of a native row's path."""
    method, direction, _ = NATIVE_ORDERS[section.get('section_type')]
    return method, direction, str(NATIVE_LIMIT)


def row_entry(section, library_id=None, library=None, ranked=()):
    query = {'mode': 'widget', 'section': section['id']}
    if library_id:
        query['library'] = library_id
    is_ranked = not library_id and str(section.get('id')) in ranked
    if is_ranked:
        # Its own path, so turning ranking on or off reloads the row (Kodi
        # keeps a loaded item's properties, its rank among them).
        query['ranked'] = '1'
    path = native_path(section, library) if library else None
    return {'title': section.get('title') or section['id'],
            'path': path or PLUGIN + '?' + '&'.join('%s=%s' % (k, quote(str(v), safe='')) for k, v in sorted(query.items())),
            'style': 'landscape' if section.get('section_type') in WIDE_SECTIONS
            else 'ranked' if is_ranked else 'poster',
            # Silo's row type: a skin marks some rows (Continue Watching's play icon).
            'type': section.get('section_type') or '',
            **dict(zip(('sort', 'order', 'limit'), native_sort(section) if path else PLUGIN_SORT))}


# A plugin row's sort for a skin's list: Kodi's playlist order, which leaves
# this add-on's items as they come (they tie, and Kodi's sort is stable), so
# Silo's order stays. Not "none": Kodi reloads every widget without a sort as
# any playback starts or stops (its CDirectoryProvider), a theme tune's
# included, and each such row reloads through a Python process.
PLUGIN_SORT = ('playlist', 'ascending', '')


def skin_layout(home_sections, libraries, library_sections, request_rows=None, ranked=(), tastes=()):
    """The pages and rows a Silo-style skin shows, as Home window properties.

    home_sections:     Silo's home rows, in order
    libraries:         the synced movie and series libraries, in Silo's order
    library_sections:  {library id: that library's rows, in order}
    request_rows:      [(row key, title[, style])] for the Requests page, or None
    ranked:            ids of Home rows drawn as a Top 10 (style 'ranked')
    tastes:            the profile's tastes (taste_counts), for the library pages

    Pages are Home plus one per library type present, as in Silo's top bar;
    a type with several libraries shows their rows one library after another.
    """
    pages = OrderedDict([('home', [row_entry(s, ranked=ranked) for s in home_sections])])
    collections = {}
    for page, (types, _) in LIBRARY_PAGES.items():
        ids = [str(library['id']) for library in libraries if (library.get('type') or '').lower() in types]
        rows = [row_entry(section, str(library['id']), library)
                for section, library in page_sections(page, libraries, library_sections, tastes)]
        if rows:
            pages[page] = rows
        # The page's libraries' collections, as Silo's Collections section.
        collections[page] = '%s?%s' % (PLUGIN, urlencode({'mode': 'collections', 'libraries': ','.join(ids)})) \
            if ids else ''
    if request_rows:
        # Silo's Requests, in the service's order (section: yours, or none for Discover's).
        pages['requests'] = [{'title': row[1], 'style': row[2] if len(row) > 2 else 'poster',
                              'section': row[3] if len(row) > 3 else '',
                              'path': '%s?%s' % (PLUGIN, urlencode({'mode': 'requests', 'row': row[0]}))}
                             for row in request_rows]
    properties = {'silo.pages': ','.join(pages)}
    # Skyline's TV page: KodiConnectForSilo's own rows (tvrows.py). Not one of
    # Silo's pages (silo.pages): a skin shows it when Kodi has TV channels.
    from .tvrows import ROWS as TV_ROWS, saved_titles
    # A path a skin only tests is there (published rows load nothing from it);
    # a group row's title is its group's, as the TV rows last found it.
    titles = saved_titles()
    pages['tv'] = [{'title': titles.get(key, title), 'style': 'landscape', 'path': 'tv:%s' % key}
                   for key, title in TV_ROWS]
    # Skyline's Recents page (recents.py), published as the TV page's.
    from .recents import ROWS as RECENTS_ROWS
    pages['recents'] = [{'title': title, 'style': 'landscape', 'path': 'recents:%s' % key}
                        for key, title in RECENTS_ROWS]
    for page, path in collections.items():
        properties['silo.%s.collections' % page] = path
    for page in ('home', 'movies', 'series', 'requests', 'tv', 'recents'):
        rows = pages.get(page, [])[:MAX_ROWS]
        properties['silo.%s.count' % page] = str(len(rows))
        for index in range(1, MAX_ROWS + 1):
            row = rows[index - 1] if index <= len(rows) else {}
            for key in ('title', 'path', 'style', 'section', 'type', 'sort', 'order', 'limit'):
                properties['silo.%s.%d.%s' % (page, index, key)] = row.get(key, '')
            # The path again under the row's style, which is the only list
            # a skin should load from (it has one list per style per slot).
            for style in ROW_STYLES:
                properties['silo.%s.%d.%s' % (page, index, style)] = \
                    row.get('path', '') if row.get('style') == style else ''
    return properties


ROW_STYLES = ('poster', 'landscape', 'ranked')


def page_of(key):
    """The page a row's style-keyed path belongs to ('silo.movies.3.poster'
    -> 'movies'), or None for any other layout property."""
    parts = key.split('.')
    if len(parts) == 4 and parts[0] == 'silo' and parts[3] in ROW_STYLES:
        return parts[1]
    return None



def same_play_state(current, count, resume):
    """Whether Kodi's (playcount, resume seconds) already says what Silo does:
    watched or not alike, and the resume point within 2 seconds."""
    kodi_count, kodi_resume = current
    return bool(kodi_count) == bool(count) and abs((kodi_resume or 0) - (resume or 0)) < 2

class Stopped(Exception):
    pass


def season_key(series_id, number):
    return 'season:%s:%s' % (series_id, number)


def chunks(values, size):
    values = list(values)
    for start in range(0, len(values), size):
        yield values[start:start + size]


class Syncer(object):
    """
    client:     SiloClient
    db:         SyncDB
    open_kodi:  callable returning a context manager that yields a KodiVideoDB
    port:       the local artwork relay's port, baked into Kodi's art URLs
    """

    def __init__(self, client, db, open_kodi, port, log=None, should_stop=None, progress=None, wait_while_busy=None):
        self.client = client
        self.db = db
        self.open_kodi = open_kodi
        self.port = port
        self.log = log or (lambda message: None)
        self.should_stop = should_stop or (lambda: False)
        self.progress = progress or (lambda percent, message: None)
        # Called between batches; blocks while the device needs its memory
        # (a video playing), so a sync that started first doesn't compete.
        self.wait_while_busy = wait_while_busy or (lambda: None)
        # The order a title's main rating is picked in (mapping.ratings); the
        # service sets it from the skin's rating switches.
        self.rating_order = mapping.RATING_ORDER
        self.changed = False
        # Titles were added or removed (not just updated): Kodi and skins need
        # a library update then, which skin helpers answer with a full rescan.
        self.added_or_removed = False
        # For the service's cache of library details: whether titles were
        # removed (rewrote: forget them all), and the titles written or whose
        # play state moved (forget just those): (kind, kodi id), an episode's
        # with its show's kodi id, (kind, kodi id, show kodi id).
        self.rewrote = False
        self.touched = set()
        # On a household profile (not the account's primary one) Silo lists
        # only the titles that profile may see; Kodi keeps every title then,
        # so nothing is removed, and only watch states follow the profile.
        self.household = False
        # (content id, fingerprint) of rows saved with the old fingerprint.
        self.upgraded = []
        # Films this sync is writing again because their Kodi row was lost.
        self.repairing = set()
        # Local art addresses whose image changed in Silo (see _save_art).
        self.art_changed = set()
        # {content id: Silo's ambient tint}, from the cards each sync lists.
        self.tints = {}
        self.dv_profiles = {}  # content id: its Dolby Vision profile, from the copy whose streams Kodi has
        # "library id:type" pairs this sync listed for relabel (RELABELLED).
        self.relabel_ready = set()
        self._base, self._span = 0.0, 100.0

    def step(self, fraction, message):
        """Progress within the library being synced, fraction 0..1."""
        self.progress(int(self._base + self._span * min(max(fraction, 0.0), 1.0)), message)

    def check_stop(self):
        self.wait_while_busy()
        self.stop_if_asked()

    def stop_if_asked(self):
        """Stopped once the service is asked to stop: Kodi kills it 5 s
        later, and the service closes the database after waiting 2 s for
        the sync (WORKER_STOP_WAIT)."""
        if self.should_stop():
            raise Stopped()

    def scanning(self, items):
        """items (Silo's cards, read a page at a time) with a check for the
        service stopping every SCAN_CHECK of them. A big library's scan runs
        for many seconds before its first batch's check_stop: an update
        during it had the database closed under the scan. No pause for
        playback here, part-way through Silo's pages."""
        for number, item in enumerate(items):
            if number % SCAN_CHECK == 0:
                self.stop_if_asked()
            yield item

    def fetch_all(self, function, args):
        """Fetch in parallel, keeping order; a failed fetch yields None."""
        def guarded(arg):
            try:
                return function(arg)
            except ApiError as error:
                self.log('Could not fetch %s: %s' % (arg, error))
                return None
        with ThreadPoolExecutor(FETCH_WORKERS) as pool:
            return list(pool.map(guarded, args))

    # ----- whole sync -----

    def libraries(self, excluded=(), primary=True):
        """The movie and series libraries to use: all of them (primary, the
        sync's, which needs the account's primary profile), or the ones the
        current profile can see."""
        wanted = []
        for library in (self.client.libraries() if primary else self.client.user_libraries()):
            kind = (library.get('type') or '').lower()
            if not library.get('enabled', True) or str(library['id']) in excluded:
                continue
            if kind in MOVIE_LIBRARY_TYPES or kind in SHOW_LIBRARY_TYPES:
                wanted.append(library)
        return wanted

    sync_collections = False

    def sync(self, excluded=()):
        """Sync every chosen library. Returns True if this sync changed Kodi's
        library. A change an earlier sync made stays flagged until the
        service has handled it (its cache, Kodi's lists, Home's cards): a
        sync queued right behind a full resync must not wipe it out."""
        pending, self.changed = self.changed, False
        if not self.db.meta('rt_scores_written'):
            # Rotten Tomatoes' scores are in titles' details, not the catalog's
            # cards: films and shows written once more to pick them up.
            self.db.forget_titles()
            self.db.set_meta('rt_scores_written', True)
        if not self.db.meta('svg_art_dropped'):
            self.db.forget_svg_art()
            self.db.set_meta('svg_art_dropped', True)
        if self.db.meta(TRAILERS_LEFT) is None:  # a first sync has none yet: it writes them with the rest
            self.db.set_meta(TRAILERS_LEFT, [row['content_id'] for kind in ('movie', 'tvshow')
                                             for row in self.db.items(kind) if row['kodi_id'] is not None])
        if self.db.meta(TAGLINES_LEFT) is None:
            self.db.set_meta(TAGLINES_LEFT, [row['content_id'] for row in self.db.items('tvshow')
                                             if row['kodi_id'] is not None])
        with self.writing() as kodi:
            kodi.setup_root_paths()
            if not self.db.meta('episode_dates_written'):
                # Episodes written before their date art: from Kodi's own air dates, once.
                self.log('Episode dates: %d' % kodi.write_episode_dates(mapping.short_date))
                self.db.set_meta('episode_dates_written', True)
            if not self.db.meta(SEASONS_REPAIRED):
                self.repair_seasons(kodi)
                self.db.set_meta(SEASONS_REPAIRED, True)
        try:
            libraries = self.libraries(excluded)
            self.household = False
        except ApiError as error:
            if error.status != 403:
                raise
            # Only the primary profile can list every library.
            libraries = self.libraries(excluded, primary=False)
            self.household = True
        wanted = set(str(library['id']) for library in libraries)
        for library_id in self.db.libraries():
            if library_id not in wanted and not self.household:
                self.log('Removing library %s from Kodi' % library_id)
                self.remove_library(library_id)
        for index, library in enumerate(libraries):
            self.check_stop()
            self._span = 100.0 / max(len(libraries), 1)
            self._base = index * self._span
            self.progress(int(self._base), library.get('name') or '')
            self.sync_library(library)
        if self.sync_collections or self.db.meta('collection_playlists'):
            from . import kodi as platform
            try:
                self.write_collections(libraries if self.sync_collections else [], platform.video_playlists())
                platform.relist_video_playlists()
            except SignedOut:
                raise
            except (ApiError, OSError) as error:
                self.log('Collection sync failed: %s' % error)
        self.save_hero_extras()
        self.fill_episode_profiles()
        self.fill_trailers()
        self.fill_taglines()
        self.progress(100, '')
        changed, self.changed = self.changed, self.changed or pending
        return changed

    def save_hero_extras(self):
        """Keep each movie's and show's hero extras (mapping.hero_extras) in
        Kodi's library, for the rows Kodi lists itself (Movies' and Series'
        Recently Added, Random...): only where they changed."""
        for kind in ('movie', 'tvshow'):
            ours = {row['kodi_id']: row['content_id'] for row in self.db.items(kind) if row['kodi_id'] is not None}
            written = 0
            with self.writing() as kodi:
                for kodi_id, details in kodi.hero_details(kind).items():
                    if kodi_id not in ours:
                        continue
                    # A title this sync didn't list keeps the tint it has.
                    tint = self.tints.get(ours[kodi_id], details['extras'].get('silotint', ''))
                    extras = mapping.hero_extras(kind, details, tint, self.dv_profiles.get(ours[kodi_id]))
                    if {k: v for k, v in extras.items() if v} != details['extras']:
                        kodi.set_hero_extras(kodi_id, kind, extras)
                        written += 1
            if written:
                self.log('Hero details: %d %ss' % (written, kind))
                self.changed = True

    def fill_episode_profiles(self):
        """Each Dolby Vision episode's profile (silodv: "7.6", for its badge and
        Version line), which a season listing doesn't give: from the episode's
        details, once, a batch at a time. Episodes whose details name none are
        remembered so they aren't asked again. A file later replaced by
        another Dolby Vision copy keeps the profile it had."""
        with self.writing() as kodi:
            missing = kodi.episodes_missing_dv()
        none = set(self.db.meta(DV_NONE, []))
        targets = []
        for kodi_id in missing:
            row = self.db.by_kodi('episode', kodi_id)
            if row and row['content_id'] not in none:
                targets.append((kodi_id, row['content_id']))
        filled, unanswered = 0, 0
        for start in range(0, len(targets), EPISODE_DV_BATCH):
            self.check_stop()
            if start:
                time.sleep(EPISODE_DV_PAUSE)  # Silo rate-limits a burst of details (HTTP 429)
            batch = targets[start:start + EPISODE_DV_BATCH]
            items = self.fetch_all(self.client.item, [content_id for _, content_id in batch])
            with self.writing() as kodi:
                for (kodi_id, content_id), item in zip(batch, items):
                    if item is None:
                        unanswered += 1  # asked again next sync
                        continue
                    dv = mapping.dv_profile(mapping.default_version(item))
                    if dv:
                        kodi.set_hero_extras(kodi_id, 'episode', {'silodv': dv})
                        filled += 1
                    else:
                        none.add(content_id)
            self.db.set_meta(DV_NONE, sorted(none))
            if unanswered:
                break  # Silo is refusing (rate limit): the rest wait for the next sync
        if filled:
            self.log('Dolby Vision profiles: %d episodes' % filled)
            self.changed = True

    def fill_trailers(self):
        """The trailers of films and shows written before trailers were, once."""
        filled = self.fill_from_details(TRAILERS_LEFT, lambda kodi, row, item: kodi.set_trailer(
            row['kodi_id'], row['kind'], mapping.trailer_url(item)))
        if filled:
            self.log('Trailers: %d films and shows' % filled)

    def fill_taglines(self):
        """The taglines of shows written before taglines were, once (Silo's lists don't carry one)."""
        def write(kodi, row, item):
            changed = kodi.set_hero_extra(row['kodi_id'], row['kind'], 'silotagline', mapping.show_fields(item)['tagline'])
            if changed:
                self.touched.add((row['kind'], row['kodi_id']))  # its card shows it: the saved details are looked up again
            return changed
        filled = self.fill_from_details(TAGLINES_LEFT, write)
        if filled:
            self.log('Taglines: %d shows' % filled)

    def fill_from_details(self, key, write):
        """Write one field (write: of a Kodi row, from its title's details; whether it changed) of the titles listed
        under the meta key, a batch at a time: how many changed. What's left is kept, so a stop or a refusal carries on
        at the next sync."""
        left = self.db.meta(key) or []
        filled, first = 0, True
        while left:
            self.check_stop()
            if not first:
                time.sleep(EPISODE_DV_PAUSE)  # Silo rate-limits a burst of details (HTTP 429)
            first = False
            batch, left = left[:EPISODE_DV_BATCH], left[EPISODE_DV_BATCH:]
            # One that has gone from the library since needs none.
            rows = [row for row in map(self.db.get, batch) if row and row['kodi_id'] is not None]
            items = self.fetch_all(self.client.item, [row['content_id'] for row in rows])
            unanswered = [row['content_id'] for row, item in zip(rows, items) if item is None]
            with self.writing() as kodi:
                for row, item in zip(rows, items):
                    if item and self._own(kodi, row['kind'], row['kodi_id'], (row['kodi_file_id'],),
                                          row['kodi_path_id']):
                        filled += write(kodi, row, item)
                self.db.set_meta(key, left + unanswered)  # last, so one that never answers holds up none
            if unanswered:
                break  # Silo is refusing (rate limit): the rest wait for the next sync
        self.changed = self.changed or filled > 0
        return filled

    def write_collections(self, libraries, folder):
        """Each collection's tag on its films and shows, whichever library they
        are in, and a playlist of it. Collections of one name share a tag.
        What Silo didn't answer for, or a household profile may not see, only
        gains titles: nothing of it is removed."""
        previous = {tuple(pair) for pair in self.db.meta('collection_playlists') or []}
        keep = {name for name, _ in previous} if self.household and self.sync_collections else set()
        read = set()
        incomplete = False
        wanted = {}
        for library in libraries:
            path = '/library/%s/collections' % quote(str(library['id']), safe='')
            try:
                cards = collection_cards(self.client.get(path))
            except SignedOut:
                raise
            except ApiError as error:
                self.log('Could not list the collections of %s: %s' % (library.get('name') or library['id'], error))
                incomplete = True
                keep.update(name for name, _ in previous)
                continue
            for card in cards:
                key = (bool(card.get('personal')), str(card['id']))
                if key in read:
                    continue  # Silo gives its every title, whichever of its libraries is asked
                read.add(key)
                self.check_stop()
                if len(read) % EPISODE_DV_BATCH == 0:
                    time.sleep(EPISODE_DV_PAUSE)  # Silo rate-limits a burst of requests (HTTP 429)
                name = COLLECTION_TAG + str(card['title'] or card['id'])
                try:
                    if card.get('personal'):
                        members = self.client.pages('/catalog', source='user_collection', collection_id=key[1])
                    else:
                        members = self.client.pages('%s/%s/items' % (path, quote(key[1], safe='')))
                    titles = [item['content_id'] for item in members]
                except SignedOut:
                    raise
                except ApiError as error:
                    self.log('Could not read the collection %s: %s' % (name, error))
                    incomplete = True
                    keep.add(name)
                    continue
                for row in map(self.db.get, titles):
                    if row and row['kind'] in ('movie', 'tvshow') and row['kodi_id']:
                        wanted.setdefault((name, row['kind']), set()).add(row['kodi_id'])

        if incomplete:
            # Missing names may be renames whose new membership could not be read.
            keep.update(name for name, kind in previous if (name, kind) not in wanted)
        current = wanted.keys() | {pair for pair in previous if pair[0] in keep}
        pairs = previous | wanted.keys()
        if pairs != previous:
            # A later file may fail after earlier playlists have been created.
            self.db.set_meta('collection_playlists', sorted(pairs))
        failed = set()
        for name, kind in pairs:
            digest = hashlib.sha256(name.encode('utf-8')).hexdigest()
            path = os.path.join(folder, 'kodiconnectforsilo-%s-%s.xsp' % (kind, digest))
            playlist = ET.Element('smartplaylist', type=kind + 's')
            ET.SubElement(playlist, 'name').text = name
            rule = ET.SubElement(playlist, 'rule', field='tag', operator='is')
            ET.SubElement(rule, 'value').text = name
            data = ET.tostring(playlist, encoding='utf-8', xml_declaration=True)
            try:
                try:
                    with open(path, 'rb') as handle:
                        if handle.read() != data:
                            continue
                except FileNotFoundError:
                    if (name, kind) in current:
                        os.makedirs(folder, exist_ok=True)
                        fileio.write_atomic(path, data)
                else:
                    if (name, kind) not in current:
                        os.remove(path)
            except OSError as error:
                # Tried again next sync; the tags don't need the file.
                self.log('Could not update the playlist of %s: %s' % (name, error))
                failed.add((name, kind))
        synced = {kind: {row['kodi_id'] for row in self.db.items(kind)} for kind in ('movie', 'tvshow')}
        with self.writing() as kodi:
            for name, kind in pairs:
                titles = wanted.get((name, kind), set())
                if kodi.tag_members(name, titles, titles if name in keep else synced[kind], kind):
                    self.changed = True
            self.db.set_meta('collection_playlists', sorted(current | failed))

    def sync_library(self, library):
        kind = (library.get('type') or '').lower()
        if kind in MOVIE_LIBRARY_TYPES:
            self.sync_movies(library)
            self.sync_box_sets(library)
        if kind in SHOW_LIBRARY_TYPES:
            self.sync_shows(library)

    def library_by_id(self, library_id, excluded=()):
        """The library an event's title is written for, if the sync writes
        it: enabled and not excluded. A household profile can't list every
        library (Silo answers 403): its own list then, as sync() does."""
        try:
            libraries = self.libraries(excluded, primary=not self.household)
        except ApiError as error:
            if error.status != 403:
                raise
            libraries = self.libraries(excluded, primary=False)
            self.household = True
        for library in libraries:
            if str(library['id']) == str(library_id):
                return library
        return None

    def remove_library(self, library_id):
        movies = self.db.items('movie', library_id)
        shows = self.db.items('tvshow', library_id)
        for batch in chunks(movies, BATCH):
            with self.writing() as kodi:
                for row in batch:
                    self._remove_movie(kodi, row)
        for show in shows:
            with self.writing() as kodi:
                self._remove_show(kodi, show)
        self.sync_box_sets({'id': library_id})  # box sets off: its sets go
        self.changed = self.rewrote = True

    # ----- movies -----

    def sync_movies(self, library):
        library_id = str(library['id'])
        self._repair_movies(library_id)
        relabel = self.relabel(library_id, 'movie')
        # Once: every film written again, so each gets its Dolby Vision profile (silodv).
        dv_backfill = self.db.meta(DV_BACKFILL + library_id) is None and bool(self.db.items('movie', library_id))
        # Read a page at a time and keep only ids and fingerprints: on a 2 GB
        # SHIELD every MB the sync holds is one Kodi lacks when a film starts.
        seen, fetch, states = set(), [], []
        for card in self.scanning(self.client.catalog(library_id, 'movie')):
            content_id = card['content_id']
            seen.add(content_id)
            self.tints[content_id] = mapping.card_tint(card)
            row = self.db.get(content_id)
            fingerprint = mapping.fingerprint(card)
            if not self._unchanged(row, card, fingerprint) or row['library_id'] != library_id \
                    or content_id in relabel or dv_backfill:
                fetch.append((content_id, fingerprint))
            elif row['state'] != mapping.state_fingerprint(card):
                states.append((row, {'user_state': card.get('user_state'), 'runtime': card.get('runtime'),
                                     'duration_seconds': card.get('duration_seconds')}))
        self.save_upgraded()
        self.log('Library %s: %d movies, %d to write, %d watch-state updates'
                 % (library.get('name'), len(seen), len(fetch), len(states)))
        for number, batch in enumerate(chunks(fetch, BATCH)):
            self.check_stop()
            done = number * BATCH
            self.step(float(done) / len(fetch), '%s: %d / %d' % (library.get('name') or '', done, len(fetch)))
            items = self.fetch_all(lambda pair: self.client.item(pair[0]), batch)
            with self.writing() as kodi:
                for (content_id, fingerprint), item in zip(batch, items):
                    if item:
                        self.write_movie(kodi, item, library, fingerprint)
        self.apply_states(states)
        self.relabelled(library_id, 'movie')
        self.save_credits_scenes(library_id)
        self.db.set_meta(DV_BACKFILL + library_id, True)  # every film now has its profile
        gone = [] if self.household else \
            [content_id for content_id in self.db.content_ids('movie', library_id) if content_id not in seen]
        for batch in chunks(gone, BATCH):
            with self.writing() as kodi:
                for row in filter(None, map(self.db.get, batch)):
                    self._remove_movie(kodi, row)

    def save_credits_scenes(self, library_id):
        """Keep which of a library's films have a scene during or after their
        credits (aftercredits). An older Silo can't say: what's kept stays."""
        try:
            found = [set(self.scanning(self.client.ids_with_keyword(library_id, 'movie', keyword)))
                     for _, keyword in aftercredits.KEYWORDS]
        except ApiError as error:
            self.log('Could not list films with a scene in their credits: %s' % error)
            return
        self.db.set_meta(aftercredits.META + library_id, aftercredits.scenes(*found))

    def _repair_movies(self, library_id):
        """Films Kodi has no row for, though this add-on's records say it has:
        forgotten, so this sync writes them again with a row of their own. A
        batch that failed used to leave such records (SyncDB.batch), and the
        next films then took the same Kodi ids and overwrote them."""
        rows = self.db.items('movie', library_id)
        with self.open_kodi() as kodi:
            kodi.cursor.execute('SELECT idMovie, idFile FROM movie')
            files = dict(kodi.cursor.fetchall())
        for row in rows:
            if row['kodi_id'] is not None and files.get(row['kodi_id']) != row['kodi_file_id']:
                self.log('Repairing %s: Kodi row %s holds another title' % (row['content_id'], row['kodi_id']))
                self.db.forget_kodi_row(row['content_id'])
                self.repairing.add(row['content_id'])

    def write_movie(self, kodi, item, library, fingerprint=None):
        content_id = item['content_id']
        row = self.db.get(content_id) or {}
        fields = mapping.movie_fields(item)
        path_id = kodi.add_path(mapping.MOVIES_PATH, content='movies', scraper='metadata.local')
        filename = mapping.play_url(mapping.MOVIES_PATH, content_id, 'movie')
        file_id = kodi.add_file(filename, path_id, fields['date_added'])
        if row.get('kodi_file_id') and row['kodi_file_id'] != file_id:
            kodi.remove_file(row['kodi_file_id'])
        kodi_id = self._own(kodi, 'movie', row.get('kodi_id'), (file_id, row.get('kodi_file_id'))) \
            or self._existing(kodi, 'movie', 'idMovie', file_id) or kodi.new_id('movie', 'idMovie')
        self.added_or_removed |= kodi_id != row.get('kodi_id')
        people = mapping.people(item, self.port)
        rating_id = kodi.set_rating(kodi_id, 'movie', mapping.ratings(item, self.rating_order))
        unique_id = kodi.set_unique_ids(kodi_id, 'movie', mapping.unique_ids(item))
        before = kodi.set_and_title(kodi_id)  # (box set, title it sorts by there) as Kodi has them
        kodi.write_movie(kodi_id, file_id, fields, rating_id, unique_id, people, path_id)
        kodi.set_people(kodi_id, 'movie', people)
        kodi.set_genres(kodi_id, 'movie', fields['genres'])
        kodi.set_studios(kodi_id, 'movie', fields['studios'])
        kodi.set_countries(kodi_id, 'movie', fields['countries'])
        kodi.set_tags(kodi_id, 'movie', [library.get('name')])
        if before and before[0] is not None and before[1] != (fields['sorttitle'] or fields['title']):
            kodi.mark_sets(before[:1])  # a new title can change the film that stands for its set
        local_art, remote_art = mapping.artwork(item, mapping.MOVIE_ART, self.port)
        kodi.set_art(kodi_id, 'movie', local_art)
        version = mapping.default_version(item)
        kodi.set_streams(file_id, mapping.stream_details(version), fields['runtime'])
        self.dv_profiles[content_id] = mapping.dv_profile(version)
        # The item's details carry the resume position; catalog cards don't.
        count, resume, total, last = mapping.play_state(item)
        kodi.set_play_state(file_id, count, resume, total or fields['runtime'] or 0, last)
        # A realtime event's write has no card: the stored fingerprint stays,
        # so the next sync doesn't fetch and write the title once more.
        self.db.put(content_id=content_id, kind='movie', library_id=str(library['id']), kodi_id=kodi_id,
                    kodi_file_id=file_id, kodi_path_id=path_id,
                    fingerprint=row.get('fingerprint') if fingerprint is None else fingerprint,
                    state=mapping.state_fingerprint(item))
        self._save_art(content_id, remote_art)
        self._save_person_art(item)
        self.changed = True
        self.touched.add(('movie', kodi_id))
        if content_id in self.repairing:
            self.repairing.discard(content_id)
            self.log('Repaired %s: %s is back in Kodi as row %s' % (content_id, fields['title'], kodi_id))

    def _remove_movie(self, kodi, row):
        if row.get('kodi_id'):
            if self._own(kodi, 'movie', row['kodi_id'], (row['kodi_file_id'],)):
                kodi.remove_movie(row['kodi_id'], row['kodi_file_id'])
            else:  # its Kodi row is another title's now: only its own file goes
                kodi.remove_file(row['kodi_file_id'])
        self.db.remove(row['content_id'])
        self.changed = self.added_or_removed = self.rewrote = True

    # ----- box sets -----

    def sync_box_sets(self, library):
        """Silo's box sets (a TMDB collection's movies, as Silo groups them in
        a library with box sets on) as Kodi's movie sets: name, overview,
        poster and backdrop, '8 movies' and '2001 – 2011' as text art for a
        skin, and their movies. A box set's movies are fetched again only
        when its card changes."""
        library_id = str(library['id'])
        art_version = 4  # what a set's art holds (4: "8 movies", not films); a change rewrites every set's
        stored = self.db.meta('box_sets') or {}
        known = stored.get(library_id) or {}
        current = self._box_sets_of(library_id, known) if library.get('box_sets_enabled') else {}
        changed = 0
        with self.writing() as kodi:
            sets = kodi.sets() if current else {}
            wanted = {}  # Kodi movie id: Kodi set id
            for box_id, entry in current.items():
                # Written when new or changed, or when Kodi's row isn't as written
                # (gone, or changed in Kodi): not every set every sync.
                fresh = sets.get(entry.get('kodi_id')) != (entry['title'], entry['overview']) or \
                    entry.get('art_version') != art_version or \
                    known.get(box_id, {}).get('fingerprint') != entry['fingerprint']
                if fresh:
                    entry['kodi_id'] = kodi.write_set(entry.get('kodi_id'), entry['title'], entry['overview'])
                    # The count is kept as text from when Silo last described the set: "2 films" until version 4.
                    entry['count'] = entry['count'].replace('film', 'movie')
                    key = 'box_set:' + box_id
                    art = {kind: mapping.art_url(self.port, key, kind) for kind in self.db.art_kinds(key)}
                    # Text for a skin's lists, whose film items carry their set's art (set.*).
                    art.update(silocount=entry['count'], siloyears=entry['years'], silooverview=entry['overview'])
                    kodi.set_art(entry['kodi_id'], 'set', {k: v for k, v in art.items() if v})
                    entry['art_version'] = art_version
                    changed += 1
                for row in (self.db.get(c) for c in entry['members']):
                    if row and row.get('kodi_id') is not None:
                        wanted[row['kodi_id']] = entry['kodi_id']
            for box_id, entry in known.items():
                if box_id not in current and entry.get('kodi_id'):
                    kodi.remove_set(entry['kodi_id'])
                    changed += 1
            if current or known:
                changed += kodi.put_in_sets(wanted, set(entry['kodi_id'] for entry in current.values()))
        if current or known:
            stored[library_id] = current
            self.db.set_meta('box_sets', stored)
        if changed:
            self.log('Box sets: %d in %s, %d changes' % (len(current), library.get('name') or library_id, changed))
            self.changed = True

    def _box_sets_of(self, library_id, known):
        """A library's box sets, found through their movies: Silo answers which
        box set a movie is in, with the set's movies, but has no list of them.
        Each sync asks about movies it never has, then those asked longest ago,
        BOX_SET_CHECKS at most; an answer also settles the set's other movies.
        A set stays until none of its movies is still in it. A request that
        fails leaves the rest for the next sync: box sets never stop a sync."""
        stored = self.db.meta('box_set_movies') or {}
        movies = self.db.content_ids('movie', library_id)
        present = set(movies)
        checked = {content_id: when for content_id, when in (stored.get(library_id) or {}).items()
                   if content_id in present}  # content id -> [box set id or None, when asked]
        for box_id, entry in known.items():
            for content_id in entry.get('members') or []:
                if content_id in present:
                    checked.setdefault(content_id, [box_id, 0])
        boxes = dict(known)
        now = int(time.time())
        due = sorted((c for c in movies if c not in checked or checked[c][1] < now - BOX_SET_RECHECK),
                     key=lambda c: checked[c][1] if c in checked else -1)
        try:
            asked = 0
            for content_id in due:
                self.check_stop()
                if content_id in checked and checked[content_id][1] == now:
                    continue  # an earlier answer this sync covered it
                if asked == BOX_SET_CHECKS:
                    break
                asked += 1
                try:
                    detail = self.client.item_box_set(content_id, library_id)
                except SignedOut:
                    raise
                except ApiError as error:
                    if error.status != 404:
                        self.log('Box sets: stopped for this sync: %s' % error)
                        break
                    detail = None
                checked[content_id] = [None, now]
                if detail and detail.get('id') is not None:
                    box_id = str(detail['id'])
                    boxes[box_id] = self._box_set_entry(box_id, detail, boxes.get(box_id) or {})
                    for member in boxes[box_id]['members']:
                        checked[member] = [box_id, now]
        finally:
            stored[library_id] = checked
            self.db.set_meta('box_set_movies', stored)
        current = {}
        for box_id, entry in boxes.items():
            members = [c for c in entry.get('members') or [] if checked.get(c, [None])[0] == box_id]
            if members:
                current[box_id] = dict(entry, members=members)
        return current

    def _box_set_entry(self, box_id, detail, entry):
        members = [m['content_id'] for m in detail.get('items') or [] if m.get('content_id')]
        fingerprint = mapping.box_set_fingerprint(detail)
        if entry.get('fingerprint') == fingerprint:
            return dict(entry, members=members)
        count, years = mapping.box_set_facts(detail)
        self._save_art('box_set:' + box_id, {kind: url for kind, url in (
            ('poster', detail.get('poster_url')), ('fanart', detail.get('backdrop_url')))
            if url and mapping.drawable(url)})
        return {'kodi_id': entry.get('kodi_id'), 'fingerprint': fingerprint, 'title': detail.get('title') or '',
                'overview': detail.get('overview') or '', 'count': count, 'years': years, 'members': members}

    # ----- TV -----

    def sync_shows(self, library):
        library_id = str(library['id'])
        series_cards = list(self.client.catalog(library_id, 'series'))
        seen_series = set()
        changed_series = []
        for card in self.scanning(series_cards):
            series_id = card['content_id']
            seen_series.add(series_id)
            self.tints[series_id] = mapping.card_tint(card)
            row = self.db.get(series_id)
            if not self._unchanged(row, card) or row['library_id'] != library_id:
                changed_series.append(card)
        # A big library has tens of thousands of episode cards, over 100 MB
        # as Python objects, which got Kodi killed for memory on a 2 GB
        # SHIELD. Read them a page at a time and keep only what's needed.
        relabel = self.relabel(library_id, 'episode')
        stale_seasons = OrderedDict()
        seen_episodes = set()
        states = []
        episodes = 0
        for card in self.scanning(self.client.catalog(library_id, 'episode')):
            episodes += 1
            if card.get('series_id') not in seen_series:
                continue
            content_id = card['content_id']
            seen_episodes.add(content_id)
            row = self.db.get(content_id)
            fingerprint = mapping.fingerprint(card)
            if not self._unchanged(row, card, fingerprint) or content_id in relabel:
                stale_seasons.setdefault((card['series_id'], card.get('season_number')), {})[content_id] = {
                    'added_at': card.get('added_at'), 'fingerprint': fingerprint}
            elif row['state'] != mapping.state_fingerprint(card):
                states.append((row, {'user_state': card.get('user_state'), 'runtime': card.get('runtime'),
                                     'duration_seconds': card.get('duration_seconds')}))
        self.save_upgraded()
        self.log('Library %s: %d shows (%d changed), %d episodes'
                 % (library.get('name'), len(series_cards), len(changed_series), episodes))
        # Shows first: episodes need their show and season rows.
        # Shows are a fifth of the work, their seasons of episodes the rest.
        for number, batch in enumerate(chunks(changed_series, BATCH)):
            self.check_stop()
            done = number * BATCH
            self.step(0.2 * done / len(changed_series),
                      '%s: %d / %d' % (library.get('name') or '', done, len(changed_series)))
            details = self.fetch_all(self._fetch_show, batch)
            with self.writing() as kodi:
                for card, detail in zip(batch, details):
                    if detail:
                        self.write_show(kodi, detail[0], detail[1], library, card)
        # Then the seasons whose episodes are new or changed.
        self.log('Library %s: %d seasons to write, %d watch-state updates'
                 % (library.get('name'), len(stale_seasons), len(states)))
        keys = list(stale_seasons)
        for number, batch in enumerate(chunks(keys, SEASON_BATCH)):
            self.check_stop()
            done = number * SEASON_BATCH
            self.step(0.2 + 0.8 * done / len(keys),
                      '%s: %d / %d seasons' % (library.get('name') or '', done, len(keys)))
            listings = self.fetch_all(lambda key: self.client.season_episodes(key[0], key[1]), batch)
            with self.writing() as kodi:
                for key, episodes in zip(batch, listings):
                    if episodes is not None:
                        self.write_episodes(kodi, key[0], key[1], episodes, stale_seasons[key])
        self.apply_states(states)
        self.relabelled(library_id, 'episode')
        # Remove what left Silo (not what a household profile can't see).
        if self.household:
            return
        gone = [content_id for content_id in self.db.content_ids('episode', library_id)
                if content_id not in seen_episodes]
        if gone:
            with self.writing() as kodi:
                for row in filter(None, map(self.db.get, gone)):
                    self._remove_episode(kodi, row)
        for row in self.db.items('tvshow', library_id):
            if row['content_id'] not in seen_series:
                with self.writing() as kodi:
                    self._remove_show(kodi, row)

    def relabel(self, library_id, media_type):
        """Once per library and type: the titles with a 4K copy that Kodi
        labels below 4K, to write again from their best copy (RELABELLED).
        Empty once done, or if Silo can't answer (tried again next sync)."""
        if '%s:%s' % (library_id, media_type) in (self.db.meta(RELABELLED) or []):
            return set()
        if not self.db.items(media_type, library_id):  # nothing written yet: written right first time
            self.relabel_ready.add('%s:%s' % (library_id, media_type))
            return set()
        with self.open_kodi() as kodi:
            kodi.cursor.execute('SELECT idFile, MAX(iVideoWidth) FROM streamdetails '
                                'WHERE iStreamType = 0 GROUP BY idFile')
            widths = dict(kodi.cursor.fetchall())
        found = set()
        try:
            for content_id in self.scanning(self.client.ids_with_resolution(library_id, media_type, '2160p')):
                row = self.db.get(content_id)
                if row and row['kodi_file_id'] and (widths.get(row['kodi_file_id']) or 0) < UHD_WIDTH:
                    found.add(content_id)
        except ApiError as error:
            self.log('Could not list 4K titles to relabel: %s' % error)
            return set()
        self.log('Library %s: %d %ss with a 4K copy labelled below 4K' % (library_id, len(found), media_type))
        self.relabel_ready.add('%s:%s' % (library_id, media_type))
        return found

    def relabelled(self, library_id, media_type):
        """The library's titles were written: don't check them again."""
        key = '%s:%s' % (library_id, media_type)
        if key in self.relabel_ready:
            self.db.set_meta(RELABELLED, sorted(set(self.db.meta(RELABELLED) or []) | {key}))

    @contextmanager
    def writing(self):
        """One write transaction on Kodi's database, with this add-on's own
        bookkeeping for the same titles committed once alongside it."""
        with self.db.batch(), self.open_kodi() as kodi:
            yield kodi

    def _unchanged(self, row, card, fingerprint=None):
        """Whether a saved row still matches its card. A row saved with the
        old fingerprint that matches counts as unchanged; its new fingerprint
        is saved by save_upgraded."""
        if not row or not row['fingerprint']:
            return False
        fingerprint = fingerprint or mapping.fingerprint(card)
        if row['fingerprint'] == fingerprint:
            return True
        if row['fingerprint'] == mapping.legacy_fingerprint(card):
            self.upgraded.append((row['content_id'], fingerprint))
            return True
        return False

    def save_upgraded(self):
        if self.upgraded:
            self.db.set_fingerprints(self.upgraded)
            self.log('Saved %d fingerprints in the new form' % len(self.upgraded))
            self.upgraded = []

    def _save_art(self, key, urls):
        """Save an item's Silo art; a changed image's local address goes in
        art_changed, for the service to drop from Kodi's texture cache."""
        for kind in self.db.set_art(key, urls):
            self.art_changed.update(mapping.art_urls(self.port, key, kind))

    def _fetch_show(self, card):
        series_id = card['content_id']
        return self.client.item(series_id), self.client.seasons(series_id)

    def write_show(self, kodi, item, seasons, library, card=None):
        series_id = item['content_id']
        library_id = str(library['id'])
        row = self.db.get(series_id) or {}
        fields = mapping.show_fields(item)
        path = mapping.show_path(series_id)
        path_id = kodi.add_path(path, date_added=fields['date_added'])
        kodi_id = self._show_for_path(kodi, path_id) or self._own(kodi, 'tvshow', row.get('kodi_id'), path_id=path_id) \
            or kodi.new_id('tvshow', 'idShow')
        self.added_or_removed |= kodi_id != row.get('kodi_id')
        people = mapping.people(item, self.port)
        rating_id = kodi.set_rating(kodi_id, 'tvshow', mapping.ratings(item, self.rating_order))
        unique_id = kodi.set_unique_ids(kodi_id, 'tvshow', mapping.unique_ids(item))
        kodi.write_show(kodi_id, fields, rating_id, unique_id, path_id)
        kodi.set_people(kodi_id, 'tvshow', people)
        kodi.set_genres(kodi_id, 'tvshow', fields['genres'])
        kodi.set_studios(kodi_id, 'tvshow', fields['studios'])
        kodi.set_tags(kodi_id, 'tvshow', [library.get('name')])
        local_art, remote_art = mapping.artwork(item, mapping.SHOW_ART, self.port)
        kodi.set_art(kodi_id, 'tvshow', local_art)
        kodi.set_hero_extra(kodi_id, 'tvshow', 'silotagline', fields['tagline'])
        self.db.put(content_id=series_id, kind='tvshow', library_id=library_id, kodi_id=kodi_id,
                    kodi_path_id=path_id, fingerprint=mapping.fingerprint(card) if card else row.get('fingerprint'),
                    state=None)
        self._save_art(series_id, remote_art)
        self._save_person_art(item)
        wanted, numbers = set(), set()
        for season in seasons:
            number = season.get('season_number')
            if number is None:
                continue
            key = season.get('content_id') or season_key(series_id, number)
            wanted.add(key)
            numbers.add(number)
            season_row = self.db.get(key) or {}
            season_id = kodi.write_season(season_row.get('kodi_id'), kodi_id, number, mapping.season_name(season))
            local_art, remote_art = mapping.artwork(season, mapping.SEASON_ART, self.port, key)
            kodi.set_art(season_id, 'season', local_art)
            self.db.put(content_id=key, kind='season', library_id=library_id, parent_id=series_id,
                        season_number=number, kodi_id=season_id)
            self._save_art(key, remote_art)
        # Records of seasons Silo no longer lists go. One whose number it still
        # lists is a second record of that season (_season_id makes one when
        # an episode comes before its show lists the season): Kodi's row
        # stays. One with no episodes takes its season out of Kodi, but never
        # a row a kept record names.
        records = self.db.children(series_id, 'season')
        gone = [row for row in records if row['content_id'] not in wanted
                and (row['season_number'] in numbers or not self._season_has_episodes(row))]
        dropped = set(row['content_id'] for row in gone)
        kept = set(row['kodi_id'] for row in records if row['content_id'] not in dropped)
        for row in gone:
            if row['season_number'] not in numbers:
                kodi.remove_show_season(kodi_id, row['season_number'], keep=kept)
            self.db.remove(row['content_id'])
        self.changed = True
        self.touched.add(('tvshow', kodi_id))

    def repair_seasons(self, kodi):
        """Once, what the season bookkeeping of 0.67.0 and before left: a
        season recorded twice (by Silo's id, and as season:<series>:<n> by an
        episode that came first) keeps only Silo's record, Kodi's row
        untouched; a show with an episode whose season row was lost (or taken
        by another show or season) is written again by this sync, its
        episodes too, which puts them back in their season."""
        dropped = self.db.drop_duplicate_seasons()
        shows = [row['content_id'] for row in (self.db.by_kodi('tvshow', kodi_id)
                                               for kodi_id in kodi.misplaced_episode_shows()) if row]
        self.db.forget_shows(shows)
        self.log('Seasons: %d duplicate records dropped, %d shows to write again' % (dropped, len(shows)))

    def _season_has_episodes(self, season_row):
        return any(row['season_number'] == season_row['season_number']
                   for row in self.db.children(season_row['parent_id'], 'episode'))

    def _season_id(self, kodi, series_id, number):
        """Kodi's row for a show's season, for its episodes: found by show and
        number, never taken on trust from a record (a row since deleted, or
        now another's, hid the episodes or moved them). Made if missing, as
        when an episode comes before its show lists the season; the season's
        records are pointed at it."""
        show = self.db.get(series_id)
        if not show:
            return None
        season_id = kodi.season_of(show['kodi_id'], number, mapping.season_name({'season_number': number}))
        records = [row for row in self.db.children(series_id, 'season') if row['season_number'] == number]
        for row in records:
            if row['kodi_id'] != season_id:
                self.db.put(**dict(row, kodi_id=season_id))
        if not records:
            self.db.put(content_id=season_key(series_id, number), kind='season', library_id=show['library_id'],
                        parent_id=series_id, season_number=number, kodi_id=season_id)
        return season_id

    def write_episodes(self, kodi, series_id, season_number, episodes, cards=None):
        """Write the episodes of one season listing. cards ({content_id: {'added_at',
        'fingerprint'}}) limits it to those changed."""
        show = self.db.get(series_id)
        if not show:
            return
        kodi.cursor.execute('SELECT 1 FROM tvshowlinkpath WHERE idShow = ? AND idPath = ?',
                            (show['kodi_id'], show['kodi_path_id']))
        if kodi.cursor.fetchone() is None:
            # The show's Kodi row is gone, or another show's now (Kodi hands a
            # freed id on): the episodes would be hidden, or join that show.
            # The next sync writes the show again, then its episodes.
            self.log('Season %s of %s waits: its show has no Kodi row of its own' % (season_number, series_id))
            self.db.forget_shows([series_id])
            return
        path = mapping.show_path(series_id)
        season_id = self._season_id(kodi, series_id, season_number)
        for episode in episodes:
            content_id = episode['content_id']
            if cards is not None and content_id not in cards:
                continue
            card = (cards or {}).get(content_id)
            row = self.db.get(content_id) or {}
            fields = mapping.episode_fields(episode, card.get('added_at') if card else None)
            filename = mapping.play_url(path, content_id, 'episode')
            file_id = kodi.add_file(filename, show['kodi_path_id'], fields['date_added'])
            if row.get('kodi_file_id') and row['kodi_file_id'] != file_id:
                kodi.remove_file(row['kodi_file_id'])
            kodi_id = self._own(kodi, 'episode', row.get('kodi_id'), (file_id, row.get('kodi_file_id'))) \
                or self._existing(kodi, 'episode', 'idEpisode', file_id) or kodi.new_id('episode', 'idEpisode')
            self.added_or_removed |= kodi_id != row.get('kodi_id')
            people = mapping.people(episode, self.port)
            rating_id = kodi.set_rating(kodi_id, 'episode', mapping.ratings(episode, self.rating_order))
            unique_id = kodi.set_unique_ids(kodi_id, 'episode', mapping.unique_ids(episode))
            kodi.write_episode(kodi_id, file_id, fields, rating_id, unique_id, people, show['kodi_id'],
                               season_id, filename, show['kodi_path_id'])
            kodi.set_people(kodi_id, 'episode', people)
            local_art, remote_art = mapping.artwork(episode, mapping.EPISODE_ART, self.port)
            # Its air date as a skin writes dates ("21 Oct 2026"; Kodi's own follows its region).
            local_art.update({k: v for k, v in (('siloaired', mapping.short_date(episode.get('air_date'))),) if v})
            kodi.set_art(kodi_id, 'episode', local_art)
            kodi.set_streams(file_id, mapping.episode_stream_details(episode), fields['runtime'])
            # The season listing carries the resume position; catalog cards don't.
            count, resume, total, last = mapping.play_state(episode)
            kodi.set_play_state(file_id, count, resume, total or fields['runtime'] or 0, last)
            self.db.put(content_id=content_id, kind='episode', library_id=show['library_id'], parent_id=series_id,
                        season_number=season_number, kodi_id=kodi_id, kodi_file_id=file_id,
                        kodi_path_id=show['kodi_path_id'],
                        fingerprint=card['fingerprint'] if card else row.get('fingerprint'),
                        state=mapping.state_fingerprint(episode))
            self._save_art(content_id, remote_art)
            self.touched.add(('episode', kodi_id, show['kodi_id']))
        self.changed = True

    def _remove_episode(self, kodi, row):
        self._remove_episode_row(kodi, row)
        self.db.remove(row['content_id'])
        self.changed = self.added_or_removed = self.rewrote = True

    def _remove_episode_row(self, kodi, row):
        if row.get('kodi_id'):
            if self._own(kodi, 'episode', row['kodi_id'], (row['kodi_file_id'],)):
                kodi.remove_episode(row['kodi_id'], row['kodi_file_id'])
            else:  # its Kodi row is another title's now: only its own file goes
                kodi.remove_file(row['kodi_file_id'])

    def _remove_show(self, kodi, row):
        for child in self.db.children(row['content_id']):
            if child['kind'] == 'episode':
                self._remove_episode_row(kodi, child)
            self.db.remove(child['content_id'])
        if row.get('kodi_id'):
            if self._own(kodi, 'tvshow', row['kodi_id'], path_id=row.get('kodi_path_id')):
                kodi.remove_show(row['kodi_id'], row.get('kodi_path_id'))
            elif row.get('kodi_path_id'):  # its Kodi row is another show's now
                kodi.remove_path_if_unused(row['kodi_path_id'])
        self.db.remove(row['content_id'])
        self.changed = self.added_or_removed = self.rewrote = True

    # ----- single items, from realtime events -----

    @contextmanager
    def quiet_unless_shown_changed(self, key, signature):
        """Write as usual, but leave the library marked unchanged when what the
        rows show (signature: details_fingerprint) is as last written and no
        title came or went: only pictures changed. Then no row reloads (each
        is a Python run, and a burst of new backgrounds reloaded every row
        every few seconds); Kodi drops its cached pictures (art_changed)."""
        changed, structural = self.changed, self.added_or_removed
        previous = self.db.meta(DETAILS_KEY + key)
        yield
        self.db.set_meta(DETAILS_KEY + key, signature)
        if previous == signature and self.added_or_removed == structural:
            self.changed = changed

    def resync_item(self, content_id, library_id=None, excluded=()):
        """Rewrite one title after Silo reports it changed (not one of a
        library the sync leaves out: excluded, as for sync)."""
        try:
            item = self.client.item(content_id)
        except ApiError as error:
            if error.status == 404:
                if not self.household:
                    self.remove_item(content_id)
                return
            raise
        kind = item.get('type')
        row = self.db.get(content_id) or {}
        if kind == 'movie':
            library = self.library_by_id(library_id or row.get('library_id'), excluded)
            if library:
                with self.quiet_unless_shown_changed(content_id, mapping.details_fingerprint(item)):
                    with self.writing() as kodi:
                        self.write_movie(kodi, item, library)
                        # A new date, or watched elsewhere: another of its box set's films may stand for it.
                        kodi.mark_sets(kodi.sets_of([(self.db.get(content_id) or {}).get('kodi_id')]))
        elif kind == 'series':
            library = self.library_by_id(library_id or row.get('library_id'), excluded)
            if library:
                seasons = self.client.seasons(content_id)
                numbers = [s['season_number'] for s in seasons if s.get('season_number') is not None]
                episodes = dict((number, self.client.season_episodes(content_id, number)) for number in numbers)
                signature = json.dumps([mapping.details_fingerprint(item), numbers] + [
                    [mapping.details_fingerprint(e) for e in episodes[number]] for number in numbers])
                with self.quiet_unless_shown_changed(content_id, signature):
                    with self.writing() as kodi:
                        self.write_show(kodi, item, seasons, library)
                    for number in numbers:
                        self.resync_season(content_id, number, episodes[number])
        elif kind == 'episode' and item.get('series_id'):
            if not self.db.get(item['series_id']):
                self.resync_item(item['series_id'], library_id, excluded)
            else:
                self.resync_season(item['series_id'], item.get('season_number'))

    def resync_season(self, series_id, season_number, episodes=None):
        if episodes is None:
            episodes = self.client.season_episodes(series_id, season_number)
            key = '%s:season:%s' % (series_id, season_number)
            with self.quiet_unless_shown_changed(key, json.dumps([mapping.details_fingerprint(e) for e in episodes])):
                with self.writing() as kodi:
                    self.write_episodes(kodi, series_id, season_number, episodes)
            return
        with self.writing() as kodi:
            self.write_episodes(kodi, series_id, season_number, episodes)

    def remove_item(self, content_id):
        row = self.db.get(content_id)
        if not row:
            return
        with self.writing() as kodi:
            if row['kind'] == 'movie':
                self._remove_movie(kodi, row)
            elif row['kind'] == 'tvshow':
                self._remove_show(kodi, row)
            elif row['kind'] == 'episode':
                self._remove_episode(kodi, row)

    # ----- watch state -----

    def apply_states(self, pairs):
        """pairs: [(sync row, card or item)] whose watch state changed."""
        shows = {}
        for batch in chunks(pairs, 100):
            with self.writing() as kodi:
                films = []  # watched or not since: their box sets' films in Unwatched (mark_sets)
                for row, source in batch:
                    count, resume, total, last = mapping.play_state(source)
                    self.db.set_state(row['content_id'], mapping.state_fingerprint(source))
                    if not row.get('kodi_file_id'):
                        continue
                    was = kodi.play_state(row['kodi_file_id'])
                    if same_play_state(was, count, resume):
                        # Kodi has it already (it wrote its own on stop, and Silo
                        # confirms it after): nothing for the lists to reload for.
                        continue
                    kodi.set_play_state(row['kodi_file_id'], count, resume, total, last)
                    self.changed = True
                    self.touched.add(self._title(row, shows))
                    if row['kind'] == 'movie' and bool(was[0]) != bool(count):
                        films.append(row['kodi_id'])
                kodi.mark_sets(kodi.sets_of(films))

    def mark_box_sets(self, movie_ids):
        """These movies (Kodi's ids) were watched, or not, in Kodi: which film
        stands for their box sets among the unwatched (kodidb.set_members)."""
        with self.writing() as kodi:
            sets = kodi.sets_of(movie_ids)
            if kodi.mark_sets(sets):
                self.changed = True

    def refresh_state(self, content_id):
        """Re-read one title's watch state after Silo reports a change."""
        row = self.db.get(content_id)
        if not row:
            return
        if row['kind'] in ('movie', 'episode'):
            self.apply_states([(row, self.client.item(content_id))])
        elif row['kind'] == 'tvshow':
            pairs = []
            for season in set(child['season_number'] for child in self.db.children(content_id, 'episode')):
                for episode in self.client.season_episodes(content_id, season):
                    episode_row = self.db.get(episode['content_id'])
                    if episode_row and episode_row['state'] != mapping.state_fingerprint(episode):
                        pairs.append((episode_row, episode))
            self.apply_states(pairs)

    def apply_progress(self, entries):
        """Progress list entries (from /progress) -> Kodi resume points."""
        pairs = []
        for entry in entries:
            row = self.db.get(entry.get('media_item_id'))
            if not row or row['kind'] not in ('movie', 'episode'):
                continue
            source = {'duration_seconds': entry.get('duration_seconds'),
                      'position_seconds': entry.get('position_seconds'),
                      'user_state': {'played': entry.get('completed')},
                      'progress_updated_at': entry.get('updated_at')}
            # The feed only holds changes since the last check, and positions
            # aren't in the state comparison, so apply every entry.
            pairs.append((row, source))
        self.apply_states(pairs)

    def sync_history(self, since=None):
        """Kodi's "last played" dates from Silo's watch history, which comes
        newest first: read back to `since` (all of it the first time) and
        return the newest watch time seen, to pass as `since` next time."""
        latest = {}
        newest = None
        seen = undated = 0
        sources = {}
        for entry in self.scanning(self.client.history()):
            seen += 1
            watch = entry.get('watch') or {}
            stamp = watch.get('watched_at')
            if not stamp:
                undated += 1
                continue
            sources[watch.get('source') or '?'] = sources.get(watch.get('source') or '?', 0) + 1
            if since and stamp <= since:
                break
            newest = newest or stamp
            content_id = watch.get('media_item_id') or entry.get('content_id')
            latest.setdefault(content_id, stamp)  # the first one seen is the latest
        pairs, shows = [], {}
        for content_id, stamp in latest.items():
            row = self.db.get(content_id)
            if row and row['kind'] in ('movie', 'episode') and row.get('kodi_file_id'):
                pairs.append((row['kodi_file_id'], mapping.kodi_datetime(stamp), self._title(row, shows)))
        updated = 0
        for batch in chunks(pairs, 200):
            with self.writing() as kodi:
                for file_id, last_played, title in batch:
                    if kodi.set_last_played(file_id, last_played):
                        updated += 1
                        self.touched.add(title)
        if updated:
            self.changed = True
        self.log('Watch history: %d entries read (%d undated, sources %s), %d titles, %d last-played dates '
                 'updated%s' % (seen, undated, sources, len(latest), updated, ' (full read)' if not since else ''))
        return newest or since

    # ----- helpers -----

    def _existing(self, kodi, table, column, file_id):
        kodi.cursor.execute('SELECT %s FROM %s WHERE idFile = ?' % (column, table), (file_id,))
        found = kodi.cursor.fetchone()
        return found[0] if found else None

    def _own(self, kodi, kind, kodi_id, files=(), path_id=None):
        """kodi_id, the Kodi id recorded for a title, while Kodi's row with it
        is still the title's (a film's or episode's holds one of its files, a
        show's is linked to its folder) or is gone (written again with it);
        None once another title has it, as Kodi hands a freed id to the next
        title added: writing it would overwrite that title, deleting it
        would take it out of Kodi."""
        if not kodi_id:
            return None
        if kind == 'tvshow':
            kodi.cursor.execute('SELECT EXISTS (SELECT 1 FROM tvshow WHERE idShow = ?), '
                                'EXISTS (SELECT 1 FROM tvshowlinkpath WHERE idShow = ? AND idPath = ?)',
                                (kodi_id, kodi_id, path_id))
            exists, linked = kodi.cursor.fetchone()
            return kodi_id if linked or not exists else None
        table, column = ('movie', 'idMovie') if kind == 'movie' else ('episode', 'idEpisode')
        kodi.cursor.execute('SELECT idFile FROM %s WHERE %s = ?' % (table, column), (kodi_id,))
        found = kodi.cursor.fetchone()
        return kodi_id if found is None or found[0] in files else None

    def _title(self, row, shows):
        """A title as the service's details cache knows it (touched): an
        episode with its show's Kodi id, so only that show is forgotten with
        it. shows ({series id: Kodi id}) saves looking a show up twice."""
        if row['kind'] != 'episode':
            return row['kind'], row.get('kodi_id')
        if row['parent_id'] not in shows:
            shows[row['parent_id']] = (self.db.get(row['parent_id']) or {}).get('kodi_id')
        return 'episode', row.get('kodi_id'), shows[row['parent_id']]

    def _show_for_path(self, kodi, path_id):
        kodi.cursor.execute('SELECT idShow FROM tvshowlinkpath WHERE idPath = ?', (path_id,))
        found = kodi.cursor.fetchone()
        return found[0] if found else None

    def _save_person_art(self, item):
        for key, url in mapping.person_art(item).items():
            self._save_art(key, {'thumb': url})
