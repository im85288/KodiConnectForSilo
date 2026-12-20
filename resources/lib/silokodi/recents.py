# -*- coding: utf-8 -*-
"""Skyline's Recents page, left of Home in the bar as Sky OS 2.0 has it:
where you left off, newest first, in three rows.

- Pick Up Where You Left Off: Silo's part-watched films and episodes
  (Kodi's library, which the add-on keeps in step with Silo), programmes
  watched from Live TV's catch-up, and the IPTV playlist server's kept
  highlights, each with how far through it is. YouTube isn't here (the
  user's choice): it's a place.
- Channels: the TV page's Recent Channels (the cards the service last
  published for it, silo.tv.1.N.*).
- Places: Multiview, a match's centre, Sports, Cameras and the YouTube
  screen, as last opened.

The service samples what plays every SAMPLE seconds and which place shows
each second (Tracker); what's kept is the profile's recents.json. OK on a
card does its hero's first button: Resume, Watch or Open. From the
beginning plays it again from its start; Remove leaves it out until it's
watched or opened again (a Silo title also leaves Silo's Continue
Watching, as Home's Remove does)."""
import json
import os
import re
import threading
import time
from urllib.parse import quote

from . import fileio, kodi

FILE = 'recents.json'
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
CONTINUE_ROW, CHANNELS_ROW, PLACES_ROW = 'continue', 'channels', 'places'
ROWS = ((CONTINUE_ROW, 'Pick Up Where You Left Off'), (CHANNELS_ROW, 'Channels'), (PLACES_ROW, 'Places'))
CARDS = 12
# What Skyline's Recents page reads of a card (silo.recents.R.N.*): the TV
# page's fields, a Silo title's dbid and dismiss (the Play key's, and its card
# menu's Remove from Continue Watching, which leaves Recents too), the hero's three
# buttons: its first's label (Resume, Watch, Open: tv.play is its action),
# From the beginning's action and Remove's, and a Silo title's hero as Home's
# (HOME_HERO: its logo, age rating, quality badges and ratings).
HOME_HERO = ('art.clearlogo', 'mpaa', 'badge1', 'badge2', 'badge3', 'dv', 'rating.imdb', 'rating.tmdb',
             'rating.rtcritic')
# A place card's preview (place_preview), which Skyline draws by its kind:
# 'grid' (up to four pictures, 2x2: the cameras' stills, Multiview's
# channels), 'house' (the Home page's house and its power flows, read live)
# or 'match' (the two sides' badges and the score).
PLACE_FIELDS = ('place.kind', 'place.grid1', 'place.grid2', 'place.grid3', 'place.grid4', 'place.badge1',
                'place.badge2', 'place.score')
CARD_FIELDS = ('type', 'dbid', 'dismiss', 'label', 'card.title', 'card.sub', 'card.wide_sub', 'hero.title', 'hero.meta',
               'hero.facts', 'hero.detail', 'plot', 'tint', 'percent', 'left', 'art.landscape', 'art.fanart',
               'tv.play', 'tv.logo', 'tv.recent', 'tv.tag', 'tv.icon', 'recents.verb', 'recents.start',
               'recents.remove') + HOME_HERO + PLACE_FIELDS
# Silo's pages whose published cards (rows.py) carry a title's colour, Home's first.
TINT_PAGES = ('home', 'movies', 'series')
PAGE_SHOWN = 'Window.IsActive(home) + String.IsEqual(Window(Home).Property(silo.page),recents)'

SAMPLE = 10  # seconds between looks at what plays
MIN_WATCH = 60  # seconds a sitting plays something before it counts (zapping past it doesn't)
LIVE_SLACK = 120  # a channel's picture this close to now is live (or paused a moment), not catch-up
SAVE_STEP = 60  # seconds a play moves on before its place is saved again
END_LEFT = 120  # seconds from its end, or END_SHARE of it, a play counts as watched and leaves the row
END_SHARE = 0.05
BACK = 10  # seconds before where it stopped that Resume carries on from
KEEP = 30  # plays kept, newest first
CATCHUP_DAYS = 8  # days back a catch-up's picture can be from (moments.FORGET's)
GUIDE_KEEP = 600  # seconds a channel's guide is kept for finding what its catch-up shows
PLACE_AFTER = 3  # seconds a place shows before it counts as opened
HIGHLIGHT_FILE = re.compile(r'/highlights/([A-Za-z0-9._-]+)\.ts(?:$|[?#])')
# Skyline's caption tags (build_home.py TV_TAGS): where a programme comes from.
CATCH_UP_TAG, HIGHLIGHTS_TAG, IPLAYER_TAG = 'CATCH UP', 'HIGHLIGHTS', 'iPLAYER'
# The hero's wash for a card whose picture has no colour (an iPlayer
# programme's, a channel's logo): a dark slate, not the page's black.
PLAIN_TINT = 'FF29313D'
IPLAYER_EPISODE = re.compile(r'/iplayer/episode/([a-z0-9]+)')
IN_PROGRESS = {'field': 'inprogress', 'operator': 'true', 'value': ''}
NEWEST = {'method': 'lastplayed', 'order': 'descending'}

