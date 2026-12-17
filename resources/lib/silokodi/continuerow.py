# -*- coding: utf-8 -*-
"""Home's Continue Watching with what's part-watched on BBC iPlayer and
YouTube as well as Silo, so one row resumes anything.

- BBC iPlayer: the account's Continue watching, as the TV page's row has it
  (iplayer.continue_watching, through iPlayer WWW signed in).
- YouTube: the account's history, through the YouTube add-on, keeping the
  videos between STARTED and NEARLY_DONE through.

Neither says when something was watched, so the row goes by when Kodi last
played the address (its video database's last played), or when the service
noted one starting here (note_started: an iPlayer address changes with its
resume point, so Kodi's time for it is often missed). Silo's cards stay in
Silo's order, these fitted in by time; ones played elsewhere (a phone), with
no time here, go after Silo's (and past the row's 20 cards, are left out).

Read in the background at most every KEEP (the YouTube add-on takes about
3 s), never while something plays, and again shortly after one of them
stops; Home's publish uses what was read last."""
import json
import os
import re
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from . import kodi

PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
YOUTUBE = 'plugin.video.youtube'
HISTORY = 'plugin://plugin.video.youtube/browse/?id=FEhistory'
YOUTUBE_PLAY = re.compile(r'^plugin://plugin\.video\.youtube/play/?\?')
IPLAYER_PLAY = re.compile(r'^plugin://plugin\.video\.iplayerwww/?\?')
EPISODE_PID = re.compile(r'/iplayer/episode/([a-z0-9]+)')
YOUTUBE_LOGO = 'silo/youtube_logo.png'  # Skyline's
IPLAYER_LOGO = 'silo/iplayer_logo.png'  # Skyline's
PER_SOURCE = 5  # cards from each, so Silo's stay most of the row
STARTED, NEARLY_DONE = 0.02, 0.9
KEEP = 15 * 60
AFTER_STOP = 10  # seconds after a stop before asking again: YouTube and the BBC note the place
TIMES_FILE = 'continue_times.json'
FORGET = 90 * 86400  # play times older than this are dropped from the file
SETTINGS = {'iplayer': 'continue_iplayer', 'youtube': 'continue_youtube'}


# ----- which video a Kodi address is -----

def youtube_id(path):
    if not YOUTUBE_PLAY.match(path or ''):
        return ''
    query = parse_qs(urlsplit(path).query)
    found = (query.get('v') or query.get('video_id') or [''])[0]
    return found if re.match(r'^[A-Za-z0-9_-]{6,20}$', found) else ''


def iplayer_episode(path):
    if not IPLAYER_PLAY.match(path or ''):
        return ''
    found = EPISODE_PID.search(''.join(parse_qs(urlsplit(path).query).get('url') or []))
    return found.group(1) if found else ''


def source_key(path):
    """'youtube:<id>' or 'iplayer:<episode pid>' for an address one of them
    plays; '' for anything else."""
    video = youtube_id(path)
    if video:
        return 'youtube:' + video
    episode = iplayer_episode(path)
    return 'iplayer:' + episode if episode else ''


# ----- when each was last played here, and YouTube cards removed -----

def times_path(folder=None):
    return os.path.join(folder or kodi.profile_dir(), TIMES_FILE)


def load(folder=None):
    """{'played': {key: epoch}, 'hidden': [youtube ids]}."""
    try:
        with open(times_path(folder)) as handle:
            data = json.load(handle)
    except (IOError, OSError, ValueError):
        data = {}
    return {'played': dict(data.get('played') or {}), 'hidden': list(data.get('hidden') or [])}


def save(data, folder=None):
    path = times_path(folder)
    with open(path + '.new', 'w') as handle:
        json.dump(data, handle)
    os.replace(path + '.new', path)


