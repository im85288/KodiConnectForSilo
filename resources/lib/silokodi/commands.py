# -*- coding: utf-8 -*-
"""The service's commands: what the plugin and a skin ask it for through the
relay (http://127.0.0.1:<port>/command/<name>?...), answered as JSON. A
function of the service: its client, store, sync database and published rows."""
import functools
import json
import random
from concurrent.futures import ThreadPoolExecutor

import requests
import xbmc

from . import episodegaps, errors, kodi, mapping, pagefacts, playback, playersubs, trackchoice
from . import rows as home_cards
from .api import ApiError
from .sync import WIDE_SECTIONS

PERSONAL_LISTS = {'watchlist': ('/watchlist', 30160), 'favorites': ('/favorites', 30161),
                  'history': ('/history', 30162)}

# A row slower than this (seconds) logs where its time went: Silo, or Kodi's library details.
ROW_SLOW = 1.0


# Silo unreachable or refusing: the command answers {'error': ...}.
SILO_ERRORS = (ApiError, requests.RequestException)

# Silo lookups an info page or a card's menu waits on, asked at once: one
# after another they took the sum of their round trips (up to six).
LOOKUP_WORKERS = 6


def at_once(calls, partial=True):
    """Run {name: callable} together; {name: its answer}. partial: leave out
    any Silo refused or couldn't be reached for (the page goes without that
    part); else that error, as asking one by one would have raised it."""
    if not calls:
        return {}
    with ThreadPoolExecutor(min(LOOKUP_WORKERS, len(calls))) as pool:
        running = [(name, pool.submit(call)) for name, call in calls.items()]
    found = {}
    for name, future in running:
        try:
            found[name] = future.result()
        except SILO_ERRORS:
            if not partial:
                raise
    return found


def handle(service, name, query):
    """The command's answer: a dict; {'ok': True} for one with nothing to say."""
    command = COMMANDS.get(name)
    if command is None:
        return {'error': 'unknown command'}
    try:
        answer = command(service, query)
    except SILO_ERRORS as error:
        kodi.log_warning('Command %s: %s' % (name, error))
        return {'error': errors.plain(error)}
    return {'ok': True} if answer is None else answer


# ----- the service's state -----

def signed_in(service, query):
    service.store.reload()
    service.signed_out_notice = False
    service.stop_listener()
    service.next_sync = 0


def profile_switched(service, query):
    # Another profile: its own rows, requests and watch states.
    service.store.reload()
    service.stop_listener()
    service.forget_rows()
    service.db.set_meta('history_since', None)  # its own watch history, from the start
    service.enqueue('layout')
    service.next_sync = 0


def signout(service, query):
    service.client.logout()
    service.stop_listener()
    service.store.sign_out()


# How long the plugin's own requests (switching profile: the choice, then a
# PIN) may take on the stored token: only the service refreshes it (api.py).
PLUGIN_TOKEN_FOR = 10 * 60


def fresh_token(service, query):
    # Before the plugin asks Silo itself, the stored token gets long enough left.
    service.client.ensure_fresh_token(margin=PLUGIN_TOKEN_FOR)


def sync(name):
    def run(service, query):
        service.enqueue(name)
        if name == 'fullsync':
            return {'waiting': service.playing()}  # a sync waits for playback to stop
    return run


def top10(service, query):
    # The Top 10 rows changed in the settings: Home's layout and cards again.
    service.enqueue('layout')


# ----- a title -----