# What a place card's live line reads (live_values): the house's, the cameras'
# and the Sports page's values as the add-on last published them.
# mv.last: Multiview's channels as the playlist server last had them (multiview.py).
LIVE_KEYS = ('house.battery', 'house.grid.sub', 'house.door', 'cam.recent.ring', 'cam.count', 'hub.backdrop',
             'hub.team.badge', 'hub.next.heading', 'hub.next.title', 'mv.last') + tuple('cam.%d.image' % n
                                                                                      for n in range(1, 5))
# YouTube's place shows its first recommended video (youtube_recommended), asked
# for again as Recents opens once it's YOUTUBE_FRESH old.
RECOMMENDED = 'plugin://plugin.video.youtube/special/recommendations/'
YOUTUBE_FRESH = 1800

# Places, the first showing counts (a match's centre opens over Sports):
# name, when it shows, its card's title, icon (Skyline's media) and line.
PLACES = (('match_centre', 'Window.IsVisible(1187)', 'Match Centre', 'silo/sports_hub.png',
           "The match's stats, line-ups and timeline."),
          ('sports', 'Window.IsVisible(1186)', 'Sports', 'silo/sports_hub.png', "Scores, fixtures and what's on."),
          ('multiview', 'Window.IsVisible(1179)', 'Multiview', 'silo/multiview.png', 'Two to four channels at once.'),
          ('cameras', 'Window.IsVisible(1185)', 'Cameras', 'silo/camera_icon.png', 'The cameras, live.'),
          # Skyline's Home page (the house button), as its heading calls it.
          ('house', 'Window.IsVisible(1178)', 'Home', 'silo/house_icon.png', 'The house at a glance.'),
          ('youtube', 'Window.IsVisible(youtube-tv.xml)', 'YouTube', 'silo/youtube_mark.png', "YouTube's TV screen."))
# Each place's colour: its card's tile under its icon when it has nothing of its
# own to show (Skyline's place_tile.png, coloured with it), and the page's wash.
PLACE_TINTS = {'match_centre': 'FF2667A6', 'sports': 'FF1E8049', 'multiview': 'FF6544B0', 'cameras': 'FF1C7F88',
               'house': 'FFA4692A', 'youtube': 'FFB0282C'}
ANY_PLACE = ' | '.join(place[1] for place in PLACES)
PLACE = {place[0]: place for place in PLACES}
YOUTUBE_TAB = 9013  # Skyline's bar button for the YouTube screen (build_home.py)
WINDOWS = {'multiview': 1179, 'cameras': 1185, 'house': 1178}

LOCK = threading.Lock()  # the service's threads (its loop, the relay's commands) share the file


# ----- the file -----

def path():
    return os.path.join(kodi.profile_dir(), FILE)


def load(where=None):
    """{'plays': {key: play}, 'places': {name: place}, 'hidden': {'movie:12': when}}."""
    try:
        with open(where or path(), encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    for key in ('plays', 'places', 'hidden'):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def save(data, where=None):
    fileio.write_json(where or path(), data)


def play_key(entry):
    if entry.get('kind') == 'catchup':
        return 'catchup:%d:%d' % (entry['channel_id'], entry['start'])
    return 'highlights:%s' % entry.get('id')


def finished(entry):
    total = entry.get('total') or 0
    return bool(total) and total - (entry.get('position') or 0) <= max(END_LEFT, total * END_SHARE)


def trim(data, keep=KEEP):
    newest = sorted(data['plays'], key=lambda key: data['plays'][key].get('when') or 0, reverse=True)
    for key in newest[keep:]:
        del data['plays'][key]


def forget(key, where=None):
    """Remove for a play or a place: gone until it's watched or opened again."""
    with LOCK:
        data = load(where)
        kind, _, name = key.partition(':')
        gone = data['places'].pop(name, None) if kind == 'place' else data['plays'].pop(key, None)
        if gone is not None:
            save(data, where)
    return gone is not None


def hide(kind, dbid, now=None, where=None):
    """Remove for a Silo title or an iPlayer episode: left out until it's played again (Kodi's
    last played moves on)."""
    with LOCK:
        data = load(where)
        data['hidden']['%s:%s' % (kind, dbid)] = int(now or time.time())
        save(data, where)


def hidden(data, kind, dbid, when):
    gone = data['hidden'].get('%s:%s' % (kind, dbid))
    return gone is not None and (when or 0) <= gone


# ----- what plays -----

def local_midnight(moment):
    day = time.localtime(moment)
    return time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))


def programme_at(guide, seconds, title, now, days=CATCHUP_DAYS):
    """What a picture seconds into its day (PVR.TimeShiftCur's time) shows,
    as (programme, the picture's time): Kodi gives the time of day alone, so
    each day back is tried; the programme titled as Kodi's player says
    wins, then the latest. None when the guide has nothing then."""
    found = []
    for back in range(days + 1):
        at = int(local_midnight(now - back * 86400) + seconds)
        if at > now:
            continue
        found += [(programme['title'] == title, at, programme) for programme in guide
                  if programme['start'] <= at < programme['end']]
    if not found:
        return None
    _, at, programme = max(found, key=lambda f: (f[0], f[1]))
    return programme, at