def note_started(path, folder=None, now=None):
    """A video starting here: note when, by its source key. Whether it was one."""
    key = source_key(path)
    if not key:
        return False
    now = now or time.time()
    data = load(folder)
    data['played'] = {k: t for k, t in data['played'].items() if now - t < FORGET}
    data['played'][key] = now
    # Played again: back in the row if it was removed.
    if key.startswith('youtube:') and key[8:] in data['hidden']:
        data['hidden'].remove(key[8:])
    save(data, folder)
    return True


def hide_youtube(video, folder=None):
    """Take a YouTube video out of the row on this box (YouTube has no way to
    take one off the account's history here)."""
    data = load(folder)
    if video and video not in data['hidden']:
        data['hidden'] = (data['hidden'] + [video])[-200:]
        save(data, folder)


# ----- the cards -----

def youtube_items(listing, hidden=()):
    """The part-watched videos of the YouTube add-on's history listing
    (Files.GetDirectory's answer), newest first: [{'id', 'title', 'channel',
    'position', 'total', 'picture', 'plot'}]."""
    items = []
    for entry in listing.get('files') or []:
        video = youtube_id(entry.get('file') or '')
        resume = entry.get('resume') or {}
        position, total = resume.get('position') or 0, resume.get('total') or 0
        if not video or video in hidden or not total or not STARTED <= position / float(total) < NEARLY_DONE:
            continue
        art = entry.get('art') or {}
        studio = entry.get('studio') or []
        items.append({'id': video, 'title': entry.get('title') or entry.get('label') or '',
                      'channel': (studio[0] if isinstance(studio, list) and studio else studio or ''),
                      'position': position, 'total': total, 'plot': entry.get('plot') or '',
                      # The video's own picture (the add-on's widescreen thumbnail); its
                      # fanart is the channel's banner.
                      'picture': art.get('landscape') or art.get('thumb') or art.get('fanart') or ''})
    return items


def youtube_card(item):
    from .mapping import seconds_left
    left = seconds_left(item['total'] - item['position'])
    sub = item['channel'] or 'YouTube'
    return {'type': 'tv', 'label': item['title'], 'card.title': item['title'], 'card.sub': sub,
            'card.wide_sub': sub, 'hero.title': item['title'], 'hero.meta': 'YouTube',
            'hero.facts': ' · '.join(p for p in (item['channel'], left) if p), 'plot': item['plot'], 'left': left,
            'percent': str(max(1, int(item['position'] * 100 / item['total']))),
            'art.landscape': item['picture'], 'art.fanart': item['picture'], 'tv.logo': YOUTUBE_LOGO,
            # Where it was left: opened by address, the YouTube add-on starts at the beginning.
            'tv.play': '%s?%s' % (PLUGIN, urlencode({'mode': 'youtube', 'id': item['id'], 'at': int(item['position'])})),
            'key': 'youtube:' + item['id']}


def iplayer_card(item):
    """An iPlayer Continue watching item's card (iplayer.continue_card), with
    the source's logo and its programme in the play address, for Remove."""
    from . import iplayer
    card = iplayer.continue_card(item)
    play = '%s?%s' % (PLUGIN, urlencode({'mode': 'iplayer', 'path': item['path'],
                                          'programme': item.get('programme') or ''}))
    card.update({'tv.logo': IPLAYER_LOGO, 'tv.play': play, 'key': 'iplayer:' + iplayer_episode(item['path']),
                 'path': item['path']})
    return card


def last_played(path):
    """When Kodi last played an address (its video database, local time), as
    epoch seconds, or None."""
    try:
        found = (kodi.jsonrpc('Files.GetFileDetails', file=path, media='video', properties=['lastplayed'])
                 or {}).get('filedetails') or {}
        return time.mktime(time.strptime(found.get('lastplayed') or '', '%Y-%m-%d %H:%M:%S'))
    except Exception:  # never played here, or an older Kodi's answer
        return None


def with_times(cards):
    """Each card's 'played': Kodi's last played time for what it plays."""
    for card in cards:
        video = card['key'][len('youtube:'):] if card['key'].startswith('youtube:') else ''
        path = 'plugin://plugin.video.youtube/play/?v=%s' % video if video else card.get('path') or ''
        card['played'] = last_played(path) if path else None
    return cards