def tint(service, query):
    # For an info page opened by the plugin: the title's ambient tint,
    # its trailer, (a film or series) whether it's on the watchlist and
    # your rating, and (videos=1) its videos.
    try:
        item = service.client.item(query.get('id') or '')
    except SILO_ERRORS:
        return {'tint': ''}
    answer = {'tint': mapping.ambient_tint(item.get('poster_thumbhash') or ''),
              'trailer': mapping.trailer_key(item), 'watchlist': '', 'rating': ''}
    # The page's colours as Silo's apps sample them, from the backdrop (else the poster).
    colours = pagefacts.tints(item.get('backdrop_thumbhash') or item.get('poster_thumbhash') or '')
    if colours:
        answer['tint'] = colours['base']
    answer['page_colours'] = pagefacts.page_colours(colours)
    service.offer_theme(item)
    content_id = item.get('content_id') or query.get('id')
    lookups = {}
    if query.get('videos') == '1':
        # Its Trailers & More row, from the same lookup.
        lookups['videos'] = functools.partial(service.title_videos, content_id, item)
    if query.get('also_in') == '1':
        # Its Also In row, with the rest (one call from the info page).
        lookups['also_in'] = functools.partial(service.also_in, content_id)
    want_tracks = query.get('tracks') == '1' and item.get('type') in ('movie', 'episode')
    if want_tracks:
        # The Audio and Subtitles choices kept on Silo, for the info line.
        lookups.update(('pref:' + kind, call) for kind, call in track_lookups(service, item).items())
    if item.get('type') in ('movie', 'series'):
        lookups['watchlist'] = functools.partial(service.client.in_watchlist, item['content_id'])
        lookups['rating'] = functools.partial(service.client.rating, item['content_id'])
    found = at_once(lookups)
    for name in ('videos', 'also_in'):
        if name in found:
            answer[name] = found[name]
    if 'watchlist' in found:
        answer['watchlist'] = 'true' if found['watchlist'] else 'false'
    if 'rating' in found:
        answer['rating'] = str(found['rating'])  # '0': not rated
    if want_tracks:
        answer['tracks'] = track_lines(service, item, dict((kind, found.get('pref:' + kind)) for kind in PREF_PATHS))
    return answer


PREF_PATHS = {'audio': '/audio-prefs/%s', 'subtitles': '/subtitle-prefs/%s'}


def _track_choice(service, query):
    """(kind, the title's details, the file Play would start, Silo's pref key,
    its stored choice or None) for an info page's Audio or Subtitles button."""
    kind = query.get('kind') if query.get('kind') in PREF_PATHS else 'audio'
    item = service.client.item(query.get('id') or '')
    version = mapping.default_version(item, kodi.setting('max_resolution') or '1080p') or {}
    key = trackchoice.pref_key(item)
    try:
        pref = service.client.get(PREF_PATHS[kind] % key) if key else None
    except ApiError as error:
        if error.status != 404:
            raise
        pref = None  # none stored
    return kind, item, version, key, pref


def _options(kind, version, pref):
    if kind == 'audio':
        return trackchoice.audio_options(version, pref)
    return trackchoice.subtitle_options(version, pref)


def tracks(service, query):
    # An info page's Audio or Subtitles button: the list to choose from.
    kind, item, version, key, pref = _track_choice(service, query)
    options, current = _options(kind, version, pref)
    return {'options': options, 'current': current, 'key': key,
            'series': item.get('type') == 'episode' or item.get('type') == 'series'}


def track_set(service, query):
    # A choice from that list, kept on Silo (Auto forgets it); the info line's new text.
    kind, item, version, key, pref = _track_choice(service, query)
    choice = query.get('choice') or trackchoice.AUTO
    if not key:
        return {'error': 'Silo has no id for this title.'}
    body = trackchoice.audio_body(version, choice) if kind == 'audio' else trackchoice.subtitle_body(version, choice)
    if body is None:
        if pref is not None:
            service.client.request('DELETE', PREF_PATHS[kind] % key)
        choice = trackchoice.AUTO
    else:
        service.client.request('PUT', PREF_PATHS[kind] % key, body=body)
    options, _ = _options(kind, version, None)
    return {'line': trackchoice.line(options, choice)}


def track_lookups(service, item):
    """{kind: a call for the title's stored Audio or Subtitles choice}: none
    without Silo's key for them or a version for Play to start."""
    version = mapping.default_version(item, kodi.setting('max_resolution') or '1080p')
    key = trackchoice.pref_key(item)
    if not key or not version:
        return {}
    return dict((kind, functools.partial(service.client.get, PREF_PATHS[kind] % key)) for kind in PREF_PATHS)


def track_lines(service, item, prefs=None):
    """The info line's texts for a title's stored choices, {'audio', 'subtitles'}
    ('' where Auto): for the page as it opens. prefs: Silo's stored choices
    by kind, when asked for already (tint asks with its other lookups)."""
    version = mapping.default_version(item, kodi.setting('max_resolution') or '1080p') or {}
    if prefs is None:
        prefs = at_once(track_lookups(service, item))
    lines = {}
    for kind in PREF_PATHS:
        options, current = _options(kind, version, prefs.get(kind))
        lines[kind] = trackchoice.line(options, current)
    return lines