def channel_guide(channel_id):
    """A channel's programmes from Kodi's guide: title, start and end (epoch), picture and plot."""
    from .channels import utc_seconds
    from .tvrows import without_marks
    answer = kodi.jsonrpc('PVR.GetBroadcasts', channelid=int(channel_id),
                          properties=['title', 'starttime', 'endtime', 'thumbnail', 'plot']) or {}
    guide = []
    for broadcast in answer.get('broadcasts') or []:
        try:
            start, end = utc_seconds(broadcast['starttime']), utc_seconds(broadcast['endtime'])
        except (KeyError, TypeError, ValueError):
            continue
        guide.append({'title': without_marks(broadcast.get('title') or broadcast.get('label') or ''),
                      'start': int(start), 'end': int(end), 'thumbnail': broadcast.get('thumbnail') or '',
                      'plot': broadcast.get('plot') or ''})
    return guide


def player_seconds(value):
    """Kodi's {'hours', 'minutes', 'seconds', 'milliseconds'} as seconds."""
    value = value or {}
    return (value.get('hours') or 0) * 3600 + (value.get('minutes') or 0) * 60 + (value.get('seconds') or 0)


class Tracker(object):
    """The service's: what plays, every SAMPLE seconds, and which place
    shows, every second (tick). A play counts once a sitting has played it
    MIN_WATCH; its place is saved as it moves on (SAVE_STEP) and as
    playback stops. changed: something new since the page last showed it."""

    def __init__(self, where=None, clock=time.time):
        self.where, self.clock = where, clock
        self.sitting = {}  # key: when this sitting first saw it play
        self.saved = {}  # key: the position last saved
        self.last = None  # the last sample's play
        self.guides = {}  # channel id: (read at, keeps catch-up, guide)
        self.kept = {}  # highlights id: the playlist server's details
        self.place = None  # [name, showing since, noted]
        self.changed = False

    def tick(self, ticks):
        self.tick_places()
        if ticks % SAMPLE == 0:
            self.sample()

    # plays

    def sample(self):
        now = self.clock()
        entry = self.playing(now)
        if entry is None:
            return
        key = play_key(entry)
        first = self.sitting.setdefault(key, now)
        self.last = entry
        if now - first >= MIN_WATCH:
            self.note(entry, now)

    def playing(self, now):
        for player in kodi.jsonrpc('Player.GetActivePlayers') or []:
            if player.get('type') != 'video':
                continue
            item = (kodi.jsonrpc('Player.GetItem', playerid=player['playerid'], properties=['file', 'title'])
                    or {}).get('item') or {}
            if item.get('type') == 'channel':
                return self.catchup_playing(item, now)
            return self.highlights_playing(item, player['playerid'])
        return None

    def guide(self, channel_id, now):
        """(whether the channel keeps catch-up, its guide), read again each GUIDE_KEEP."""
        read_at, archive, guide = self.guides.get(channel_id, (0, False, None))
        if guide is None or now - read_at >= GUIDE_KEEP:
            details = (kodi.jsonrpc('PVR.GetChannelDetails', channelid=int(channel_id), properties=['hasarchive'])
                       or {}).get('channeldetails') or {}
            archive = bool(details.get('hasarchive'))
            guide = channel_guide(channel_id) if archive else []
            self.guides = {channel_id: (now, archive, guide)}  # only the channel playing's
        return archive, guide

    def catchup_playing(self, item, now):
        """A channel playing behind live (its catch-up, or seeked back): the
        programme its picture shows and how far into it."""
        import xbmc
        from .moments import clock_seconds
        from .tvrows import channel_logo, without_marks
        seconds = clock_seconds(xbmc.getInfoLabel('PVR.TimeShiftCur'))
        if seconds is None or item.get('id') is None:
            return None
        archive, guide = self.guide(item['id'], now)
        if not archive:  # Resume plays its catch-up: none, no card
            return None
        found = programme_at(guide, seconds, without_marks(xbmc.getInfoLabel('VideoPlayer.Title')), now)
        if not found or now - found[1] < LIVE_SLACK:
            return None
        programme, at = found
        name = xbmc.getInfoLabel('VideoPlayer.ChannelName') or item.get('label') or ''
        return {'kind': 'catchup', 'channel_id': int(item['id']), 'channel': name,
                'logo': channel_logo(name, now) if name else '', 'title': programme['title'],
                'start': programme['start'], 'end': programme['end'], 'position': at - programme['start'],
                'total': programme['end'] - programme['start'], 'art': programme['thumbnail'],
                'plot': programme['plot']}

    def highlights_playing(self, item, player_id):
        """The playlist server's kept highlights (not Goals in a row's clips)."""
        found = HIGHLIGHT_FILE.search(item.get('file') or '')
        if not found or '-goal-' in found.group(1):
            return None
        item_id = found.group(1)
        times = kodi.jsonrpc('Player.GetProperties', playerid=player_id, properties=['time', 'totaltime']) or {}
        total = player_seconds(times.get('totaltime'))
        if not total:
            return None
        if item_id not in self.kept:
            from . import highlights
            self.kept[item_id] = next((k for k in highlights.listing() if k.get('id') == item_id), {})
        kept = self.kept[item_id]
        from .tvrows import channel_logo
        channel = kept.get('channel') or ''
        return {'kind': 'highlights', 'id': item_id, 'title': kept.get('title') or item.get('title') or '',
                'channel': channel, 'logo': channel_logo(channel) if channel else '',
                'aired': kept.get('start') or 0, 'replay': kept.get('kind') == 'replay',
                'position': player_seconds(times.get('time')), 'total': total}

    def note(self, entry, now):
        """Keep a play's place (saved as it moves on SAVE_STEP); a play
        watched to its end leaves the row."""
        key = play_key(entry)
        done = finished(entry)
        last = self.saved.get(key)
        if not done and last is not None and abs(entry['position'] - last) < SAVE_STEP:
            return
        self.saved[key] = entry['position']
        with LOCK:
            data = load(self.where)
            if done:
                if data['plays'].pop(key, None) is None:
                    return
            else:
                data['plays'][key] = dict(entry, when=int(now))
                trim(data)
            save(data, self.where)
        self.changed = True

    def stopped(self, ended=False):
        """Playback stopped (or ended: a kept highlights' file played out):
        the last sample's place, then a new sitting."""
        entry, self.last = self.last, None
        sitting, self.sitting, self.saved = self.sitting, {}, {}
        if entry is None:
            return
        now = self.clock()
        if now - sitting.get(play_key(entry), now) < MIN_WATCH:
            return
        if ended and entry['kind'] == 'highlights':
            entry = dict(entry, position=entry['total'])
        self.note(entry, now)

    # places

    def tick_places(self):
        import xbmc
        if not xbmc.getCondVisibility(ANY_PLACE):
            self.place = None
            return
        name = next((place[0] for place in PLACES if xbmc.getCondVisibility(place[1])), None)
        now = self.clock()
        if not self.place or self.place[0] != name:
            self.place = [name, now, False]
        elif not self.place[2] and now - self.place[1] >= PLACE_AFTER:
            self.place[2] = True
            self.note_place(name, place_details(name), now)

    def note_place(self, name, details, now):
        with LOCK:
            data = load(self.where)
            # YouTube's video (refresh_youtube) stays: opening the place again doesn't change it.
            kept = {key: value for key, value in (data['places'].get(name) or {}).items() if key == 'recommended'}
            data['places'][name] = dict(kept, **details, when=int(now))
            save(data, self.where)
        self.changed = True