def gather(folder=None, sources=('iplayer', 'youtube')):
    """{'iplayer': [card], 'youtube': [card]}: each source's cards, at most
    PER_SOURCE; a source that fails, isn't installed or is off has none."""
    found = {}
    hidden = set(load(folder)['hidden'])
    if 'iplayer' in sources:
        from . import iplayer
        try:
            found['iplayer'] = with_times([iplayer_card(i) for i in iplayer.continue_watching()
                                           if i.get('position') and i.get('total')][:PER_SOURCE]) \
                if iplayer.installed() else []
        except Exception as error:  # the row goes on without it
            kodi.log_warning('Continue Watching: iPlayer: %s' % error)
    if 'youtube' in sources:
        try:
            listing = kodi.jsonrpc('Files.GetDirectory', directory=HISTORY, media='video',
                                   properties=['resume', 'title', 'art', 'studio', 'plot'],
                                   limits={'start': 0, 'end': 30}) or {}
            found['youtube'] = with_times([youtube_card(i) for i in youtube_items(listing, hidden)][:PER_SOURCE])
        except Exception as error:
            kodi.log_warning('Continue Watching: YouTube: %s' % error)
    return found


def merge(silo, extras, played, limit):
    """The row: silo, [(card, epoch or None)] in Silo's order (an unstarted
    next episode has no time: it takes the one before it's); extras, the
    other sources' cards (each with 'key'), fitted in by played[key] (noted
    here) or their own 'played' (Kodi's), the later; those with no time here
    go after Silo's, in their sources' order."""
    known, unknown = [], []
    for card in extras:
        when = max(played.get(card.get('key')) or 0, card.get('played') or 0)
        (known if when else unknown).append((when, card))
    known.sort(key=lambda pair: -pair[0])
    row, last = [], float('inf')
    for card, when in silo:
        if when is not None:
            last = min(last, when)
        while known and known[0][0] > last:
            row.append(known.pop(0)[1])
        row.append(card)
    row += [card for _, card in known] + [card for _, card in unknown]
    return row[:limit]


def epoch(stamp):
    """Silo's progress_updated_at ("2026-12-13T09:06:55.000Z") as epoch seconds, or None."""
    import calendar
    try:
        return calendar.timegm(time.strptime((stamp or '')[:19], '%Y-%m-%dT%H:%M:%S'))
    except ValueError:
        return None


class Extras(object):
    """The other sources' cards as last read, read again in the background
    when older than KEEP (or soon after one of them stopped playing)."""

    def __init__(self, on_change, playing):
        self.on_change = on_change  # called once new cards are read (Home's publish)
        self.playing = playing
        self.cards = {}
        self.read_at = 0
        self.reading = False
        self.lock = threading.Lock()

    def sources(self):
        return tuple(name for name, key in SETTINGS.items() if kodi.setting_bool(key))

    def current(self):
        """The cards to show now, as last read; starts a read when due."""
        wanted = self.sources()
        if wanted and time.time() - self.read_at >= KEEP:
            self.read_soon()
        return [card for name in ('iplayer', 'youtube') if name in wanted for card in self.cards.get(name) or []]

    def read_soon(self):
        with self.lock:
            if self.reading or self.playing():
                return
            self.reading = True
        kodi.background('continue-row', self.read)

    def read(self):
        try:
            started = time.time()
            cards = gather(sources=self.sources())
            self.read_at = time.time()
            changed = cards != self.cards
            self.cards = cards
            kodi.log('Continue Watching: %s in %.1f s' % (
                ', '.join('%s %d' % (name, len(found)) for name, found in sorted(cards.items())) or 'none',
                time.time() - started))
            if changed:
                self.on_change()
        except Exception as error:  # never let it stop the service
            kodi.log_warning('Continue Watching: %s' % error)
        finally:
            self.reading = False

    def stopped(self):
        """One of them stopped playing: read again (now due)."""
        self.read_at = 0