def watchlist(service, query):
    # Add a title to the watchlist or take it off; the lists refresh.
    content_id = query.get('id') or ''
    if query.get('add') == '1':
        service.client.add_to_watchlist(content_id)
    else:
        service.client.remove_from_watchlist(content_id)
    service.personal.refresh_soon(['/watchlist'])
    return {'watchlist': 'true' if query.get('add') == '1' else 'false'}


def rate(service, query):
    # Rate a film or series 1 to 10 (half stars), or 0 to take the rating away.
    try:
        rating = max(0, min(10, int(query.get('rating') or 0)))
    except ValueError as error:
        return {'error': str(error)}
    service.client.rate(query.get('id') or '', rating)
    return {'rating': str(rating)}


def card(service, query):
    # A card's menu (a library title): its title (an episode's show),
    # and whether it's on the watchlist, rated and Not interested.
    row = service.db.by_kodi(query.get('type') or '', query.get('dbid') or '')
    if not row:
        return {'error': kodi.string(30285)}
    title = row.get('parent_id') if row.get('kind') == 'episode' else row['content_id']
    found = at_once({'watchlist': functools.partial(service.client.in_watchlist, title),
                     'rating': functools.partial(service.client.rating, title),
                     'not_interested': functools.partial(service.client.not_interested, title)}, partial=False)
    return dict(found, content_id=title)


def not_interested(service, query):
    service.client.set_not_interested(query.get('id') or '', query.get('on') == '1')
    # Silo rebuilds its rows within seconds: Home's cards after that.
    service.home_cards_soon(delay=20)
    return {'not_interested': query.get('on') == '1'}


def dismiss(service, query):
    return service.dismiss(query.get('type') or '', query.get('dbid') or '')


def recents_remove(service, query):
    return service.recents_remove(query.get('key') or '', query.get('programme') or '')


def also_in(service, query):
    return {'collections': service.also_in(query.get('id') or '')}


def videos(service, query):
    return {'videos': service.title_videos(query.get('id') or '')}


def person(service, query):
    return service.person(query.get('id'), query.get('name'))


# ----- subtitles while playing -----

def subtitle_search(service, query):
    # The Options sheet's Search online: Silo's providers for the playing file.
    session = service.playback.active
    file_id = (session.plan.get('effective_media_file_id') if session else None) or ''
    if not file_id:
        return {'error': kodi.string(30196)}
    if not service.client.subtitle_search_enabled():
        return {'error': kodi.string(30201)}
    return {'results': service.client.search_subtitles(file_id, playersubs.subtitle_languages())}


def subtitle_get(service, query):
    # Store the chosen result with the file, then play on from the same
    # moment: Silo serves a subtitle only through a session that lists it.
    session = service.playback.active
    row = service.db.get(session.content_id) if session else None
    if not row or row.get('kodi_id') is None or row.get('kind') not in ('movie', 'episode'):
        return {'error': kodi.string(30196)}
    try:
        result = json.loads(query.get('result') or '{}')
    except ValueError as error:
        return {'error': str(error)}
    stored = service.client.download_subtitle(session.plan.get('effective_media_file_id'), result)
    try:
        position = xbmc.Player().getTime()
    except RuntimeError:
        position = 0
    service.subtitle_pick = (str(stored.get('id') or ''), position)
    if isinstance(session, playback.DirectSession):
        service.playback.stream_next_start(session.content_id)
    key = 'movieid' if row['kind'] == 'movie' else 'episodeid'
    kodi.jsonrpc('Player.Open', item={key: row['kodi_id']}, options={'resume': False})
    return {'subtitle': stored.get('id')}


# ----- direct paths -----

# Titles Check direct paths tries from each library: films, and an episode of
# each of as many shows. Each costs a Silo lookup and Kodi asking the share.
DIRECT_CHECK_EACH = 2


def direct_samples(db, each=DIRECT_CHECK_EACH):
    """A few titles of each synced library, to try their files."""
    picked = []
    for library_id in db.libraries():
        films = db.content_ids('movie', library_id)
        picked += random.sample(films, min(each, len(films)))
        shows = db.content_ids('tvshow', library_id)
        for show in random.sample(shows, min(each, len(shows))):
            episodes = db.children(show, 'episode')
            if episodes:
                picked.append(random.choice(episodes)['content_id'])
    return picked