def place_details(name):
    """What a place showed as it was opened: Multiview's channels, the match."""
    if name == 'multiview':
        names = [n for n in (kodi.get_property('mv.%d.name' % n) for n in range(1, 5)) if n]
        return {'detail': names[0] + (' + %d' % (len(names) - 1) if len(names) > 1 else '') if names else '',
                'channels': names}
    if name == 'match_centre':
        home, away = kodi.get_property('mc.home'), kodi.get_property('mc.away')
        return {'detail': '%s v %s' % (home, away) if home and away else '', 'event': kodi.get_property('mc.event'),
                'logo': kodi.get_property('mc.home_badge'), 'away_logo': kodi.get_property('mc.away_badge'),
                'score': kodi.get_property('mc.score'), 'status': kodi.get_property('mc.status')}
    return {}


# ----- the rows -----

def ago(when, now):
    """'just now', '25 min ago', 'this morning', 'yesterday', 'Monday', '12 Dec'."""
    if not when:
        return ''
    if now - when < 120:
        return 'just now'
    if now - when < 3600:
        return '%d min ago' % ((now - when) // 60)
    days = int(round((local_midnight(now) - local_midnight(when)) / 86400.0))
    if days <= 0:
        hour = time.localtime(when).tm_hour
        return 'this morning' if hour < 12 else 'this afternoon' if hour < 18 else 'this evening'
    if days == 1:
        return 'yesterday'
    return time.strftime('%A' if days < 7 else '%d %b', time.localtime(when)).lstrip('0')


def day_name(moment, now):
    days = int(round((local_midnight(now) - local_midnight(moment)) / 86400.0))
    return 'Today' if days == 0 else 'Yesterday' if days == 1 else time.strftime('%a', time.localtime(moment))


def plugin_url(mode, **query):
    return '%s?mode=%s%s' % (PLUGIN, mode, ''.join('&%s=%s' % (k, quote(str(v), safe=':')) for k, v in
                                                     sorted(query.items())))


def progress(position, total):
    from .mapping import seconds_left
    return (str(int(100 * position / total)) if total else ''), seconds_left(total - position)


def play_card(key, entry, now):
    """A catch-up programme's or kept highlights' card."""
    percent, left = progress(entry.get('position') or 0, entry.get('total') or 0)
    title, channel = entry.get('title') or '', entry.get('channel') or ''
    if entry.get('kind') == 'catchup':
        when = '%s %s – %s' % (day_name(entry['start'], now), kodi.clock(entry['start']), kodi.clock(entry['end']))
        tag = CATCH_UP_TAG
    else:
        aired = entry.get('aired') or 0
        when = '%s %s' % (day_name(aired, now), kodi.clock(aired)) if aired else ''
        tag = HIGHLIGHTS_TAG
        if entry.get('replay'):
            title = '%s (replay)' % title
    sub = channel  # the time left is the caption's last line
    play = plugin_url('recents_play', key=key)
    return {'type': 'tv', 'label': title, 'card.title': title, 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': title, 'hero.meta': channel,
            'hero.facts': '  ·  '.join(part for part in (channel, when, left) if part),
            'hero.detail': 'Last watched %s' % ago(entry.get('when'), now) if entry.get('when') else '',
            'plot': entry.get('plot') or '', 'percent': percent, 'left': left,
            'art.landscape': entry.get('art') or '', 'art.fanart': entry.get('art') or '',
            'tv.logo': entry.get('logo') or '', 'tv.tag': tag, 'tv.play': play,
            'recents.verb': 'Resume', 'recents.start': play + '&from=start',
            'recents.remove': plugin_url('recents_remove', key=key)}


def silo_card(card, kind, dbid, when, now):
    """A Silo title's Home card (rows.card) as a Recents card: a film's or
    a show's picture, what it is and its time left, and Home's hero: the
    logo standing in for the title, the age rating, Home's detail line (when
    it aired, who's in it), the quality badges and the ratings."""
    left = card.get('left') or ''
    # As Home's Continue Watching card: the episode (a film's year), the time left under it.
    sub = card.get('card.wide_sub') or card.get('card.sub') or ''
    art = card.get('art.fanart') or card.get('art.landscape') or ''
    key = '%s:%s' % (kind, dbid)
    play = plugin_url('recents_play', key=key)
    out = {'type': kind, 'dbid': str(dbid), 'dismiss': '1', 'label': card.get('label') or '',
           'card.title': card.get('card.title') or '', 'card.sub': sub, 'card.wide_sub': sub,
           # Home's: empty when the logo stands in for it.
           'hero.title': card['hero.title'] if 'hero.title' in card else card.get('card.title') or '',
           'hero.meta': '',
           'hero.facts': '  ·  '.join(part for part in (card.get('hero.facts') or '', left) if part),
           'hero.detail': card.get('hero.detail') or ('Last watched %s' % ago(when, now) if when else ''),
           'plot': card.get('plot') or '', 'tint': card.get('tint') or '', 'percent': card.get('percent') or '',
           'left': left, 'art.landscape': art, 'art.fanart': art, 'tv.play': play,
           'recents.verb': 'Resume', 'recents.start': play + '&from=start',
           'recents.remove': plugin_url('recents_remove', key=key)}
    out.update((field, card.get(field) or '') for field in HOME_HERO)
    return out


def home_tints(values):
    """{(kind, dbid): tint} from the cards the service published for Silo's
    pages (values: silo.<page>.<row>.<n>.<field>): the colour Silo gives the
    title's picture there (Home's Continue Watching card's, say), which the
    library's own (the show's poster's) often isn't. Home's rows first, a
    page's rows and cards in order."""
    cards = []
    for key, dbid in values.items():
        parts = key.split('.')
        if (len(parts) == 5 and parts[0] == 'silo' and parts[1] in TINT_PAGES and parts[4] == 'dbid' and dbid
                and parts[2].isdigit() and parts[3].isdigit()):
            cards.append((TINT_PAGES.index(parts[1]), int(parts[2]), int(parts[3]), key[:-len('dbid')], str(dbid)))
    found = {}
    for _, _, _, card, dbid in sorted(cards):
        kind, tint = values.get(card + 'type'), values.get(card + 'tint')
        if kind and tint:
            found.setdefault((kind, dbid), tint)
    return found


def live_values():
    """{key: value} of LIVE_KEYS, as the add-on last published them."""
    return {key: kodi.get_property(key) for key in LIVE_KEYS}


def channel_picture(name):
    """What a channel shows now (the guide's picture), else its logo."""
    from .tvrows import channel_logo, channel_now
    return channel_now(name)[0] or channel_logo(name)


def next_line(heading, title):
    """The Sports page's next match as a line: 'Next: A v B', 'Live: A 1 – 0 B', 'Full time: ...'."""
    if not title:
        return ''
    return '%s: %s' % ({'Next match': 'Next', 'Live now': 'Live'}.get(heading, heading or 'Next'), title)


def place_preview(name, place, live, exists=os.path.exists):
    """A place card's own look and live line, over its plain one
    (place_card): what Skyline draws (PLACE_FIELDS, art.landscape, the
    hero's art.fanart, tv.logo) and 'line', the card's line under its title.
    {} when there's nothing to show (the place keeps its icon on its colour)."""
    if name == 'youtube':
        video = place.get('recommended') or {}
        if not video.get('thumb'):
            return {}
        return {'art.landscape': video['thumb'], 'art.fanart': video['thumb'], 'tv.icon': '',
                'tv.logo': 'silo/youtube_mark.png', 'line': video.get('title') or ''}
    if name == 'house':
        # The grid's line only while power flows ('Importing at 6.6p'): idle, it's both rates, too long here.
        grid = live.get('house.grid.sub') or ''
        line = ' · '.join(p for p in ('Battery %s' % live['house.battery'] if live.get('house.battery') else '',
                                      grid if grid.startswith(('Importing', 'Exporting')) else '') if p)
        return {'place.kind': 'house', 'tv.icon': '', 'tv.logo': '', 'line': line}
    if name == 'cameras':
        try:
            count = int(live.get('cam.count') or 0)
        except ValueError:
            count = 0
        stills = [s for s in (live.get('cam.%d.image' % n) for n in range(1, min(count, 4) + 1)) if s and exists(s)]
        door = (live.get('house.door') or '').replace('Front door ', 'Door ')
        ring = (live.get('cam.recent.ring') or '').replace('Doorbell rang ', 'Rang ')
        line = ' · '.join(p for p in (door, ring) if p)
        if not stills:
            return {'line': line} if line else {}
        out = {'place.kind': 'grid', 'art.landscape': '', 'art.fanart': stills[0], 'tv.icon': '', 'tv.logo': '',
               'line': line}
        out.update(('place.grid%d' % n, still) for n, still in enumerate(stills, 1))
        return out
    if name == 'multiview':
        # The server's channels (kept there, so the card has them without the page opening), else as opened.
        names = [n for n in (live.get('mv.last') or '').split('|') if n] or place.get('channels') or []
        pictures = [p for p in (channel_picture(n) for n in names[:4]) if p]
        if not pictures:
            return {}
        out = {'place.kind': 'grid', 'art.landscape': '', 'art.fanart': pictures[0], 'tv.icon': '', 'tv.logo': ''}
        out.update(('place.grid%d' % n, picture) for n, picture in enumerate(pictures, 1))
        return out
    if name == 'match_centre':
        if not (place.get('logo') and place.get('away_logo')):
            return {}
        # The hero's picture: the Sports page's backdrop, as the match centre's own page.
        return {'place.kind': 'match', 'place.badge1': place['logo'], 'place.badge2': place['away_logo'],
                'place.score': place.get('score') or 'v', 'art.landscape': '',
                'art.fanart': live.get('hub.backdrop') or '', 'tv.icon': '', 'tv.logo': '',
                'line': place.get('status') or ''}
    if name == 'sports':
        line = next_line(live.get('hub.next.heading'), live.get('hub.next.title'))
        if not live.get('hub.backdrop'):
            return {'line': line} if line else {}
        return {'art.landscape': live['hub.backdrop'], 'art.fanart': live['hub.backdrop'], 'tv.icon': '',
                'tv.logo': live.get('hub.team.badge') or 'silo/sports_hub.png', 'line': line}
    return {}


def place_card(name, place, now, live=None):
    """A place's card: its icon (tv.icon) on a tile of its colour (tint,
    PLACE_TINTS), then its preview and live line where it has them
    (place_preview; live: live_values())."""
    _, _, title, icon, about = PLACE[name]
    when, detail = ago(place.get('when'), now), place.get('detail') or ''
    sub = ' · '.join(part for part in (detail, when) if part)
    if name == 'match_centre' and place.get('event'):
        action = plugin_url('match_centre', event=place['event'])
    elif name == 'sports':
        action = PLUGIN + '?mode=sports_hub&full=1'
    else:
        action = plugin_url('recents_open', place=name)
    card = {'type': 'tv', 'label': title, 'card.title': title, 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': detail or title, 'hero.meta': '', 'hero.facts': title if detail else '',
            'hero.detail': 'Opened %s' % when if when else '', 'plot': about,
            'tv.logo': place.get('logo') or icon, 'tv.play': action, 'recents.verb': 'Open',
            'art.landscape': '', 'tv.icon': place.get('logo') or icon, 'tint': PLACE_TINTS[name],
            'recents.remove': plugin_url('recents_remove', key='place:' + name)}
    preview = place_preview(name, place, live or {})
    line = preview.pop('line', '')
    card.update(preview)
    if line:
        card['card.sub'] = card['card.wide_sub'] = line
    return card


def youtube_recommended():
    """YouTube's first recommended video, as its TV screen's first row
    (the YouTube add-on's Recommended shelf): {'title', 'thumb'}, or None.
    Runs the add-on (about 4 s): from a background thread only."""
    shelves = (kodi.jsonrpc('Files.GetDirectory', directory=RECOMMENDED, media='video',
                            properties=['title', 'art'], limits={'start': 0, 'end': 2}) or {}).get('files') or []
    for shelf in shelves:
        videos = [shelf] if shelf.get('filetype') == 'file' else (
            kodi.jsonrpc('Files.GetDirectory', directory=shelf.get('file') or '', media='video',
                         properties=['title', 'art'], limits={'start': 0, 'end': 5}) or {}).get('files') or []
        for video in videos:
            art = video.get('art') or {}
            thumb = art.get('landscape') or art.get('thumb')
            if video.get('filetype') == 'file' and thumb:
                return {'title': video.get('title') or video.get('label') or '', 'thumb': thumb}
    return None


def refresh_youtube(now=None, where=None, ask=youtube_recommended):
    """YouTube's place's video (youtube_recommended), kept in its place and
    asked for again once YOUTUBE_FRESH old (or tried that long ago): True
    when its card changed. Nothing while YouTube has no place yet."""
    now = time.time() if now is None else now
    place = load(where)['places'].get('youtube')
    if not place or now - (place.get('recommended') or {}).get('at', 0) < YOUTUBE_FRESH:
        return False
    video = ask()
    with LOCK:
        data = load(where)
        place = data['places'].get('youtube')
        if not place:
            return False
        before = place.get('recommended') or {}
        place['recommended'] = dict(video or before, at=int(now))  # none came: the last kept, tried again later
        save(data, where)
    return bool(video) and (video['title'], video['thumb']) != (before.get('title'), before.get('thumb'))


def channel_cards(values, row=1, count=CARDS):
    """The TV page's Recent Channels cards from the values the service
    published for it (silo.tv.<row>.N.*), each with Watch and Remove."""
    from .tvrows import CARD_FIELDS as TV_FIELDS
    cards = []
    for n in range(1, count + 1):
        card = {field: values.get('silo.tv.%d.%d.%s' % (row, n, field), '') for field in TV_FIELDS}
        if not card['tv.play']:
            break
        recent = card.get('tv.recent') or ''
        card.update({'recents.verb': 'Watch',
                     'recents.remove': plugin_url('recents_remove', key='channel:' + recent) if recent else ''})
        cards.append(card)
    return cards


def iplayer_episode(play):
    """The iPlayer episode a card plays (this add-on's mode=iplayer, an
    iPlayer WWW address inside), else ''."""
    from urllib.parse import parse_qs, urlsplit
    path = ''.join(parse_qs(urlsplit(play or '').query).get('path') or [])
    found = IPLAYER_EPISODE.search(''.join(parse_qs(urlsplit(path).query).get('url') or []))
    return found.group(1) if found else ''


def iplayer_cards(values, data, played, row, now, count=CARDS):
    """The TV page's Continue Watching on iPlayer cards as last published
    (silo.tv.<row>.N.*), each with Resume and Remove: [(when, card)]. when:
    Kodi's last play of its episode here (played: {episode: Kodi's time}),
    else 0 (watched elsewhere: after the rest)."""
    from .tvrows import CARD_FIELDS as TV_FIELDS
    cards = []
    for n in range(1, count + 1):
        card = {field: values.get('silo.tv.%d.%d.%s' % (row, n, field), '') for field in TV_FIELDS}
        if not card['tv.play']:
            break
        episode = iplayer_episode(card['tv.play'])
        when = kodi_time(played.get(episode)) if episode else 0
        if episode and hidden(data, 'iplayer', episode, when):
            continue
        # Resume one part-watched; iPlayer's next episode of a series (no progress) starts.
        started = card.get('percent') not in ('', '0', None)
        card.update({'tv.tag': IPLAYER_TAG, 'recents.verb': 'Resume' if started else 'Watch',
                     'hero.detail': 'Last watched %s' % ago(when, now) if when else '',
                     'recents.remove': plugin_url('recents_remove', key='iplayer:' + episode,
                                                  programme=card.get('tv.iplayer') or '') if episode else ''})
        cards.append((when, card))
    return cards


def plain_tints(cards):
    """Each card with no colour of its own takes PLAIN_TINT."""
    for row in cards.values():
        for card in row or []:
            if not card.get('tint'):
                card['tint'] = PLAIN_TINT


def rows(data, silo, channels, now, iplayer=(), live=None):
    """{row: [card]}: silo, [(when, card)] of Silo's part-watched titles
    (silo_card); channels, the Channels row's cards (channel_cards);
    iplayer, [(when, card)] (iplayer_cards); live, the places' live values
    (live_values)."""
    plays = [(entry.get('when') or 0, play_card(key, entry, now)) for key, entry in data['plays'].items()
             if not finished(entry)]
    plays += list(silo) + list(iplayer)
    places = sorted(((place.get('when') or 0, name) for name, place in data['places'].items() if name in PLACE),
                    reverse=True)
    return {CONTINUE_ROW: [card for _, card in sorted(plays, key=lambda p: p[0], reverse=True)][:CARDS],
            CHANNELS_ROW: list(channels)[:CARDS],
            PLACES_ROW: [place_card(name, data['places'][name], now, live) for _, name in places][:CARDS]}


def kodi_time(value):
    """Kodi's local 'YYYY-MM-DD HH:MM:SS' as epoch seconds, or 0. Not
    time.strptime (channels.utc_seconds says why)."""
    day, _, clock = (value or '').partition(' ')
    try:
        parts = [int(part) for part in day.split('-') + (clock or '0:0:0').split(':')]
        return int(time.mktime(tuple(parts[:6]) + (0, 0, -1))) if len(parts) == 6 else 0
    except (ValueError, OverflowError):
        return 0


def silo_plays(count=CARDS):
    """Kodi's part-watched films and episodes, newest first: [(kind, dbid, when)].
    A show's newest part-watched episode only, and none once a later episode
    is watched: the show has moved on (here, or in another of Silo's apps,
    as Silo's watch history marks them)."""
    films = kodi.jsonrpc('VideoLibrary.GetMovies', properties=['lastplayed'], filter=IN_PROGRESS, sort=NEWEST,
                         limits={'start': 0, 'end': count}) or {}
    found = [('movie', item['movieid'], kodi_time(item.get('lastplayed')))
             for item in films.get('movies') or [] if item.get('movieid')]
    episodes = kodi.jsonrpc('VideoLibrary.GetEpisodes', properties=['lastplayed', 'tvshowid', 'season', 'episode'],
                            filter=IN_PROGRESS, sort=NEWEST, limits={'start': 0, 'end': count * 3}) or {}
    shows, furthest, kept = set(), {}, 0
    for item in episodes.get('episodes') or []:
        if kept >= count:
            break  # older ones can't make the row: no more of Kodi's asking
        show = item.get('tvshowid')
        if not item.get('episodeid') or show in shows:
            continue
        if isinstance(show, int) and show >= 0:
            if show not in furthest:
                furthest[show] = furthest_watched(show)
            if item.get('season') and (item['season'], item.get('episode') or 0) < furthest[show]:
                continue  # moved on (an older part-watched one of the show may still stand)
            shows.add(show)
        found.append(('episode', item['episodeid'], kodi_time(item.get('lastplayed'))))
        kept += 1
    return sorted(found, key=lambda f: f[2], reverse=True)[:count]


def furthest_watched(show):
    """(season, episode) of a show's furthest watched episode, specials
    aside; (0, 0) when none is."""
    answer = kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=show, properties=['season', 'episode'],
                          filter={'and': [{'field': 'playcount', 'operator': 'greaterthan', 'value': '0'},
                                          {'field': 'season', 'operator': 'greaterthan', 'value': '0'}]},
                          sort={'method': 'episode', 'order': 'descending'}, limits={'start': 0, 'end': 1}) or {}
    found = (answer.get('episodes') or [{}])[0]
    return (found.get('season') or 0, found.get('episode') or 0)