def direct_check(service, query):
    """Settings' Check direct paths: a few titles of each library, each one's
    file through the folder settings, and whether Kodi opens it there. The
    lines to show, with the first path of each kind that failed."""
    settings = service.playback_settings()
    samples = direct_samples(service.db)
    items = at_once({content_id: functools.partial(service.client.item, content_id) for content_id in samples},
                    partial=False)
    opened = no_path = 0
    unfolded = unopened = None
    for content_id in samples:
        version = mapping.default_version(items[content_id], settings['max_resolution'])
        path, why = playback.direct_target(version, settings['direct_folders'], kodi.file_exists)
        if why is None:
            opened += 1
        elif why == playback.NO_FILE_PATH:
            no_path += 1
        elif why == playback.NO_FOLDER:
            unfolded = unfolded or version['file_path']
        else:
            unopened = unopened or playback.without_login(path)
    tried = len(samples)
    if not tried:
        lines = [kodi.string(30339)]
    elif no_path == tried:
        lines = [kodi.string(30335)]
    else:
        lines = [kodi.string(30334) % tried if opened == tried else kodi.string(30338) % (opened, tried)]
        lines += [kodi.string(30336) % unfolded] if unfolded else []
        lines += [kodi.string(30337) % unopened] if unopened else []
    if tried and not settings['direct_paths']:
        lines.append(kodi.string(30340))
    return {'lines': lines}


# ----- Home, rows and requests -----

def sections(service, query):
    found = service.home_sections()
    for section in found:
        section['ranked'] = str(section['id']) in service.ranked
        section['wide'] = section['type'] in WIDE_SECTIONS
    return {'sections': found}


def request_cards(service, query):
    return {'cards': service.request_cards(query.get('row') or 'mine')}


def request_detail(service, query):
    return mapping.request_summary(service.client.request_detail(query.get('type') or 'movie',
                                                              query.get('tmdb') or ''))


def request(service, query):
    seasons = [int(n) for n in (query.get('seasons') or '').split(',') if n.strip().isdigit()]
    answer = service.make_request(query.get('type') or 'movie', query.get('tmdb') or '', seasons)
    service.home_cards_soon()  # Your requests shows it
    return answer


def episode_gaps(service, query):
    """A season's missing and upcoming episodes (episodegaps.season_gaps)."""
    if not query.get('id') or not str(query.get('season') or '').isdigit():
        return {'episodes': [], 'request': None}
    return episodegaps.season_gaps(service.client, query['id'], int(query['season']))


def season_request(service, query):
    """A season's request state, or with send=1 its request sent (as the state
    offers it). Its missing cards are read again after."""
    series, season = query.get('id') or '', str(query.get('season') or '')
    item = episodegaps.season_id(service.client, series, season) if series and season.isdigit() else ''
    if not item:
        return {'state': 'none'}
    state = episodegaps.request_state(service.client, item)
    if query.get('send') != '1' or state['state'] != 'requestable' or not state.get('body'):
        state.pop('body', None)
        return state
    answer = service.client.create_request(state['body'])
    episodegaps.forget(series, season)
    service.discover_rows.clear()  # Discover's cards show each title's request state
    service.home_cards_soon()  # Your requests shows it
    return {'state': 'sent', 'answer': mapping.REQUEST_STATES.get(answer.get('state'), 'Requested')}


def collections(service, query):
    return {'collections': service.library_collections(query.get('libraries') or '')}


def custom_row(service, query):
    # A custom menu's row (Skyline's custom pages): its items, kept by the service.
    return {'items': service.custom_rows.items(query.get('row') or '')}


def list_libraries(service, query):
    excluded = service.excluded()
    return {'libraries': [{'id': str(library['id']), 'name': library.get('name') or '',
                           'type': library.get('type') or '',
                           'synced': str(library['id']) not in excluded}
                          for library in service.syncer.libraries()]}