# ----- the plugin's -----

def play(key, from_start=False, where=None):
    """Resume (or, from_start, From the beginning) for a card; False when
    it isn't kept any more (playing it tells of its own failures)."""
    import xbmc
    kind, _, rest = key.partition(':')
    if kind in ('movie', 'episode'):
        if not rest.isdigit():
            return False
        xbmc.executebuiltin('Dialog.Close(all,true)')
        kodi.jsonrpc('Player.Open', item={'%sid' % kind: int(rest)}, options={'resume': not from_start})
        return True
    entry = load(where)['plays'].get(key)
    if not entry:
        return False
    position = 0 if from_start else max(0, (entry.get('position') or 0) - BACK)
    if entry.get('kind') == 'catchup':
        from . import moments
        at = (entry['start'] + position) // 60 * 60 if position else None
        moments.play(entry['channel_id'], entry['start'], at)
    else:
        from . import highlights
        highlights.play(entry.get('id'), start=position)
    return True


def remove(key, programme=''):
    """Remove (the hero's): the service keeps the file and the rows. An
    iPlayer programme leaves the BBC account's Continue watching too: the TV
    page's rows are asked again once iPlayer WWW has told the BBC."""
    from .serviceclient import ask_service
    answer = ask_service('command/recents_remove', key=key, programme=programme)
    if answer.get('error'):
        kodi.notify(answer['error'])
        return False
    if key.startswith('iplayer:') and programme:
        import xbmc
        xbmc.sleep(3000)
        kodi.set_property('tv.refresh', '1')
    return True


def open_place(name):
    """Open for Multiview, Cameras and the YouTube screen. The YouTube screen
    through Skyline's bar button, which readies its own bar first."""
    import xbmc
    if name in WINDOWS:
        xbmc.executebuiltin('ActivateWindow(%d)' % WINDOWS[name])
    elif name == 'youtube':
        if xbmc.getCondVisibility('Window.IsActive(home) + Control.IsVisible(%d)' % YOUTUBE_TAB):
            xbmc.executebuiltin('SetFocus(%d)' % YOUTUBE_TAB)
            xbmc.executebuiltin('Action(Select,10000)')
        else:
            xbmc.executebuiltin('RunPlugin(plugin://plugin.video.youtube/tv/)')