def widget(service, query):
    if query.get('collection'):
        # With the saved library details, as other rows: looking each
        # title up in Kodi took 13 s for 191 on a SHIELD.
        return {'items': service.with_details(service.collection_items(query.get('library'), query['collection']))}
    if query.get('person'):
        return {'items': service.with_details(service.person_items(query['person'], query.get('type')))}
    if query.get('section') == 'comingsoon':
        return {'items': service.with_details(service.coming_soon()), 'title': kodi.string(30191)}
    if query.get('section') in PERSONAL_LISTS:
        path, title = PERSONAL_LISTS[query['section']]
        return {'items': service.with_details(service.personal_items(path)), 'title': kodi.string(title)}
    return section_row(service, query)


def section_row(service, query):
    """One of Silo's Home sections (or a library's): its items, numbered for a ranked row."""
    section = query.get('section') or 'continue_watching'
    items = service.with_details(service.widget_items(section, query.get('library')))
    silo = getattr(service.row_timing, 'silo', 0.0)
    details, asked = getattr(service.row_timing, 'details', (0.0, 0))
    if silo + details > ROW_SLOW:
        kodi.log('Row %s: %d items, Silo %.2f s, library details %.2f s (%d asked of Kodi)'
                 % (section, len(items), silo, details, asked))
    if not query.get('library'):
        numbered = str(section) in service.ranked
        placed = home_cards.ranking(service.row_titles.get((None, str(section))))
        for number, item in enumerate(items[:home_cards.CARDS], 1):
            if numbered:
                item['rank'] = str(number)
            if placed and number <= home_cards.PLACES:
                item['place'] = str(number)
    # The title Silo just sent with the items (it names a ranked
    # row), else the one last published.
    title = service.row_titles.get((query.get('library') or None, str(section))) \
        or service.row_title(section, query.get('library'))
    return {'items': items, 'title': title}


def camera(service, query):
    """OK on a camera's tile (Skyline's Cameras page) or on the doorbell panel: play it live."""
    service.cameras.play(query.get('id', ''), from_panel=query.get('panel') == '1')


def multiview(service, query):
    """Skyline's Multiview page's buttons and tiles (multiview.py): Channels, Live now, a layout,
    OK on a tile, Menu or a long OK on a tile (action=menu: the keymap); and Multiview from
    what's on (action=start: the Live TV overlay's button, the options panel's Watch in
    Multiview with the programme's channel).
    On a thread: the channel list waits for the viewer, and a tile waits for the server."""
    action = query.get('action')
    if action == 'pick':
        kodi.background('multiview-pick', service.multiview.pick)
    elif action == 'start':
        kodi.background('multiview-start', service.multiview.start_from, query.get('channel') or '')
    elif action == 'layout':
        kodi.background('multiview-layout', service.multiview.set_layout, query.get('layout') or '')
    elif action == 'live':
        kodi.background('multiview-live', service.multiview.live_now)
    elif action == 'menu':
        kodi.background('multiview-menu', service.multiview.menu)
    elif action == 'full' and str(query.get('n') or '').isdigit():
        kodi.background('multiview-full', service.multiview.full, int(query['n']))
    else:
        return {'error': 'Multiview: no such action'}


def info_restore(service, query):
    """An info page reopened along the trail (infotrail.py): focus the card
    picked there once the page shows; on a thread, as it waits for the page."""
    from . import infotrail
    try:
        wanted = json.loads(query.get('restore') or '{}')
    except ValueError:
        wanted = {}
    if query.get('page') and isinstance(wanted, dict):
        kodi.background('info-restore', infotrail.restore, query['page'], wanted)


COMMANDS = {
    'info_restore': info_restore, 'camera': camera, 'multiview': multiview,
    'signed_in': signed_in, 'profile_switched': profile_switched, 'signout': signout, 'fresh_token': fresh_token,
    'sync': sync('sync'), 'fullsync': sync('fullsync'), 'reset': sync('reset'), 'top10': top10,
    'tint': tint, 'tracks': tracks, 'track_set': track_set, 'watchlist': watchlist, 'rate': rate, 'card': card, 'not_interested': not_interested,
    'dismiss': dismiss, 'recents_remove': recents_remove, 'also_in': also_in, 'videos': videos, 'person': person,
    'subtitle_search': subtitle_search, 'subtitle_get': subtitle_get, 'direct_check': direct_check,
    'sections': sections, 'requests': request_cards, 'request_detail': request_detail, 'request': request,
    'episode_gaps': episode_gaps, 'season_request': season_request,
    'collections': collections, 'custom_row': custom_row, 'list_libraries': list_libraries, 'widget': widget,
}
