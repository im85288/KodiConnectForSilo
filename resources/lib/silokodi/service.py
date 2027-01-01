# -*- coding: utf-8 -*-
"""The background service: owns the Silo session, keeps the library synced,
listens for Silo's realtime events and reports playback."""
import datetime
import functools
import gc
import hashlib
import itertools
import json
import os
import queue
import sqlite3
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

import requests
import xbmc
import xbmcgui

from . import catchup, fileio, jump, kodi, kodidb, mapping, migrate, tracks, upnext, keymap
from . import aftercredits, bigart, cameras, castmates, catchmeup, channels, commands, customrows, house, display, errors, finder, highlights, iplayer, liveprompts, menu, multiview, music, musicrows, notices, onshow, pageanswers, pictures, playeraudio, playersubs, preload, recents, seekpreviews, skinoptions, subtitlebrightness, theme, tvrows, youtubeahead
from .theme import ThemePlayer
from .watchmarks import Marks
from . import api
from .api import ApiError, SignedOut, SiloClient
from .events import Debouncer, EventListener
from .playback import NO_FILE_PATH, PlaybackError, PlaybackManager
# described(error): a network error by its kind alone (its text holds the address
# asked for: an avatar's signed link, an IPTV login), as the relay logs them.
from .relay import DEFAULT_PORT, Relay, described
from .store import Store
from . import rows as home_cards
from .library import DetailsCache
from .personal import PersonalLists
from .sync import LIBRARY_PAGES, LIBRARY_ROWS, MAX_ROWS, NEXT_EPISODE_SECTIONS, TASTE, Stopped, Syncer, also_in_cards, collection_cards, home_row_items, page_of, page_sections, skin_layout, taste_counts, taste_items, without_continue_watching
from .syncdb import SyncDB

UNPAUSE_MIN = 5  # seconds paused before unpausing rewinds (unpause_back): a quick pause doesn't
BIG_ART_DELAY = 20  # seconds after start: the 4K picture sizes question waits for Home
PROGRESS_POLL = 300          # seconds between resume-point checks while the socket is up
PROGRESS_POLL_OFFLINE = 120  # ... and while it is down
ART_RETRY = 3600             # don't ask Silo for the same missing artwork more often
ECHO_WINDOW = 90             # Kodi's own post-playback playcount update is not a user action
LIBRARY_QUIET = 120          # sync a library once Silo has sent no change for it this long...
LIBRARY_LIMIT = 900          # ...or this long after the first, during a long scan
LAYOUT_RETRY = 60            # ask Silo again this soon for the layout of a Home with no rows yet
# The pages whose rows are the add-on's own, not Silo's.
OWN_PAGES = ('silo.tv.', 'silo.recents.', 'silo.music.')
ITEM_QUIET = 10
ITEM_LIMIT = 60
DICEBEAR = 'https://api.dicebear.com/'
COLLECTION_LIMIT = 500      # titles listed from one collection
TRAILER_COVER_MAX = 10      # seconds the skin's trailer cover can wait for its page
TRAILER_START_MAX = 12      # ...or for a trailer to start (none found: back to the page)
WORKER_STOP_WAIT = 2        # seconds to let a running task end when Kodi stops the service (it kills at 5)
DISPLAY_ASK_AFTER = 20      # seconds after start before asking what the TV shows (display.py), once Home is up
TRAILER_QUIET = 0.75        # seconds after Kodi's busy spinner with no video: it failed
PERSONAL_QUIET = 30          # fetch the profile's lists again once its watch state settles...
PERSONAL_WAIT = 300          # ...or this long after the first change
# The profile's own lists, as Silo's avatar menu offers them: section -> (path, title string).
# Coming Soon's window: today and the next 13 days of Silo's calendar.
COMING_DAYS = 14



# Tasks the worker takes before the others queued (see Service.tasks).
URGENT_TASKS = ('homecards',)
# Tasks that read Silo's watch states: it's told the marks it missed first (watchmarks.py).
READS_STATES = ('sync', 'fullsync', 'library', 'item', 'state', 'progress', 'reset')
# Silo's routes for a playback session's media, which the relay's /media
# passes on with this device's sign-in: the session's id is the whole path
# segment after one of them (media_allowed).
MEDIA_ROUTES = ('/api/v2/stream/', '/api/v2/playback/transcode/')


def kind_of(task):
    return task[0] if isinstance(task, tuple) else task


def when_said(at, now=None):
    """A time as a note says it: '14:05', 'Mon 14:05' for another day's, or
    'Kodi started' for one before this run (0)."""
    if not at:
        return 'Kodi started'
    then, today = time.localtime(at), time.localtime(now)
    clock = time.strftime(kodi.time_format(), then).lstrip('0') if '%p' in kodi.time_format() \
        else time.strftime(kodi.time_format(), then)
    return clock if then[:3] == today[:3] else '%s %s' % (time.strftime('%a', then), clock)


def release_memory():
    """Hand memory a sync freed back to Android. Python frees the objects,
    but Android's allocator keeps the space unless asked; on a 2 GB SHIELD
    the add-on otherwise left Kodi about 70 MB bigger after a sync."""
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL(None).mallopt(-101, 0)  # M_PURGE, bionic (Android 10+)
    except Exception:
        pass  # not Android, or an older one


# After Kodi starts, how long the sync and the check of the saved details
# wait, so Home's rows load first on a small device.
# Pages whose rows are published as cards, with how many cards a row has
# (the skin's slots: every slot costs it load time).
PUBLISHED_PAGES = {'home': 20, 'movies': 20, 'series': 20, 'requests': 12}
# Rows published per page: all a skin has slots for (Skyline's PAGE_ROWS), so
# none loads through a plugin run. Home's past the fourth did, one at a time:
# 8 s on a TV box after Kodi started and after every library change.
PUBLISHED_ROWS = {'home': MAX_ROWS, 'movies': LIBRARY_ROWS, 'series': LIBRARY_ROWS, 'requests': 12}
# Rows published as Home window properties, which a skin writes into its
# rows (Skyline's PUBLISHED_ROWS): the rest are playlist files (rows.FILE_CARDS).
INLINE_ROWS = {'home': 4, 'movies': 4, 'series': 4, 'requests': 12}
# Rows fetched from Silo at once for a publish (up to 46, most 0.1-0.5 s each).
CARD_WORKERS = 8
# A Requests row of Silo's Discover (trending, studios...) is kept this long
# before it's asked for again: Home's rows publish after every library
# change, and Discover's dozen rows were most of each publish's time.
# Yours rows, searches and More Like This are always asked for.
DISCOVER_KEEP = 1800
# A published row whose titles change only with Silo's catalog (a list, a
# collection, a season's theme, what's newest): Silo's answer is kept this long
# and its cards are built again from Kodi's details each publish (watched,
# progress). Home's rows publish after every library update (a resume point, a
# watched flag), and asking for all 31 took about 4 s each time, one row (IMDb
# Popular Shows) 2.2-2.6 s on its own. A catalog change, or another profile,
# drops what's kept. Continue Watching, Because You Watched, Recommended for You,
# Because you enjoy, custom filters (they may test watched) and Random are always
# asked for.
KEPT_SECTIONS = ('collection', 'seasonal_themed', 'recently_added', 'recently_released')
ROW_KEEP = 1800
TASTE_SETTING = 'taste_rows'  # Movies' and Shows' "Because you enjoy ..." rows (read_tastes)
# preload_pictures: the longest wait for Kodi to have a card's new picture, a
# moment more to load it, and how long it stays up for the rows to take it.
PRELOAD_WAIT = 2.5
PRELOAD_SETTLE = 0.3
PRELOAD_HOLD = 4
CARDS_GAP = 8  # seconds at least between two publishes: changes come in bursts
ROWS_SETTLE = 2  # seconds after a library change before the rows reload (note_refresh)
TV_REFRESH = 300  # seconds between the TV page's rows (Skyline) while it shows: what's on, and live matches
TV_OPEN_FRESH = 60  # seconds: rows built this recently aren't built again as the TV page opens
TV_AFTER_STOP = 10  # seconds after playback stops: the TV page's rows again
RECENTS_FRESH = 30  # seconds: Recents' rows built this recently, with nothing new since, aren't built again as it opens
RECENTS_REFRESH = 60  # seconds between builds while Recents shows ('5 min ago' moves on)
TV_RECENT_ROW = 1 + [key for key, _ in tvrows.ROWS].index(tvrows.RECENT_ROW)  # the TV page's Recent Channels
TV_IPLAYER_ROW = 1 + [key for key, _ in tvrows.ROWS].index('iplayer_continue')  # its Continue Watching on iPlayer
SWITCHED_FOR = 20  # seconds Skyline may wait for Kodi's banner after a Live TV start (onPlayBackStarted)
REEL_LOOKS = 10  # looks, REEL_WAIT s apart, for a goal of Catch me up's still being cut
GUIDE_LOGO_EVERY = 0.1  # seconds between looks at the guide's focused channel (watch_guide_logo)...
GUIDE_LOGO_IDLE = 0.5  # ...and for the guide opening, while it's closed
RESTART_EVERY = 60  # seconds between the guide's restart rows while it's open...
RESTART_AHEAD = 900  # ...and while it's closed, so it always has cards to open on (tick_restart_row)
RESTART_TRIES = 5  # builds RESTART_EVERY apart until the first cards: Kodi may still be reading its guide
TV_WATCHED_WAIT = 5  # seconds after a channel is watched before On now is rebuilt
TV_NOTE_TRIES = 10  # seconds a channel gone full screen has for Kodi to say which it is (note_tv_watched)
PLAYLIST_EVERY = 900  # seconds between reads of Live TV's playlist for its other screens (publish_playlist_facts)
REMINDER_CHANNELS_AHEAD = 1200  # seconds before kick-off a reminder without channels has the TV rows built
# The team's matches' reminders (sportshub.remind_team): every half hour, the first five
# minutes after a start (ESPN's fixtures and the guide are read by then).
TEAM_REMINDERS_EVERY, TEAM_REMINDERS_FIRST = 30 * 60, 5 * 60
# The playing title's details for a skin's player (silokodi.playing.*).
PLAYING_FIELDS = ('rating.imdb', 'rating.tmdb', 'rating.rtcritic', 'badge1', 'badge2', 'badge3', 'dv', 'mpaa',
                  'air_date', 'tint')
# The playing episode's season and next episode, for the player's Episodes and
# Next Episode buttons (upnext.player_episodes).
EPISODE_FIELDS = ('season_path', 'episode_index', 'next', 'next_label')
AVATAR_TYPES = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp', 'image/gif': '.gif'}
STARTUP_QUIET = 60
# While Silo's live updates arrive, the whole library (34,000 titles take 20 s) is read again this often rather than
# every sync_interval: changes come as they're made. Away longer than LIVE_GAP (its connection starts afresh every
# five minutes, which takes a second), changes may have been missed: sync_interval counts again.
LIVE_SYNC = 12 * 3600
LIVE_GAP = 60
WORKING_MOST = 40  # seconds a skin's sign that something is on its way may show (serviceclient.working)
IPLAYER_WAIT = 0.3  # seconds the TV page's other rows wait for iPlayer's...
IPLAYER_MOST = 60  # ...and iPlayer's are waited for after them
PAGE_LOADING = 6  # seconds a page's rows show while they start loading (then empty ones hide)
DETAILS_SAVE_INTERVAL = 30
PAGES_SAVE_INTERVAL = 300  # also as the service stops
PRELOAD_AT = 10  # seconds after a start: the plugin's code (preload.py), once Home has begun on its rows
# Direct paths' folder pairs in the Playback settings (direct_silo_N, direct_kodi_N).
DIRECT_FOLDERS = 3


# Silo's brand rows on the Discover tab, and the kind each one browses.
BRAND_ROWS = {'studios': 'studio', 'networks': 'network', 'genres': 'genre'}
BRAND_PICTURE_FOR = 24 * 3600
BRAND_PICTURES_KEY = 'brand_pictures'  # syncdb meta: the pictures, kept across restarts
BRAND_WORKERS = 5  # Silo takes about a second for each (it asks TMDB), so a row's are asked together


SYNC_FAILURES_BEFORE_NOTICE = 3
SYNC_NOTICE_EVERY = 24 * 3600  # seconds


def sync_failure_notice(state, error, now):
    """(new state, whether to tell the user) after a sync failed. A failure
    Silo or the add-on is the cause of counts: an answer Silo refuses, a crash.
    Silo or the network being down doesn't: that passes by itself, and isn't
    worth a message on a TV each time."""
    state = dict(state or {})
    status = getattr(error, 'status', None)
    if isinstance(error, requests.RequestException) or (status is not None and not 400 <= status < 500):
        return state, False
    state['count'] = state.get('count', 0) + 1
    if state['count'] < SYNC_FAILURES_BEFORE_NOTICE or now - state.get('told', 0) < SYNC_NOTICE_EVERY:
        return state, False
    state['told'] = now
    return state, True



def reopen_after_trailer(trailer_from):
    """The info page a trailer was played from (silokodi.trailer_return,
    "<type>|<dbid>"), with the trail Back follows kept and the button or video
    that played it focused (silokodi.trailer_focus, "<control>|<item>")."""
    kind, _, dbid = trailer_from.partition('|')
    focus = kodi.get_property('trailer_focus')
    kodi.clear_property('trailer_focus')
    xbmc.executebuiltin('RunPlugin(plugin://plugin.video.kodiconnectforsilo/?%s)' % urlencode(
        {'mode': 'info', 'type': kind, 'dbid': dbid, 'trail': 'keep', 'focus': focus}))


def sync_every():
    """The sync_interval setting, in seconds."""
    return 60 * max(5, kodi.setting_int('sync_interval') or 60)


def clear_working(most=0):
    """Take a skin's sign that something is on its way down (serviceclient.working):
    the player has it now, or gave it up; or it was left on by a process Kodi
    ended (most: only once it's this many seconds old)."""
    since = kodi.get_property('working')
    if not since:
        return
    try:
        age = time.time() - float(since)
    except ValueError:
        age = most
    if not 0 <= age < most:
        kodi.clear_property('working')


class Player(xbmc.Player):
    theme_playing = False  # what started last was a show page's theme tune (onPlayBackStarted)

    def __init__(self, service):
        xbmc.Player.__init__(self)
        self.service = service
        self.last_time = None
        self.paused_at = None
        self.credits_note = aftercredits.Note(service.later)

    def onPlayBackStarted(self):
        # Kodi tells this player of the theme tune (theme.py) too: its lowered
        # volume isn't put back, nor does its stop count as playback ending (_ended).
        playing = xbmc.getInfoLabel('Player.FilenameAndPath')
        self.theme_playing = self.service.theme.owns(playing)
        if self.theme_playing:
            return
        self.service.playback.on_opening()
        # Anything else starting (a film over a theme tune's page): Kodi's volume as it was.
        self.service.theme.restore_volume()
        # A Live TV channel starting: Kodi shows its banner for Display channel
        # info's seconds; Skyline keeps it hidden (live.switched: 1, then 2 once
        # it has seen the banner) unless the viewer browses or asks for it.
        # (getPlayingFile gives the channel's stream address; Kodi's item is pvr://.)
        if playing.startswith('pvr://channels/'):
            kodi.set_property('live.switched', '1')
            stamp = time.time()
            self.switched_at = stamp
            self.service.later(SWITCHED_FOR, self.end_switched, stamp)

    def end_switched(self, stamp):
        """Skyline never saw Kodi's banner for that start (Display channel info
        Off, say): stop hiding, so a later banner shows."""
        if getattr(self, 'switched_at', None) == stamp and kodi.get_property('live.switched') == '1':
            kodi.set_property('live.switched', '')

    def onPlayBackPaused(self):
        self.paused_at = time.time()

    def onPlayBackResumed(self):
        """A Silo title unpaused after a while: back a few seconds (the
        unpause_back setting), as PlexMod for Kodi does, to pick up the thread."""
        paused_at, self.paused_at = self.paused_at, None
        back = kodi.setting_int('unpause_back')
        if not back or not self.service.playback.active or paused_at is None \
                or time.time() - paused_at < UNPAUSE_MIN:
            return
        try:
            self.seekTime(max(0.0, self.getTime() - back))
        except RuntimeError:
            pass

    def onAVStarted(self):
        clear_working()
        playing_file = ''
        try:
            playing_file = self.getPlayingFile()
            self.service.cameras.av_started(playing_file)
            self.service.multiview.av_started(playing_file)
            catchmeup.started(playing_file, self.service.later)
        except RuntimeError:
            pass
        session = self.service.playback.on_started(playing_file)
        if session:
            self.last_time = None
            self.service.recently_played[session.content_id] = time.time()
            self.rewind(session)
            self.service.tell_upnext(session)
            self.show_markers(session)
            self.credits_note.started(session, aftercredits.of_film(self.service.db, session.content_id))
            self.service.publish_playing(session.content_id)
            playeraudio.apply(session)
            subtitlebrightness.apply(self.service.client)
            if not playersubs.apply_pick(self.service, self, session):
                playersubs.apply_pref(self.service, session)
        self.preview(session)
        tracks.publish()
        if playing_file and not self.theme_playing and self.isPlayingAudio():
            self.service.music.started(playing_file)

    def preview(self, session):
        """Pictures while the viewer seeks (seekpreviews): for a Silo title only."""
        try:
            at = self.getTime()
        except RuntimeError:  # it has stopped already
            session = None
        if session:
            self.service.seek_previews.started(session, at)
        else:
            self.service.seek_previews.stop()

    def onAVChange(self):
        # Another audio or subtitle track, whoever chose it.
        tracks.publish()

    def onPlayBackStopped(self):
        clear_working()
        self.service.cameras.stopped()
        self.service.multiview.stopped()
        self.service.recents_stopped()
        self.service.music.stopped()
        self.reel_check(False)
        self._ended()

    def onPlayBackEnded(self):
        clear_working()
        self.service.cameras.stopped()
        self.service.multiview.stopped()
        self.service.recents_stopped(ended=True)
        self.service.music.stopped(ended=True)
        self.reel_check(True)
        self._ended()

    def onPlayBackError(self):
        clear_working()
        self.service.cameras.stopped(failed=True)
        self.service.multiview.stopped(failed=True)
        self.service.recents_stopped()
        if catchmeup.state():  # a goal that wouldn't play: the next, or live
            self.reel_check(True)
        else:
            kodi.clear_property(highlights.REEL_BACK)
            self.reel_check(False)
        self._ended()

    def reel_check(self, ended):
        """Goals in a row (highlights.play_goals): a goal ended or was stopped; a
        moment later, the next, or its goals leave Kodi's queue and, started from
        a match on now, the match is live again."""
        if kodi.get_property(highlights.REEL_BACK) or highlights.reel_queue() is not None:
            self.service.later(highlights.REEL_WAIT, self.reel_after, ended)

    def reel_after(self, ended, looks=0):
        try:
            playing = self.getPlayingFile() if self.isPlaying() else ''
        except RuntimeError:
            playing = ''
        step = highlights.reel_next(ended, playing)
        if step == 'wait':
            return
        if not playing and looks < REEL_LOOKS and catchmeup.loading():
            self.service.later(highlights.REEL_WAIT, self.reel_after, ended, looks + 1)
            return
        highlights.clear_reel(playing)
        catchmeup.clear()
        back = kodi.get_property(highlights.REEL_BACK)
        kodi.clear_property(highlights.REEL_BACK)
        if back and step == 'live':
            from . import moments
            kodi.log('Goals: the last goal played: channel %s live again' % back)
            moments.play_live(back)

    def rewind(self, session):
        """A resumed title: start a little before where it was left (Session.rewind_target)."""
        try:
            target = session.rewind_target(self.getTime())
            if target is not None:
                self.seekTime(target)
                kodi.log('Resumed %s at %.1f s, a little before where it was left' % (session.content_id, target))
        except RuntimeError:
            pass

    def show_markers(self, session):
        """Silo's intro, recap, credits and preview markers for the skin's
        seek bar (silokodi.markers.<kind>), as Silo's players colour them."""
        try:
            total = self.getTotalTime()
        except RuntimeError:
            total = 0
        ranges = upnext.marker_ranges(session.markers or [], total, session.origin)
        for kind in upnext.MARKER_KINDS:
            kodi.set_property('markers.' + kind, ranges.get(kind, ''))

    def _ended(self):
        # The theme tune ending or stopping (theme.py) isn't the viewer's playback:
        # it rebuilt the TV page's rows 10 s on and made the TV preview wait.
        if self.theme_playing:
            self.theme_playing = False
            return
        # When playback last stopped: an IPTV provider allowing one stream
        # refuses the next for some seconds (Skyline's TV preview waits).
        kodi.set_property('stopped_at', str(int(time.time())))
        subtitlebrightness.restore()  # the viewer's own subtitle colour, if Silo's brightness dimmed it
        # The TV page's rows soon after (Continue watching on iPlayer takes
        # what was just watched; the BBC has it a few seconds later).
        self.service.tv_rows_due = time.time() + TV_AFTER_STOP  # the service's loop asks for them then
        self.credits_note.clear()
        self.service.seek_previews.stop()
        for kind in upnext.MARKER_KINDS:
            kodi.clear_property('markers.' + kind)
        for field in PLAYING_FIELDS + EPISODE_FIELDS + ('cast_file',):
            kodi.clear_property('playing.' + field)
        # A trailer from a Silo-style skin's info page: reopen that page
        # (silokodi.trailer_return, "<type>|<dbid>"). The skin covers the
        # window under it meanwhile (silokodi.trailer_playing), and the page
        # clears that as it opens; if it doesn't open, the cover goes anyway.
        trailer_from = kodi.get_property('trailer_return')
        if trailer_from:
            kodi.clear_property('trailer_return')
            reopen_after_trailer(trailer_from)
            self.service.later(TRAILER_COVER_MAX, kodi.clear_property, 'trailer_playing')
        session = self.service.playback.on_stopped(self.last_time)
        if session:
            self.service.recently_played[session.content_id] = time.time()
            # Silo has the new watch state now; pull it in shortly.
            self.service.enqueue(('state', session.content_id))
            # Continue Watching at once (the next episode, or this one's new
            # place): on its own thread, as the worker may be busy with what
            # waited for playback to stop (a 6 s details check held it 7 s).
            # The other rows reload after it (note_refresh): together they took
            # 3 s to show Continue Watching on a TV box, it alone about 1.
            self.service.priority_cards = True
            kodi.background('cards', self.service.publish_home_cards_safely)

    def tick(self):
        if not self.service.playback.active:
            return
        try:
            if not self.isPlayingVideo():
                return
            self.last_time = self.getTime()
            paused = xbmc.getCondVisibility('Player.Paused')
        except RuntimeError:
            return
        self.service.playback.on_tick(self.last_time, paused)
        self.credits_note.tick(self.last_time)
        playersubs.save_choice(self.service, self.service.playback.active)


def direct_folders():
    """Direct paths' (Silo folder, Kodi folder) pairs from the Playback
    settings, leaving out any not filled in on both sides."""
    pairs = [((kodi.setting('direct_silo_%d' % n) or '').strip(), (kodi.setting('direct_kodi_%d' % n) or '').strip())
             for n in range(1, DIRECT_FOLDERS + 1)]
    return [pair for pair in pairs if all(pair)]


def library_facts(counts):
    """'1,087 movies · 529 shows · 28,374 episodes', leaving out what's missing."""
    parts = [('{:,} %s' % (single if n == 1 else plural)).format(n)
             for kind, single, plural in (('movie', 'movie', 'movies'), ('tvshow', 'show', 'shows'),
                                          ('episode', 'episode', 'episodes'))
             for n in [counts.get(kind) or 0] if n]
    return '  ·  '.join(parts)


class Monitor(xbmc.Monitor):
    def __init__(self, service):
        xbmc.Monitor.__init__(self)
        self.service = service

    def onSettingsChanged(self):
        self.service.sync_keymap()
        self.service.note_taste_setting()

    def onNotification(self, sender, method, data):
        if jump.handle(sender, method):  # a skin's A-Z bar
            return
        if tracks.handle(sender, method):  # a skin's player sheet
            return
        if self.service.finder.handle(sender, method):  # a skin's search page
            return
        if method.endswith(upnext.PLAY_ACTION):
            # Up Next chose to play the next episode: open it as the library item.
            info = upnext.decode(data) or {}
            if info.get('episodeid'):
                kodi.jsonrpc('Player.Open', item={'episodeid': info['episodeid']})
            return
        if method == 'VideoLibrary.OnUpdate':
            try:
                update = json.loads(data)
                item = update.get('item') or {}
                if item.get('type') and item.get('id') is not None:
                    # An episode's show from the add-on's records: only it is forgotten with it.
                    show = self.service.db.show_of(item['id']) if item['type'] == 'episode' else None
                    self.service.details.forget(item['type'], item['id'], show)
                    self.service.home_cards_soon()
                if not all(self.service.native_counts.values()):
                    self.service.native_recheck = True
                self.service.kodi_updated(update)
            except Exception as error:
                kodi.log_warning('Could not handle a Kodi library update: %s' % error)


def discover_row(page, row_id):
    """Whether a published row is one of Silo's Discover rows (kept DISCOVER_KEEP):
    not Home's, Yours, a search or a title's More Like This."""
    return page == 'requests' and not str(row_id).startswith(('mine', 'search:', 'similar:'))


def requested_available(card):
    """Whether a requested title can be watched: in the library (as its
    LIBRARY tag says) or Silo has it."""
    return bool(card.get('kodi_id')) or card.get('state') == 'available'


class Service(object):
    # Each row's thread's timings for its log line: Silo's time, details' (time, asked of Kodi).
    row_timing = threading.local()
    # The layout's Home window properties as last set (show_layout), and the
    # lock that keeps the main loop's and the worker's sets from interleaving.
    layout_shown = None
    layout_lock = threading.Lock()
    native_token = None  # the refresh token native_counts' answers are for
    art_pruned = 0  # when art_attempts last lost its old entries
    cards_unsaved = False  # the TV page's rows changed since home_cards was last saved
    # Skyline's Recents page's rows (tick_recents): when last built, and a build asked
    # for (a card removed, the TV page's Recent Channels changed).
    recents_tracker = None
    recents_at = 0
    recents_publishing = recents_shown = recents_due = False
    # Live TV's screens: the TV page's rows (tick_tv_rows), the playlist's
    # facts, the guide's restart row and a channel watched full screen.
    tv_publishing = False  # the TV page's rows are being built
    tv_rows_at = 0  # when they last started
    tv_page_shown = False  # as the main loop last saw it
    playlist_reading, playlist_read_at = False, 0  # publish_playlist_facts
    restart_publishing, restart_published = False, 0  # publish_restart_cards_soon
    restart_shown = None  # the restart row's properties as last set
    restart_tries = 0  # builds with the guide closed (tick_restart_row)
    tv_watching_seen = ('', False)  # tv_watching as the main loop last saw it
    tv_note_tries = 0  # seconds left to note the channel gone full screen as watched

    def __init__(self):
        self.monitor = Monitor(self)
        self.version = kodi.version()
        self.cameras = cameras.Cameras(self.monitor)  # Skyline's Cameras page and doorbell panel
        self.seek_previews = seekpreviews.SeekPreviews()  # pictures over the seek bar
        self.multiview = multiview.Multiview(self.monitor)  # Skyline's Multiview page
        self.house = house.House()  # Skyline's Home panel (house.py)
        self.on_show = onshow.OnShow()  # the screensaver waits while one of those pages is on show
        self.store = Store(kodi.profile_dir())
        self.client = SiloClient(self.store, self.version, xbmc.getInfoLabel('System.FriendlyName'))
        self.db = SyncDB(kodi.profile_dir())
        # After a power cut: say what was recovered (the file left aside is kept for a look).
        if self.db.damaged:
            kodi.log_warning('The saved library was damaged (%s): set aside, rebuilding it from Silo' % self.db.damaged)
        if self.store.recovered:
            kodi.log_warning('The sign-in record was unreadable: restored from its last-good copy')
        # What the viewer marks watched or unwatched in Kodi, kept while Silo is away.
        self.marks = Marks(self.client, self.db, lambda: self.store.get('profile_id'))
        self.port = kodi.setting_int('relay_port') or DEFAULT_PORT
        self.syncer = Syncer(self.client, self.db, self.open_kodi, self.port, log=kodi.log,
                             should_stop=self.monitor.abortRequested, progress=self.sync_progress,
                             wait_while_busy=self.wait_while_playing)
        self.relay = Relay(self.client, self.db, self.refresh_art, self.play, self.command, self.port, log=kodi.log,
                           media_allowed=self.media_allowed)
        self.playback = PlaybackManager(self.client, self.version, self.playback_settings, log=kodi.log,
                                        media_url=self.relay.media_url,
                                        ledger=os.path.join(kodi.profile_dir(), 'open_sessions.json'),
                                        restart=self.restart_playback, exists=kodi.file_exists,
                                        notify=self.playback_notice, wait=self.monitor.waitForAbort)
        self.player = Player(self)
        # The add-on's switch, which Skyline's settings screen also switches (skinoptions).
        self.theme = ThemePlayer(lambda: kodi.setting_bool('theme_music'),
                                 os.path.join(kodi.profile_dir(), 'themes'), log=kodi.log,
                                 volume=lambda: kodi.setting_int('theme_volume') or 100)
        self.catchup = catchup.Rewriter()
        # Titles' pictures saved before they're first shown (pictures.py).
        self.pictures = pictures.Pictures(self.db, self.port, self.monitor,
                                          lambda: self.store.signed_in and self.db.meta('first_sync_done'))
        # Info pages' details from Silo, before they're opened.
        self.pages = pageanswers.PageAnswers(
            functools.partial(commands.page_answer, self), lambda kind, dbid: (self.db.by_kodi(kind, dbid) or {}).get('content_id'),
            lambda: '%s|%s' % (self.store.get('server_url') or '', self.store.get('profile_id') or ''), self.monitor,
            failures=commands.SILO_ERRORS,
            ready=lambda: self.store.signed_in and xbmc.getSkinDir() == keymap.SKIN, rested=preload.soon)
        self.music = music.Music(self.monitor, self.player, self.theme.owns)  # Skyline's music playing view
        self.music_rows = musicrows.MusicRows(self.monitor, self.publish_values, self.music.tint)  # and its Music page
        self.music.heard = self.music_rows.heard
        self.youtube = youtubeahead.YouTubeAhead(self.monitor)  # its TV screen loaded before it's opened
        # Tasks in order, but Home's cards first: they show the viewer's own
        # changes (a title marked watched) and would otherwise wait behind a
        # queue of syncs. (priority, sequence, task); None stops the worker.
        self.tasks = queue.PriorityQueue()
        self.task_number = itertools.count()
        self.queued = set()  # tasks waiting in self.tasks: each waits there once
        self.queued_lock = threading.Lock()
        self.tick_error = ('', 0)  # the main loop's last error, and when it was logged
        self.use_art_widths(xbmcgui.getScreenWidth())
        self.listener = None
        # Timers still waiting (later()): cancelled as the service stops, as
        # Kodi waits for every thread of the add-on and kills it after 5 s
        # (a restart within 20 s of starting waited on the picture sizes' timer).
        self.timers, self.timers_lock = [], threading.Lock()
        self.recently_played = {}
        self.notices_shown = set()  # Silo notification ids already shown (show_notice)
        self.subtitle_pick = None  # (stored subtitle id, position) to apply when Search online's restart starts
        self.art_attempts = {}
        # Home-row cards whose picture the relay turned away (series_art):
        # Kodi never asks again for a picture under an address that failed
        # in its session, so the card gets a new address once Silo's link is
        # current again. key -> the retry mark in that address.
        self.art_turned_away = set()
        self.art_retry = {}
        # One refresh per item at a time: content id -> (its lock, threads using it).
        self.art_locks, self.art_locks_lock = {}, threading.Lock()
        self.progress_dialog = None
        self.next_sync = 0
        self.synced_at = 0  # when the last whole sync was queued
        self.live_at = 0  # when Silo's live updates were last there (check_sync)
        self.live_missed = False  # they were away long enough since synced_at to have missed some
        self.next_home = 0  # when Home's layout and rows are asked for again, with no sync to do it
        self.next_progress = 0
        self.signed_out_notice = False
        self.display_checked = False  # asked (or no need to) what the TV shows: ask_about_display
        self.published_signed_in = None
        self.next_layout = 0  # when to ask Silo for Home's layout again, while there is none (publish_layout_safely)
        self.layout_failed = False  # Silo didn't give it when last asked
        self.forgetting = False  # forget_home runs
        self.home_rows = []  # the profile's Silo home rows, as last published
        self.watching = {}  # Silo's Continue Watching rows' titles, by row id (note_watching)
        self.ranked = set()  # ids of Home rows drawn as a Top 10 (rows.ranked_rows)
        self.details = DetailsCache()  # library details for rows, until they change
        self.home_cards = {}  # every page's rows as published properties (rows.py)
        self.brand_pictures = None  # 'kind:slug' -> [when, its hero picture]: brand_pictures_for
        self.brand_lock = threading.Lock()
        self.page_sources = {}  # page -> [(row id, library id)], from the layout
        self.row_titles = {}  # (library id, row id) -> the title Silo last gave it with its items
        self.home_cards_due = 0  # when to publish them again (0: not due)
        self.cards_published = 0  # when they were last published
        self.rows_refresh_due = 0  # when the rows reload for a library change (note_refresh)
        self.rows_refreshed = 0  # when they last did
        self.priority_cards = False  # a stop's publish (Continue Watching) runs: rows reload after it
        self.discover_rows = {}  # (page, row id, library id) -> (when, cards): DISCOVER_KEEP
        self.tastes, self.taste_rows_on = [], None  # the profile's tastes and TASTE_SETTING, as the layout last had them
        self.kept_rows = {}  # (row id, library id) -> (when, Silo's items): KEPT_SECTIONS, ROW_KEEP
        self.cards_lock = threading.Lock()
        self.preloads = 0  # preload_pictures' rounds: a later one keeps its pictures up
        self.native_counts = {}  # Kodi library row path -> has items, for native_token
        self.native_recheck = False  # set by a library change while a row is held back
        self.next_recheck = None  # when to confirm the details loaded from disk
        self.next_save = self.next_pages_save = 0
        # The skin's layout as last published, and the pages viewed so far:
        # a page's rows load only once it has been opened (Home always).
        self.layout = {}
        self.viewed_pages = {'home'}
        self.refresh_token = None  # silokodi.library_updated, as last put in row paths
        self.loading_until = {}  # page -> when its silo.<page>.loading flag ends
        self.library_update_pending = False
        self.deferred = []
        self.library_events = Debouncer(quiet=LIBRARY_QUIET, limit=LIBRARY_LIMIT)
        self.item_events = Debouncer(quiet=ITEM_QUIET, limit=ITEM_LIMIT)
        # Watchlist, favourites and history, kept for the skin's pages: fetched
        # once signed in, and again after the watch state changes (not during
        # playback, which sends a change with every progress report).
        self.personal = PersonalLists(self.client, lambda: self.store.get('profile_id'), log=kodi.log)
        self.personal_events = Debouncer(quiet=PERSONAL_QUIET, limit=PERSONAL_WAIT)
        self.personal_due = True
        self.tv_publishing = False
        self.tv_rows_good = 0  # when the TV page's rows were last built (0: not since Kodi started)
        # Custom menus' rows (Skyline's custom pages), listed in the background (customrows.py).
        self.custom_rows = customrows.CustomRows(playing=lambda: xbmc.Player().isPlayingVideo())
        self.tv_follower = tvrows.Follower()  # the TV page's preview follows focus
        self.live_prompts = liveprompts.Prompts(playing=tvrows.playing_channel)  # Start over, Coming up next
        self.live_prompts_for = ''  # the channel they were for
        self.tv_watching = ('', False)  # Live TV's channel and whether full screen (tv_watch_changed)
        self.tv_rows_due = 0  # when On now is rebuilt for a channel watched (0: not due)
        # Skyline's Recents page (recents.py): what plays and which places open.
        self.recents_tracker = recents.Tracker()
        self.finder = finder.Finder(lambda words: self.request_cards('search:' + words))  # Skyline's search page

    def close_leftover_sessions(self):
        """Silo sessions the last run left open (Kodi killed or crashed while
        playing), ended in the background. Not while a video plays: the
        service restarted under it, and its session is still in use."""
        leftovers = self.playback.leftovers()
        if not leftovers or xbmc.Player().isPlayingVideo():
            return
        kodi.background('leftover-sessions', self.playback.close_leftovers, leftovers)

    # ----- Kodi's database -----

    def open_kodi(self):
        path, version = kodidb.find_video_db(kodi.database_dir())
        if not path:
            raise RuntimeError('Kodi video database not found')
        return kodidb.open_video_db(path, version)

    # ----- main loop -----

    def run(self):
        kodi.log('Starting KodiConnectForSilo %s' % self.version)
        kodi.set_property('relay_token', self.relay.token)  # the plugin's key to /play and /command
        try:
            self.relay.start()
        except OSError as error:
            kodi.log_error('Cannot listen on 127.0.0.1:%d: %s' % (self.port, error))
            kodi.notify(kodi.string(30121) % self.port)
        # The viewer's own items in Skyline's bar: before anything that waits for Silo.
        try:
            menu.start(xbmc.getSkinDir() == keymap.SKIN)
        except Exception as error:  # never let it stop the service starting
            kodi.log_warning('Menu: not read: %s' % error)
        self.close_leftover_sessions()
        subtitlebrightness.restore()  # Kodi stopped mid-film with a dimmed subtitle colour
        self.start_quickly()
        self.sync_keymap()
        # A skin's settings toggles (Skyline's Silo screensaver, Hide spoilers,
        # theme music) as the settings stand now; the skin asks again as its screen opens.
        try:
            skinoptions.state()
        except Exception as error:  # never let it stop the service starting
            kodi.log_warning('Could not read the skin options\' settings: %s' % error)
        # Kodi's picture sizes for the menus' size (bigart): asked once Home has settled.
        self.later(BIG_ART_DELAY, self.check_big_art)
        worker = threading.Thread(target=self.work, name='silokodi-worker')
        worker.daemon = True
        worker.start()
        trailers = threading.Thread(target=self.watch_trailers, name='silokodi-trailers')
        trailers.daemon = True
        trailers.start()
        logos = threading.Thread(target=self.watch_guide_logo, name='silokodi-guide-logo')
        logos.daemon = True
        logos.start()
        custom = threading.Thread(target=self.custom_rows.watch, args=(self.monitor,), name='silokodi-custom-rows')
        custom.daemon = True
        custom.start()
        for target, name in ((self.cameras.watch, 'silokodi-cameras'), (self.cameras.watch_rings, 'silokodi-doorbell'),
                             (self.multiview.watch, 'silokodi-multiview'), (self.pictures.watch, 'silokodi-pictures'),
                             (self.youtube.watch, 'silokodi-youtube'), (self.music.watch, 'silokodi-music'),
                             (self.music_rows.watch, 'silokodi-music-rows'), (self.pages.watch, 'silokodi-pages')):
            thread = threading.Thread(target=target, name=name)
            thread.daemon = True
            thread.start()
        ticks = 0
        while not self.monitor.waitForAbort(1):
            ticks += 1
            try:
                self.tick(ticks)
            except Exception as error:  # one bad second must not end the service
                self.tick_failed(error)
        self.on_show.release()
        kodi.log('Stopping KodiConnectForSilo')
        self.shut_down(worker)

    def shut_down(self, worker):
        """Stop, within the 5 s Kodi allows. The relay's port is closed
        first: a service Kodi has to kill keeps it until Kodi restarts, and
        the next one (after an update, or the add-on turned off and on)
        then can't listen, so artwork stops loading. One failing step must
        not skip the rest: saving the details once failed, and the relay
        was never closed."""
        steps = (('timers', self.cancel_timers),
                 ('doorbell', self.cameras.stop),
                 ('seek previews', self.seek_previews.stop),
                 ('relay', self.relay.stop),
                 ('events', self.stop_listener),
                 ('search', self.finder.stop),
                 ('details', self.save_details),
                 ('pages', self.pages.save),
                 ('playback', lambda: self.playback.on_stopped(self.player.last_time)),
                 ('worker', lambda: (self.tasks.put((-1, next(self.task_number), None)),
                                     worker.join(WORKER_STOP_WAIT))),
                 ('database', self.db.close))
        began, taken = time.time(), []
        for name, step in steps:
            started = time.time()
            try:
                step()
            except Exception as error:  # the next step still runs
                kodi.log_warning('Stopping (%s): %s' % (name, error))
            taken.append('%s %.2f s' % (name, time.time() - started))
        kodi.log('Stopped in %.2f s (%s); threads left: %s' % (
            time.time() - began, ', '.join(taken),
            ', '.join(sorted(t.name for t in threading.enumerate() if t is not threading.current_thread())) or 'none'))

    def later(self, delay, func, *args):
        """func(*args) on its own thread in delay seconds, unless the
        service stops first (cancel_timers)."""
        timer = threading.Timer(delay, func, args)
        timer.daemon = True
        with self.timers_lock:
            self.timers = [t for t in self.timers if t.is_alive()] + [timer]
        timer.start()
        return timer

    def cancel_timers(self):
        with self.timers_lock:
            timers, self.timers = self.timers, []
        for timer in timers:
            timer.cancel()

    def ask_about_display(self, ticks):
        """Once, for someone signed in before sign-in asked what the TV
        shows (display.py): when Home is up with nothing playing and no
        dialog open. The plugin asks, so the service's loop isn't held."""
        if self.display_checked or ticks < DISPLAY_ASK_AFTER or ticks % 5:
            return
        if self.playing() or not xbmc.getCondVisibility('Window.IsActive(home) + !System.HasActiveModalDialog'):
            return
        self.display_checked = True
        if display.needs_asking(self.store):
            xbmc.executebuiltin('RunPlugin(plugin://plugin.video.kodiconnectforsilo/?mode=display)')

    def tick(self, ticks):
        """The main loop's second: what's due now."""
        if ticks == PRELOAD_AT and self.store.signed_in and xbmc.getSkinDir() == keymap.SKIN and not self.playing():
            preload.load()  # the first page opened shouldn't wait for it
        if ticks % 10 == 0:  # the skin may have changed
            self.sync_keymap()
            self.sync_rating_order()
        if ticks % 60 == 0:
            self.remind_tv()
        clear_working(WORKING_MOST)
        if getattr(self, 'house', None):
            self.house.tick()
        if getattr(self, 'on_show', None):
            self.on_show.tick()
        self.publish_tv_title()  # the banner's picture as channels are browsed: each second
        # The overlay's previous / next channel cards: what's on them changes on its own.
        if ticks % 30 == 15 and (getattr(self, 'tv_playing', None) or ('', ''))[1]:
            self.publish_neighbours(self.tv_playing[1])
        self.tick_restart_row()
        # A channel the TV page previewed, now watched full screen, counts as
        # watched: noted as it goes full screen (tv_watching), not every 2 s.
        if self.tv_watching != self.tv_watching_seen:
            self.tv_watching_seen = self.tv_watching
            self.tv_note_tries = TV_NOTE_TRIES if self.tv_watching[1] else 0
        if self.tv_note_tries:
            self.tv_note_tries = 0 if self.note_tv_watched() else self.tv_note_tries - 1
        try:
            self.tv_follower.tick(time.time())
        except Exception as error:  # never let it stop the service
            kodi.log_warning('TV preview follow: %s' % error)
        if self.tv_rows_due and time.time() >= self.tv_rows_due:
            self.tv_rows_due = 0
            kodi.set_property('tv.refresh', '1')
        self.tick_tv_rows(ticks)
        if self.recents_tracker:
            try:
                self.recents_tracker.tick(ticks)
            except Exception as error:  # never let it stop the service
                kodi.log_warning('Recents: %s' % error)
        self.tick_recents()
        # Skyline's Sports Hub or Sports page, while it's open: the scores, clocks
        # and what's on; a match's centre: while it's on, its stats and timeline
        # (every 30 s); before kick-off, from 90 minutes before, its lineups and
        # the kick-off itself (every 90 s).
        if ticks % 30 == 20 and xbmc.getCondVisibility('Window.IsVisible(1184) | Window.IsVisible(1186)'):
            from . import sportshub
            kodi.background('sports-hub', sportshub.publish)
        if ticks % TEAM_REMINDERS_EVERY == TEAM_REMINDERS_FIRST:  # the team's matches' reminders set themselves
            from . import sportshub
            kodi.background('team-reminders', sportshub.remind_team)
        if ticks % 30 == 25 and kodi.get_property('mc.state') in ('in', 'pre'):  # none opened: not even loaded
            from . import matchcentre
            if matchcentre.due(ticks % 90 == 25) and xbmc.getCondVisibility('Window.IsVisible(1187)'):
                kodi.background('match-centre', matchcentre.refresh)
        if ticks % 30 == 0:  # Live TV's playlist, rewritten by its add-on now and then
            try:
                self.catchup.check(self.playing())
            except Exception as error:  # never let it stop the service
                kodi.log_warning('Catch-up rewrite: %s' % error)
        if self.store.changed_on_disk():
            self.store.reload()
        self.publish_signed_in()
        if not self.store.signed_in:
            self.stop_listener()
            return
        self.start_listener()
        self.ask_about_display(ticks)
        now = time.time()
        if self.next_layout and now >= self.next_layout:
            self.next_layout = 0
            self.enqueue('layout')
        self.check_sync(now)
        if now >= self.next_progress:
            connected = self.listener and self.listener.connected
            self.next_progress = now + (PROGRESS_POLL if connected else PROGRESS_POLL_OFFLINE)
            self.enqueue('progress')
        self.player.tick()
        self.theme.tick()
        self.note_viewed_page()
        self.note_refresh()
        if self.native_recheck and self.layout and not self.playing():
            # A library change may have filled a Kodi row held back as empty.
            self.native_recheck = False
            self.native_counts.clear()
            self.apply_layout()
        if self.home_cards_due and now >= self.home_cards_due and self.store.signed_in:
            self.home_cards_due = 0
            self.enqueue('homecards')
        self.end_loading()
        if self.next_recheck and now >= self.next_recheck and not self.playing():
            self.next_recheck = None
            self.enqueue('recheck')
        if now >= self.next_save and self.details.dirty:
            self.next_save = now + DETAILS_SAVE_INTERVAL
            self.save_details()
        if now >= self.next_pages_save and self.pages.dirty:
            self.next_pages_save = now + PAGES_SAVE_INTERVAL
            self.pages.save()
        catalog = self.library_events.due() + self.item_events.due()
        if catalog:
            self.kept_rows.clear()  # their titles may have changed
        for task in catalog:
            self.enqueue(task)
        if self.personal_events.due():
            self.personal_due = True
        if self.personal_due and not self.playing():
            self.personal_due = False
            self.personal.refresh_soon()
        if self.deferred and not self.playing():
            for task in self.deferred:
                self.enqueue(task)
            self.deferred = []
        if self.library_update_pending and self.tasks.empty():
            self.library_update_pending = not kodi.refresh_library_views(refresh_list=False)

    def check_sync(self, now):
        """Queue the sync of the whole library when it's due: every
        sync_interval, or LIVE_SYNC while Silo's live updates arrive without a
        gap (LIVE_GAP: also Kodi asleep, no tick for as long). Home's rows,
        which each sync brought up to date, are asked for every sync_interval
        still (Silo changes some on its own: what's trending)."""
        every = sync_every()
        if self.live_at and now - self.live_at > LIVE_GAP and not self.live_missed:
            self.live_missed = True
            self.next_sync = min(self.next_sync, max(now, self.synced_at + every))
        if self.listener and self.listener.connected:
            self.live_at = now
        if now >= self.next_sync:
            live = self.live_at == now
            self.synced_at, self.live_missed = now, False
            self.next_sync = now + (max(every, LIVE_SYNC) if live else every)
            self.next_home = now + every
            self.enqueue('sync')
        elif self.next_home and now >= self.next_home and not self.playing():
            self.next_home = now + every
            self.enqueue('layout')

    def tick_failed(self, error):
        """Log a failed second, once a minute while it keeps failing the same way."""
        message = '%s: %s' % (type(error).__name__, error)
        now = time.time()
        if message != self.tick_error[0] or now - self.tick_error[1] >= 60:
            kodi.log_error('Main loop: %s' % message)
            self.tick_error = (message, now)

    def sync_keymap(self):
        """The Silo Skyline skin's keymaps: Live TV's and the player's (keymap.py)."""
        try:
            keymap.sync()
        except OSError as error:
            kodi.log_warning('Skyline keymaps: %s' % error)

    def sync_rating_order(self):
        """Kodi's main rating follows the skin's rating switches: hide IMDb's
        and Browse's Rating sort and More Like This go by TMDB's. New titles
        take the order as they sync; the ones there switch over at once, in
        the background (a few seconds for a big library)."""
        if not hasattr(self, 'syncer'):  # not started yet
            return
        try:
            order = skinoptions.rating_order()
            self.syncer.rating_order = order
            wanted = ','.join(order)
            if getattr(self, 'rating_order_busy', False) or wanted == getattr(self, 'rating_order_done', None):
                return
            if wanted == (self.db.meta('rating_order') or ','.join(mapping.RATING_ORDER)):
                self.rating_order_done = wanted
                return
        except Exception as error:  # never let it stop the main loop
            kodi.log_warning('Rating order: %s' % error)
            return
        self.rating_order_busy = True

        def switch():
            try:
                started = time.time()
                with self.open_kodi() as video:
                    video.set_default_ratings(order)
                self.db.set_meta('rating_order', wanted)
                self.rating_order_done = wanted
                kodi.log('Main ratings now %s (%.1f s)' % (wanted, time.time() - started))
            except Exception as error:
                kodi.log_warning('Could not switch the main ratings: %s' % error)
            finally:
                self.rating_order_busy = False
        kodi.background('rating-order', switch)

    def start_quickly(self):
        """Give Home its rows as soon as Kodi starts: the last layout and the
        saved library details at once, then Silo's current layout before the
        sync, which waits a minute so it doesn't compete with Home loading on a
        small device (the first sync ever runs at once)."""
        self.publish_library_facts()  # a skin's header: what the library holds
        if not self.store.signed_in:
            self.forget_home()  # not the rows of whoever was signed in
        loaded = self.details.load(self.details_path())
        if loaded:
            self.next_recheck = time.time() + STARTUP_QUIET
        self.pages.load()
        self.layout = self.db.meta('layout') or {}
        # The ranked rows the layout was made with: rows a skin loads before
        # the layout is published again still get their numbers.
        self.ranked = set(self.db.meta('ranked') or [])
        if self.layout:
            self.apply_layout()
        # Home's rows as last published: drawn at once, before any lookup.
        self.home_cards = home_cards.without_broken_files(self.db.meta('home_cards') or {})
        home = xbmcgui.Window(10000)
        for key, value in self.home_cards.items():
            home.setProperty(key, value)
        kodi.log('Started with %d saved titles and %s saved layout' % (loaded, 'a' if self.layout else 'no'))
        if self.store.signed_in:
            self.enqueue('layout')
            if self.db.meta('first_sync_done'):
                self.next_sync = time.time() + STARTUP_QUIET

    def details_path(self):
        return os.path.join(kodi.profile_dir(), 'details.json')

    def save_details(self):
        try:
            self.details.save(self.details_path())
        except (IOError, OSError) as error:
            kodi.log_warning('Could not save the library details: %s' % error)

    def start_listener(self):
        if self.listener is None or not self.listener.is_alive():
            self.listener = EventListener(self.client, self.on_event, self.monitor.abortRequested, log=kodi.log)
            self.listener.start()

    def stop_listener(self):
        if self.listener:
            self.listener.close()
            self.listener = None

    def enqueue(self, task):
        """Queue a task, unless the same one is already waiting: while a
        long task runs (a 150 s resync, or anything held for a film) the
        progress checks and row refreshes queued meanwhile ran one after
        another, each asking Silo the same again."""
        with self.queued_lock:
            if task in self.queued:
                return
            self.queued.add(task)
        self.tasks.put((0 if kind_of(task) in URGENT_TASKS else 1, next(self.task_number), task))

    def work(self):
        """One worker, so Kodi database writes never overlap. A failure past a
        task's own handling (in a handler, or the art and library refresh after
        a task) is logged and the worker goes on: one that died left every later
        task queued, and nothing synced or published until Kodi restarted."""
        while True:
            try:
                return self._work()
            except Exception:
                kodi.log_error('Worker: %s' % traceback.format_exc())
                if self.monitor.abortRequested():
                    return

    def _work(self):
        while True:
            task = self.tasks.get()[2]
            with self.queued_lock:
                self.queued.discard(task)  # running: the same task may queue again
            if task is None or self.monitor.abortRequested():
                return
            try:
                self.do(task)
            except Stopped:
                return
            except SignedOut:
                self.signed_out()
            except Exception as error:
                if self.monitor.abortRequested():
                    # Kodi is stopping the service: a task still running
                    # after WORKER_STOP_WAIT has the database closed under it.
                    # Not a failed sync: it runs again at the next start.
                    kodi.log('Task %s ended by the service stopping: %s' % (task, described(error)))
                    return
                if isinstance(error, (ApiError, requests.RequestException)):
                    kodi.log_warning('Task %s failed: %s' % (task, described(error)))
                else:
                    kodi.log_error('Task %s crashed: %s' % (task, error))
                self.sync_failed(task, error)
            if kind_of(task) in ('sync', 'fullsync', 'library'):
                release_memory()
            if self.tasks.empty() and self.syncer.art_changed:
                # Silo has a new image (a custom episode still): Kodi would
                # keep showing its cached one under the same local address.
                changed, self.syncer.art_changed = self.syncer.art_changed, set()
                kodi.log('Art: %d images changed, %d dropped from Kodi\'s cache'
                         % (len(changed), kodi.forget_textures(changed)))
                self.pictures.look_again()
            if self.tasks.empty() and self.syncer.changed:
                structural = self.syncer.added_or_removed
                if structural:
                    self.pictures.look_again()  # a new title's, before it's first shown
                if self.syncer.rewrote:
                    self.details.clear()
                else:
                    for title in self.syncer.touched:  # (kind, kodi id[, an episode's show's])
                        self.details.forget(*title)
                self.syncer.changed = self.syncer.added_or_removed = self.syncer.rewrote = False
                self.syncer.touched = set()
                updated = kodi.refresh_library_views(update_library=structural)
                self.library_update_pending = self.library_update_pending or not updated

    def do(self, task):
        if not self.store.signed_in:
            return
        kind = kind_of(task)
        if kind in ('sync', 'fullsync', 'library') and self.playing():
            # A big sync during playback can starve a small device of memory
            # (Android killed Kodi mid-film on a 2 GB SHIELD). Wait until it stops.
            if task not in self.deferred:
                self.deferred.append(task)
            return
        if kind in READS_STATES:
            self.marks.send()
        if kind in ('sync', 'fullsync'):
            if kind == 'fullsync':
                self.db.forget_fingerprints()
                self.drop_cached_art('Full resync')
            self.run_sync(show=kind == 'fullsync')
        elif kind == 'progress':
            self.poll_progress()
        elif kind == 'layout':
            failed = self.layout_failed
            self.publish_layout_safely()
            if failed and not self.layout_failed and not self.db.meta('first_sync_done'):
                self.next_sync = 0  # the first sync failed with it: now, not at the next interval
            self.publish_home_cards()
        elif kind == 'homecards':
            self.publish_home_cards()
        elif kind == 'recheck':
            started = time.time()
            if self.details.recheck(lambda: not self.playing() and not self.monitor.abortRequested()):
                kodi.set_property('library_updated', str(int(time.time())))
            if self.playing():
                self.next_recheck = time.time() + STARTUP_QUIET  # interrupted: again after playback
            kodi.log('Checked the saved library details in %.0f s' % (time.time() - started))
        elif kind == 'item':
            self.syncer.resync_item(task[1], task[2], self.excluded())
        elif kind == 'library':
            library = self.syncer.library_by_id(task[1], self.excluded())
            if library:
                self.syncer.sync_library(library)
        elif kind == 'state':
            self.syncer.refresh_state(task[1])
        elif kind == 'boxsets':
            self.syncer.mark_box_sets([task[1]])
        elif kind == 'dropart':
            self.drop_cached_art('New picture sizes')
        elif kind == 'reset':
            for library_id in self.db.libraries():
                self.syncer.remove_library(library_id)
            self.db.clear()
            self.drop_cached_art('Reset')
            self.enqueue('sync')  # added back at once, as a first sync (with its progress)

    def art_prefix(self):
        return mapping.art_prefix(self.port)

    def drop_cached_art(self, why):
        """Every Silo image out of Kodi's texture cache: the library is
        rewritten under the same local addresses, so an image cached broken
        would otherwise stay."""
        kodi.log('%s: %d of Silo\'s images dropped from Kodi\'s cache'
                 % (why, kodi.forget_textures_under(self.art_prefix())))
        self.pictures.look_again()

    def watch_trailers(self):
        """A trailer from a Silo-style skin's info page (silokodi.trailer_playing)
        that never starts (the YouTube add-on found none, or can't play it
        here) sends no stop. Once Kodi's busy spinner has gone with no video,
        or after TRAILER_START_MAX, go back to the page. (Back from a trailer
        that plays is the skin's: the window it returns to stops it.)"""
        started = busy_seen = False
        quiet_since = waiting_since = None
        while not self.monitor.waitForAbort(0.25):
            if not kodi.get_property('trailer_playing'):
                started = busy_seen = False
                quiet_since = waiting_since = None
                continue
            if started or self.player.isPlaying():
                started = True  # stopping it reopens the page (Player._ended)
                continue
            now = time.time()
            if waiting_since is None:
                waiting_since = now
            if xbmc.getCondVisibility('Window.IsActive(busydialog) | Window.IsActive(busydialognocancel)'):
                busy_seen, quiet_since = True, None
                continue
            if busy_seen and quiet_since is None:
                quiet_since = now
            if (busy_seen and now - quiet_since > TRAILER_QUIET) or now - waiting_since > TRAILER_START_MAX:
                started = True  # handled: wait for the page to clear the flag
                self.back_from_trailer()

    def back_from_trailer(self):
        """The trailer didn't play: reopen the page, which takes the skin's
        cover down as it opens (so the window under it never shows); if it
        doesn't open, the cover comes down anyway after TRAILER_COVER_MAX."""
        trailer_from = kodi.get_property('trailer_return')
        if trailer_from:
            kodi.clear_property('trailer_return')
            reopen_after_trailer(trailer_from)
        self.later(TRAILER_COVER_MAX, kodi.clear_property, 'trailer_playing')

    def wait_while_playing(self):
        """Pause a running sync while a video plays (it resumes afterwards)."""
        paused = False
        while self.playing() and not self.monitor.abortRequested():
            if not paused:
                kodi.log('Sync paused while a video plays')
                paused = True
            self.monitor.waitForAbort(5)
        if paused:
            kodi.log('Sync resumed')

    def playing(self):
        try:
            return self.player.isPlayingVideo()
        except RuntimeError:
            return False

    def excluded(self):
        return [value for value in (kodi.setting('excluded_libraries') or '').split(',') if value]

    def run_sync(self, show=False):
        # Until one sync has finished, keep showing progress, even across
        # restarts; and for a full resync someone asked for.
        first = not self.db.meta('first_sync_done')
        show = show or first or kodi.setting_bool('show_sync_progress')
        if show:
            self.progress_dialog = xbmcgui.DialogProgressBG()
            self.progress_dialog.create('KodiConnectForSilo', kodi.string(30140))
        started = time.time()
        # The skin's rows first: they only need Silo, not the sync.
        self.publish_layout_safely()
        try:
            self.syncer.sync_collections = kodi.setting_bool('sync_collections')
            self.syncer.sync(self.excluded())
        finally:
            if self.progress_dialog:
                self.progress_dialog.close()
                self.progress_dialog = None
        self.db.set_meta('history_since', self.syncer.sync_history(self.db.meta('history_since')))
        self.publish_layout_safely()
        self.home_cards_soon()  # the cards for the layout's rows, once (not after each layout)
        self.publish_library_facts()
        kodi.log('Sync finished in %.0f s' % (time.time() - started))
        if first:
            self.db.set_meta('first_sync_done', True)
            kodi.notify(kodi.string(30141))
        if self.db.meta('sync_failures'):
            self.db.set_meta('sync_failures', None)

    def sync_failed(self, task, error):
        """Syncs that keep failing only show in Kodi's log, and the library
        quietly goes out of date: say so (see sync_failure_notice)."""
        if kind_of(task) not in ('sync', 'fullsync'):
            return
        self.next_sync = min(self.next_sync, time.time() + sync_every())  # not in LIVE_SYNC
        state, notify = sync_failure_notice(self.db.meta('sync_failures'), error, time.time())
        self.db.set_meta('sync_failures', state)
        if notify:
            kodi.notify(kodi.string(30218) % errors.plain(error)[:80], time=15000)

    def publish_library_facts(self):
        """A Silo-style skin's facts line: what the library holds."""
        counts = self.db.counts()
        xbmcgui.Window(10000).setProperty('silo.library.facts', library_facts(counts))
        self.db.set_meta('library_facts', library_facts(counts))

    def sync_progress(self, percent, message):
        if self.progress_dialog:
            self.progress_dialog.update(percent, 'KodiConnectForSilo', message)

    def poll_progress(self):
        """Resume points set by other Silo apps, newest first, since the last check."""
        since = self.db.meta('progress_since')
        newest, entries = None, []
        for entry in self.client.progress():
            stamp = entry.get('updated_at') or ''
            if since and stamp <= since:
                break
            newest = newest or stamp
            entries.append(entry)
            if not since and len(entries) >= 200:
                break  # first run: the full sync already wrote current state
        if since:
            if not self.db.meta('second_viewings'):
                # Places in titles watched before weren't kept in Kodi until now: Silo's, once.
                changed = set(entry.get('media_item_id') for entry in entries)
                entries += [entry for entry in self.client.progress(status='in_progress')
                            if entry.get('completed') and entry.get('media_item_id') not in changed]
            self.syncer.apply_progress(entries)
        self.db.set_meta('second_viewings', True)
        if newest:
            self.db.set_meta('progress_since', newest)
        if self.db.meta('history_since'):
            self.db.set_meta('history_since', self.syncer.sync_history(self.db.meta('history_since')))

    def signed_out(self):
        if not self.signed_out_notice:
            self.signed_out_notice = True
            kodi.notify(kodi.string(30122))
        self.store.update(access_token=None, refresh_token=None)

    # ----- realtime events -----

    def on_event(self, channel, event, data):
        # Changes are held until Silo goes quiet: a scan sends many events, and
        # Silo publishes each library change twice (this name and the legacy
        # "library.changed", which is ignored).
        if channel == 'catalog' and event == 'catalog.item.changed' and data.get('content_id'):
            self.item_events.add(('item', data['content_id'], data.get('library_id')))
        elif channel == 'catalog' and event == 'catalog.library.changed':
            if data.get('library_id'):
                self.library_events.add(('library', str(data['library_id'])))
        elif channel == 'user_state' and event == 'user_state.changed':
            if data.get('profile_id') and data['profile_id'] != self.store.get('profile_id'):
                return
            self.personal_events.add('personal')
            content_id = data.get('content_id') or data.get('series_id')
            # Not the playing title's: Silo sends its change with each progress
            # report, and each asked Silo for the title and wrote its resume
            # point to Kodi's database mid-film. Kodi writes its own as it
            # stops, and Silo's change after the stop comes through.
            playing = getattr(getattr(self, 'playback', None), 'active', None)
            if content_id and content_id != getattr(playing, 'content_id', None):
                self.enqueue(('state', content_id))
        elif channel == 'notifications' and event == 'notification.created':
            self.show_notice(data)

    def show_notice(self, data):
        """A Silo notification as a Kodi notice (notices.py), with the title's poster."""
        if not kodi.setting_bool('silo_notices'):
            return
        if data.get('profile_id') and data['profile_id'] != self.store.get('profile_id'):
            return
        if data.get('read_at') or data.get('id') in self.notices_shown:
            return
        shown = notices.text(data)
        if not shown:
            return
        self.notices_shown.add(data.get('id'))
        content_id = notices.picture_id(data)
        icon = mapping.art_url(self.port, content_id, 'poster') if content_id else kodi.addon().getAddonInfo('icon')
        xbmcgui.Dialog().notification(shown[0], shown[1], icon, notices.SHOW_FOR)
        kodi.log('Silo notice: %s (%s)' % (shown[0], data.get('type')))

    # ----- Up Next -----

    def tell_upnext(self, session):
        """For a Silo episode, send Up Next the episode, the next one, when the
        credits start and the intro and recap ranges to offer skipping. For a
        film in a set, the film and when its credits start."""
        row = self.db.get(session.content_id)
        if not row or row['kind'] not in ('episode', 'movie'):
            return
        try:
            if row['kind'] == 'movie':
                film = (kodi.jsonrpc('VideoLibrary.GetMovieDetails', movieid=row['kodi_id'],
                                     properties=upnext.MOVIE_PROPERTIES) or {}).get('moviedetails')
                data = upnext.film_payload(film or {}, session.markers, session.origin)
                if data:
                    kodi.jsonrpc('JSONRPC.NotifyAll', sender=upnext.SENDER, message='upnext_data',
                                 data=upnext.encode(data))
                    kodi.log('Told Up Next about %s (a film in a set, credits at %s s)'
                             % (session.content_id, data['notification_offset']))
                return
            current = (kodi.jsonrpc('VideoLibrary.GetEpisodeDetails', episodeid=row['kodi_id'],
                                    properties=upnext.EPISODE_PROPERTIES) or {}).get('episodedetails')
            if not current:
                return
            episodes = (kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=current['tvshowid'],
                                     properties=upnext.EPISODE_PROPERTIES) or {}).get('episodes') or []
            following = upnext.next_episode(episodes, current)
            for field, value in upnext.player_episodes(current, following, episodes).items():
                kodi.set_property('playing.' + field, value)
            data = upnext.payload(current, following, session.markers, session.origin)
            if not following and not data.get('skip_segments'):
                return  # the last episode, with nothing to skip: nothing to offer
            kodi.jsonrpc('JSONRPC.NotifyAll', sender=upnext.SENDER, message='upnext_data', data=upnext.encode(data))
            kodi.log('Told Up Next about %s (credits at %s s, %d skippable ranges)'
                     % (session.content_id, data.get('notification_offset'), len(data.get('skip_segments') or [])))
        except Exception as error:  # Up Next is a nicety; never break playback for it
            kodi.log_warning('Could not tell Up Next about %s: %s' % (session.content_id, error))

    # ----- Kodi -> Silo -----

    def kodi_updated(self, data):
        """The viewer marked something watched or unwatched in Kodi."""
        item = data.get('item') or {}
        if 'playcount' not in data or item.get('type') not in ('movie', 'episode'):
            return
        row = self.db.by_kodi(item['type'], item.get('id'))
        if not row:
            return
        if item['type'] == 'movie':
            self.enqueue(('boxsets', item['id']))  # another of its box set's may stand for it in Unwatched
        content_id = row['content_id']
        watched = int(data['playcount'] or 0) > 0
        # Kodi marks a title it has just played watched itself; it never marks
        # one unwatched, so that is always the viewer (and must reach Silo).
        state = '1' if watched else '0'
        if watched and time.time() - self.recently_played.get(content_id, 0) < ECHO_WINDOW:
            self.marks.same(content_id, state)
        elif row['state'] == state:
            self.marks.same(content_id, state)  # Kodi is only repeating what we wrote
        else:
            self.marks.mark(content_id, state)

    # ----- relay callbacks -----

    def playback_settings(self):
        return {'max_resolution': kodi.setting('max_resolution') or '1080p',
                'dynamic_range': kodi.setting('dynamic_range') or 'sdr',
                'resume_back': kodi.setting_int('resume_back'),
                'quality': 'auto',
                'direct_paths': kodi.setting_bool('direct_paths'),
                'direct_folders': direct_folders()}

    def playback_notice(self, why):
        """Why a title streams although direct paths are on (PlaybackManager:
        once a run)."""
        if why == NO_FILE_PATH:
            kodi.notify(kodi.string(30333))

    def restart_playback(self, content_id, position):
        """Silo ended the session while it was paused too long (it keeps the
        place): play the title again from there (PlaybackManager.on_tick)."""
        kodi.notify(kodi.string(30260))
        url = '%s?%s' % (mapping.PLUGIN_ROOT, urlencode({'mode': 'play', 'id': content_id}))
        try:
            kodi.jsonrpc('Player.Open', item={'file': url})
        except Exception as error:  # Kodi keeps what it buffered; nothing more to do
            kodi.log_warning('Could not play %s again after the long pause: %s' % (content_id, error))

    def play(self, query):
        if not self.store.signed_in:
            return {'error': kodi.string(30123)}
        try:
            return self.playback.start(query.get('id'), query.get('resume') == '1')
        except PlaybackError as error:
            return {'error': str(error)}
        except SignedOut:
            self.signed_out()
            return {'error': kodi.string(30122)}
        except (ApiError, requests.RequestException) as error:
            kodi.log_warning('Playback start failed: %s' % described(error))
            return {'error': kodi.string(30124)}

    def command(self, name, query):
        return commands.handle(self, name, query)

    def offer_theme(self, item):
        """A show's page, or one of its episodes', is opening: the show's
        theme, Silo's own (a theme.mp3 beside the media)."""
        if item.get('type') == 'series':
            series_id, show, rail = item['content_id'], item.get('title') or '', theme.SHOW_RAIL
        elif item.get('type') == 'episode' and item.get('series_id'):
            series_id, show, rail = item['series_id'], item.get('series_title') or '', theme.EPISODE_RAIL
        else:
            return

        def download():
            series = item if item.get('type') == 'series' else self.client.item(series_id)
            themes = series.get('themes') or {}
            own = (themes.get('items') or [None])[0]
            return self.client.theme_audio(themes.get('owner_id') or series_id, own['id']) if own else None
        self.theme.offer(series_id, download, show, rail)

    def coming_soon(self, days=COMING_DAYS, today=None):
        """Coming Soon, as Apple TV's Upcoming: for each show in the library
        you've started, its next episode airing from today on (Silo's
        calendar), soonest first, as a show card with that date and episode."""
        today = today or datetime.date.today()
        end = today + datetime.timedelta(days=days - 1)
        seen, items = set(), []
        for day in self.client.calendar(today.isoformat(), end.isoformat()):
            for event in day.get('items') or []:
                series_id = event.get('series_id')
                if not series_id or series_id in seen or event.get('watched'):
                    continue
                row = self.db.get(series_id)
                if not row or row.get('kind') != 'tvshow' or not row.get('kodi_id'):
                    continue
                cached = self.details.get('tvshow', row['kodi_id'])
                if not cached or not (cached['details'].get('watchedepisodes') or 0):
                    continue
                seen.add(series_id)
                items.append({'type': 'tvshow', 'kodi_id': row['kodi_id'],
                              'caption': mapping.coming_caption(event.get('local_air_date') or day.get('date') or '',
                                                                event.get('season_number'), event.get('episode_number'),
                                                                today)})
        return items

    def dismiss(self, kind, dbid):
        """Remove a library title's card from Silo's Continue Watching / Next
        Up, as Silo's apps do: a part-watched card by its progress stamp,
        an unstarted next episode by its series. Home's rows then refresh. One
        Silo's rows no longer have (removed in another app) only leaves Kodi's."""
        row = self.db.by_kodi(kind, int(dbid)) if dbid.isdigit() else None
        if not row:
            return {'error': 'Not a Silo title'}
        for section in self.home_sections():
            if section['type'] not in NEXT_EPISODE_SECTIONS:
                continue
            page = self.client.get('/home/sections/%s/items' % section['id'])
            for card in page.get('items') or []:
                if row['content_id'] not in (card.get('content_id'), card.get('play_content_id')):
                    continue
                if card.get('progress_updated_at'):
                    surface, body = 'continue_watching', {'progress_updated_at': card['progress_updated_at']}
                else:
                    surface, body = 'next_up', {'series_id': card.get('series_id') or card['content_id']}
                self.client.dismiss_home_item(surface, card['content_id'], body)
                return self.dismissed(kind, dbid, card['content_id'])
        return self.dismissed(kind, dbid, row['content_id'])

    def dismissed(self, kind, dbid, content_id):
        self.enqueue('homecards')
        recents.hide(kind, dbid)  # Recents' Pick Up Where You Left Off too
        self.recents_due = True
        return {'dismissed': content_id}

    def note_watching(self, section, page, items, asked):
        """Keep what Silo's Continue Watching holds, for Recents to leave out
        what was removed from it elsewhere (recents.still_watching): each such
        row of the profile's home, as asked for at asked."""
        row = next((r for r in self.home_rows if str(r.get('id')) == str(section)), None) or {}
        if (page.get('section_type') or row.get('section_type')) != 'continue_watching':
            return
        titles = {(item['type'], item['kodi_id']) for item in items}
        # The part-watched ones, newest first, are what the row's limit counts.
        started = sum(1 for card in page.get('items') or [] if card.get('progress_updated_at'))
        before = self.watching.get(str(section))
        self.watching[str(section)] = {'asked': asked, 'titles': titles,
                                       'full': started >= (row.get('item_limit') or 20)}
        if not before or before['titles'] != titles:
            self.recents_due = True

    def watching_now(self):
        """note_watching's rows as one, for recents.still_watching; None without any."""
        shown = {str(row.get('id')) for row in self.home_rows}
        rows = [row for section, row in list(self.watching.items()) if section in shown]
        return {'asked': min(row['asked'] for row in rows), 'titles': set().union(*(row['titles'] for row in rows)),
                'full': any(row['full'] for row in rows)} if rows else None

    def home_sections(self):
        """The profile's Silo home rows, in Silo's order."""
        sections = self.client.get('/home/sections').get('sections') or []
        return [{'id': section['id'], 'title': section.get('title') or section['id'],
                 'type': section.get('section_type') or ''} for section in sections if section.get('id')]

    def row_title(self, section, library_id=None):
        """A home row's title in Silo, from the rows last published (no extra
        request: skins load many widgets at once); '' when not known."""
        if library_id:
            return ''
        return next((row.get('title') or '' for row in self.home_rows
                     if str(row.get('id')) == str(section) or row.get('section_type') == section), '')

    def library_collections(self, library_ids):
        """The Collections tabs of the given libraries (comma-separated ids), as
        cards that each know their library."""
        cards = []
        for library_id in [i for i in library_ids.split(',') if i.strip()]:
            for card in collection_cards(self.client.get('/library/%s/collections' % library_id)):
                card['library'] = library_id
                # Silo signs the poster link but gives it relative to the server.
                if card['poster'].startswith('/'):
                    card['poster'] = self.client.server_url.rstrip('/') + card['poster']
                card['fan'], card['backdrop'], card['hero'] = self.collection_fan(library_id, card['id'])
                cards.append(card)
        return cards

    def collection_fan(self, library_id, collection_id):
        """A collection's first three posters, for a Silo-style skin's fanned
        collection card, and its first title's backdrop (about 10 ms a
        collection): Silo's signed link, and the relay's lasting one for the
        collection page's hero, whose folder link Kodi may keep for days (a
        collection added to Home)."""
        server = self.client.server_url.rstrip('/')
        try:
            items = list(itertools.islice(self.collection_titles(library_id, collection_id, limit=3), 3))
        except (ApiError, requests.RequestException):
            return [], '', ''
        absolute = lambda url: server + url if url.startswith('/') else url
        posters = [absolute(url) for url in (item.get('poster_url') or '' for item in items) if url]
        first = next((item for item in items if item.get('backdrop_url')), None)
        if not first:
            return posters, '', ''
        return posters, absolute(first['backdrop_url']), mapping.art_url(self.port, first['content_id'], 'fanart')

    def also_in(self, content_id):
        """The library collections a film or series is in, for its info page's
        Also in row; [] when Silo doesn't list them (an older server: 404)."""
        if not content_id:
            return []
        try:
            answer = self.client.get('/catalog/items/%s/collections' % content_id, **self.client.art_query())
        except ApiError as error:
            if error.status == 404:
                return []
            raise
        return also_in_cards(answer, self.client.server_url)

    def collection_titles(self, library_id, collection_id, **params):
        """A collection's titles in Silo's order. A personal collection is on a
        library's Collections tab, but its titles are only in the catalog (404)."""
        try:
            yield from self.client.pages('/library/%s/collections/%s/items' % (library_id, collection_id), **params)
        except ApiError as error:
            if error.status != 404:
                raise
            yield from self.client.pages('/catalog', source='user_collection', collection_id=collection_id, **params)

    def collection_items(self, library_id, collection_id):
        """A library collection's titles as Kodi library ids, in Silo's order."""
        items = list(itertools.islice(self.collection_titles(library_id, collection_id), COLLECTION_LIMIT))
        return home_row_items({'items': items}, 'collection', self.db)

    def person(self, content_id, name):
        """A person page's facts (mapping.person_facts) for a title's cast
        member: Silo's id from the title's cast, else a search by name."""
        person_id = mapping.person_id_in(self.client.item(content_id), name) if content_id else None
        if not person_id and name:
            found = self.client.get('/catalog/people', q=name, limit=1).get('items') or []
            person_id = found[0].get('id') if found else None
        if not person_id:
            return {'error': 'not found'}
        person = self.client.get('/catalog/people/%s' % person_id)
        facts = mapping.person_facts(person)
        photo = person.get('photo_url') or ''
        # Silo signs the photo link but gives it relative to the server.
        facts.update(id=str(person_id), tmdb=str(person.get('tmdb_id') or ''), photo=self.client.server_url.rstrip('/') + photo if photo.startswith('/') else photo)
        return facts

    def person_items(self, person_id, kind=None):
        """A person's titles in the library, newest first as Silo's Apple TV
        app lists them: films, series (kind movie or series) or both."""
        items = []
        for item in self.client.pages('/catalog', source='person', person_id=person_id, sort='-release_date',
                                      type=kind if kind in ('movie', 'series') else 'video', skip_total='true'):
            items.append(item)
            if len(items) >= COLLECTION_LIMIT:
                break
        return home_row_items({'items': items}, 'person', self.db)

    def personal_items(self, path):
        """The profile's watchlist, favourites or history (newest first) as
        Kodi library ids; a history title watched twice is listed once."""
        items, seen = [], set()
        for item in home_row_items({'items': self.personal.cards(path)}, 'personal', self.db):
            if (item['type'], item['kodi_id']) not in seen:
                seen.add((item['type'], item['kodi_id']))
                items.append(item)
        return items

    def widget_items(self, section, library_id=None):
        """One Silo row (a home row, or a library's own) as Kodi library ids, in Silo's order."""
        started = time.time()
        try:
            return self._widget_items(section, library_id)
        finally:
            self.row_timing.silo = time.time() - started

    def _widget_items(self, section, library_id=None):
        asked = time.time()
        taste = str(section).startswith(TASTE)
        if taste:
            page = self.client.taste(section.split(':')[1])
        elif library_id:
            page = self.client.get('/library/%s/sections/%s/items' % (library_id, section))
        else:
            if not str(section).isdigit():
                # A row named by its type (the menu's Continue Watching, older
                # widget paths): Silo's home rows are addressed by id now.
                section = next((row['id'] for row in self.home_sections() if row['type'] == section), None)
                if not section:
                    return []
            page = self.client.get('/home/sections/%s/items' % section)
        # A row's title can change with what's watched ("Because You Watched ..."),
        # and Silo sends the current one with its items.
        if page.get('title'):
            self.row_titles[(library_id or None, str(section))] = page['title']
        if taste:
            return taste_items(page, section, self.db)
        items = home_row_items(page, section, self.db)
        if not library_id:
            self.note_watching(section, page, items, asked)
        return items

    def with_details(self, items):
        """Row items with their cached library details, so the plugin needn't
        look them up. A title not cached is asked of Kodi (JSON-RPC), one at a
        time: on a huge library mid-sync that can be most of a row; the count
        and time are kept for the row's log line (row_timing)."""
        started, missed = time.time(), 0
        for item in items:
            if not self.details.cached(item['type'], item['kodi_id']):
                missed += 1
            item['cached'] = self.details.get(item['type'], item['kodi_id'])
        self.row_timing.details = (time.time() - started, missed)
        return items

    def publish_signed_in(self):
        """silokodi.signed_in for a Silo-style skin, so it can tell "still
        starting" (no property yet) from "signed out"."""
        state = 'true' if self.store.signed_in else 'false'
        if state != self.published_signed_in:
            kodi.set_property('signed_in', state)
            self.published_signed_in = state
        if state == 'false' and self.has_rows() and not self.forgetting:
            self.forgetting = True
            kodi.background('forget-home', self.forget_home)  # it waits for a publish in progress

    def has_rows(self):
        """Whether a skin has Silo's Home rows (the TV page's and Recents' aren't Silo's)."""
        return bool((self.layout or {}).get('silo.home.count'))

    def forget_home(self):
        """Signed out: Silo's rows and the profile's name and picture go, here and
        in what's saved for the next start, so a skin says to sign in rather than
        showing rows that no longer play or change. The TV page's and Recents' stay."""
        self.page_sources, self.home_rows = {}, []  # no publish of theirs from here
        self.forget_rows()
        home = xbmcgui.Window(10000)
        with self.cards_lock:
            # A start not signed in has shown nothing yet: what's saved is what goes.
            cards = self.home_cards or self.db.meta('home_cards') or {}
            stay = {key: value for key, value in cards.items() if key.startswith(OWN_PAGES)}
            for key in set(cards) - set(stay):
                home.clearProperty(key)
            self.home_cards = stay
            self.db.set_meta('home_cards', stay)
        layout = self.layout or self.db.meta('layout') or {}
        stay = {key: value for key, value in layout.items() if key.startswith(OWN_PAGES)}
        with self.layout_lock:
            for key in set(layout) - set(stay):
                home.clearProperty(key)
                (self.layout_shown or {}).pop(key, None)
            self.layout = stay
        self.db.set_meta('layout', stay)
        for name in ('profile_name', 'profile_initial', 'avatar', 'server'):
            home.clearProperty('silo.' + name)
        kodi.set_property('home.problem', '')
        self.next_layout, self.forgetting = 0, False
        kodi.log('Not signed in: Silo\'s rows taken off Home')

    def publish_layout_safely(self):
        try:
            self.publish_layout()
            self.layout_failed, self.next_layout = False, 0
            kodi.set_property('home.problem', '')
        except SignedOut:
            raise  # the worker says so (signed_out)
        except (ApiError, requests.RequestException) as error:
            kodi.log_warning('Could not read Silo\'s home layout: %s' % described(error))
            self.layout_failed = True
            if not self.has_rows():
                # A skin has nothing to show: it says why, and Silo is asked again soon.
                kodi.set_property('home.problem', errors.plain(error))
                self.next_layout = time.time() + LAYOUT_RETRY
        try:
            self.publish_avatar()
        except (ApiError, requests.RequestException, IOError) as error:
            kodi.log_warning('Could not read the profile\'s avatar: %s' % described(error))

    def publish_avatar(self):
        """The profile's name, initial and picture for a Silo-style skin's menu
        bar (Home window silo.profile_name, silo.profile_initial, silo.avatar).
        The picture is saved in the add-on's folder: Silo's link to an uploaded
        one expires within the hour. Without one the skin draws the initial."""
        profile_id = self.store.get('profile_id')
        profile = next((p for p in self.client.profiles() if p.get('id') == profile_id), {})
        name = profile.get('name') or self.store.get('profile_name') or ''
        home = xbmcgui.Window(10000)
        home.setProperty('silo.profile_name', name)
        home.setProperty('silo.profile_initial', name[:1].upper())
        # The server's host, for the avatar card's header (as Silo's apps).
        home.setProperty('silo.server', (self.client.server_url or '').split('://', 1)[-1].rstrip('/'))
        url = profile.get('avatar_url') or ''
        home.setProperty('silo.avatar', self.save_avatar(url, profile.get('avatar') or url) if url else '')

    def save_avatar(self, url, ref):
        """A local copy of the avatar at url, named after its stored ref so it is
        fetched again only when the profile's picture changes; '' when the
        picture isn't a format Kodi draws."""
        folder = kodi.profile_dir()
        stem = 'avatar-%s' % hashlib.sha1(ref.encode('utf-8')).hexdigest()[:12]
        for name in os.listdir(folder):
            if os.path.splitext(name)[0] == stem and fileio.has_content(os.path.join(folder, name)):
                return os.path.join(folder, name)
        server = self.client.server_url.rstrip('/')
        # Silo links DiceBear pictures as SVG, which Kodi can't draw; DiceBear
        # serves the same picture as PNG (Silo's Android app asks for that too).
        if url.startswith(DICEBEAR) and '/svg?' in url:
            url = url.replace('/svg?', '/png?', 1).replace('size=128', 'size=256')
        if url.startswith('/'):
            url = server + url
        # The sign-in token goes to the Silo server only, never to an image host.
        headers = self.client.auth_headers(profile=False) if url.startswith(server + '/') else {}
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        extension = AVATAR_TYPES.get(response.headers.get('Content-Type', '').split(';')[0].strip().lower())
        if not extension:
            return ''
        for name in os.listdir(folder):
            if name.startswith('avatar-'):
                os.remove(os.path.join(folder, name))
        path = os.path.join(folder, stem + extension)
        fileio.write_atomic(path, response.content)
        return path

    def publish_layout(self):
        """Tell a Silo-style skin which pages and rows to show (Home window
        properties silo.*), following the profile's Silo home and libraries."""
        home = self.client.get('/home/sections').get('sections') or []
        self.home_rows = home
        # The profile's own libraries: a household profile can't list them all.
        libraries = self.syncer.libraries(self.excluded(), primary=False)
        library_sections = {}
        for library in libraries:
            try:
                library_sections[str(library['id'])] = without_continue_watching(
                    self.client.get('/library/%s/sections' % library['id']).get('sections') or [], home)
            except ApiError as error:
                kodi.log_warning('No rows for library %s: %s' % (library.get('name'), error))
        request_rows = self.request_rows()
        self.ranked = home_cards.ranked_rows(kodi.setting('top10_rows') or '', home)
        tastes = self.read_tastes()
        self.layout = skin_layout(home, libraries, library_sections, request_rows, self.ranked, tastes)
        # Where each page's rows come from, in the layout's order, for its cards.
        self.page_sources = {'home': [(section['id'], None) for section in home if section.get('id')],
                             'requests': [(row[0], None) for row in request_rows or []]}
        for page in LIBRARY_PAGES:
            self.page_sources[page] = [(section['id'], str(library['id'])) for section, library
                                       in page_sections(page, libraries, library_sections, tastes)]
        self.apply_layout()
        self.db.set_meta('layout', self.layout)
        self.db.set_meta('ranked', sorted(self.ranked))
        # The cards for this layout's rows are the caller's: the layout task
        # publishes them at once, a sync once it's done (run_sync).

    def read_tastes(self):
        """The profile's tastes for Movies' and Shows' "Because you enjoy ..."
        rows (page_sections); none with TASTE_SETTING off. One failed answer
        doesn't take the rows away: the last ones stand."""
        self.taste_rows_on = kodi.setting_bool(TASTE_SETTING)
        if not self.taste_rows_on:
            self.tastes = []
            return self.tastes
        try:
            self.tastes = taste_counts(self.client.tastes(), self.db)
        except SignedOut:
            raise
        except (ApiError, requests.RequestException) as error:
            kodi.log_warning('Could not read Silo\'s "Because you enjoy" rows: %s' % described(error))
        return self.tastes

    def note_taste_setting(self):
        """TASTE_SETTING switched: Movies and Shows get or lose the rows now, not at the next sync."""
        if self.taste_rows_on is not None and self.store.signed_in \
                and kodi.setting_bool(TASTE_SETTING) != self.taste_rows_on:
            self.enqueue('layout')

    def apply_layout(self, page=None):
        """Set the layout's Home window properties: all of them, or (page) only
        that page's row paths. A row's path under its style is held back until
        its page has been viewed, so Kodi doesn't load the rows of pages the
        viewer hasn't opened (each row costs about a second on a SHIELD)."""
        self.refresh_token = kodi.get_property('library_updated')
        if self.refresh_token != self.native_token:
            # The library changed: each Kodi row is asked again (native_has_items).
            self.native_counts.clear()
            self.native_token = self.refresh_token
        values = {}
        for key, value in self.layout.items():
            row_page = page_of(key)
            if page is not None and row_page != page:
                continue
            if row_page is not None:
                # A row's path is empty until its page is viewed, so Kodi
                # waits instead of failing (a list that failed to load never
                # retries), and carries the refresh token so rows reload when
                # KodiConnectForSilo writes the library.
                value = '%s&refresh=%s' % (value, self.refresh_token) \
                    if value and row_page in self.viewed_pages else ''
            if value.startswith('videodb://') and not self.native_has_items(value.split('&refresh=')[0]):
                # An empty Kodi library row (Continue Watching with nothing
                # part-watched) has no path, so the skin hides it at once
                # rather than showing its title while the page loads.
                value = ''
            values[key] = value
        self.show_layout(values)
        # A skin hides empty rows, and Kodi never loads a hidden list whose path
        # changed: silo.<page>.loading keeps a page's rows shown while they load.
        home = xbmcgui.Window(10000)
        for viewed in ([page] if page is not None else list(self.viewed_pages)):
            home.setProperty('silo.%s.loading' % viewed, '1')
            self.loading_until[viewed] = time.time() + PAGE_LOADING

    def show_layout(self, values):
        """Set the layout's properties whose value isn't the one last set: the
        layout is about a thousand values, each set takes Kodi's GUI lock, and
        a library change or a sync's layout changes a few dozen at most."""
        home = xbmcgui.Window(10000)
        with self.layout_lock:
            if self.layout_shown is None:
                self.layout_shown = {}
            for key, value in values.items():
                if self.layout_shown.get(key) != value:
                    home.setProperty(key, value)
                    self.layout_shown[key] = value

    def native_has_items(self, path):
        """Whether a Kodi library row's path lists anything; asked once per
        path until the library changes (apply_layout forgets the answers)."""
        if path not in self.native_counts:
            try:
                result = kodi.jsonrpc('Files.GetDirectory', directory=path, media='video',
                                      limits={'start': 0, 'end': 1}) or {}
                self.native_counts[path] = bool((result.get('limits') or {}).get('total'))
            except Exception:  # an unanswered row stays: Kodi loads it as before
                self.native_counts[path] = True
        return self.native_counts[path]

    def end_loading(self):
        now = time.time()
        # A skin's own pages (custom menu items) set their flag themselves.
        if 'custom' not in self.loading_until and xbmcgui.Window(10000).getProperty('silo.custom.loading') == '1':
            self.loading_until['custom'] = now + PAGE_LOADING
        for page, until in list(self.loading_until.items()):
            if now >= until:
                xbmcgui.Window(10000).clearProperty('silo.%s.loading' % page)
                del self.loading_until[page]

    def note_refresh(self):
        """When silokodi.library_updated changes (the library was written, or a
        request made), give the rows their paths with the new token, and
        publish Home's cards again."""
        # Not while a video plays: each row that loads from its path (Home's
        # past the published ones) reloads through a Python process, and a 4K
        # film starting with a dozen of them got Kodi killed for memory on a
        # 2 GB SHIELD. The rows reload once playback stops.
        # Changes come in bursts (a stop writes the resume point, then Silo's
        # events follow): each reload ran every row's add-on process again, so
        # wait for the burst to settle, and leave CARDS_GAP between reloads.
        if self.layout and kodi.get_property('library_updated') != self.refresh_token and not self.playing():
            if self.priority_cards:
                return  # Continue Watching first, after a stop
            now = time.time()
            if not self.rows_refresh_due:
                self.rows_refresh_due = max(now + ROWS_SETTLE, self.rows_refreshed + CARDS_GAP)
            if now >= self.rows_refresh_due:
                self.rows_refresh_due, self.rows_refreshed = 0, now
                self.apply_layout()
                self.home_cards_soon()

    def home_cards_soon(self, delay=2):
        """Publish Home's cards in a moment: changes come in bursts (a stop
        brings Kodi's library updates, Silo's events and art one after another),
        so never sooner than CARDS_GAP after the last publish."""
        if not self.home_cards_due:
            self.home_cards_due = max(time.time() + delay, self.cards_published + CARDS_GAP)

    def publish_home_cards_safely(self):
        """publish_home_cards off the worker (a stopped player's thread):
        logged, not lost with the thread, when it fails."""
        urgent = self.priority_cards
        try:
            self.publish_home_cards()
        except Exception as error:
            kodi.log_warning('Could not publish Home\'s cards: %s' % error)
        finally:
            self.priority_cards = False
            if urgent:
                self.home_cards_soon()  # the rows an urgent publish left as they were

    def publish_home_cards(self):
        """Home's and Requests' rows, in Silo's order, as Home window
        properties a skin draws without a plugin (rows.py). Only changed
        values are set."""
        if not self.page_sources:
            return
        with self.cards_lock:  # the worker's and a stopped player's never overlap
            self._publish_home_cards()

    def tick_tv_rows(self, ticks):
        """Skyline's TV page's rows (publish_tv_cards): as the page opens, unless
        built in the last TV_OPEN_FRESH; each TV_REFRESH while it shows with
        nothing playing but Live TV (its preview); and when asked (tv.refresh: a
        channel watched, playback stopped, a reminder set...). They were built
        each TV_REFRESH all day, films included, and a build reads the guide and
        runs the iPlayer add-on, a second or two of the device's time, for rows
        only that page shows. What other screens took from a build comes from
        the playlist alone now (publish_playlist_facts)."""
        shown = xbmc.getCondVisibility(tvrows.TV_PAGE_SHOWN)
        opened, self.tv_page_shown = shown and not self.tv_page_shown, shown
        if not self.tv_publishing:  # else tv.refresh waits for the build in progress to end
            age = time.time() - self.tv_rows_at
            if kodi.get_property('tv.refresh'):
                kodi.set_property('tv.refresh', '')
                self.publish_tv_cards_soon()
            elif (opened and age >= TV_OPEN_FRESH) or (shown and age >= TV_REFRESH and self.only_live_tv()):
                self.publish_tv_cards_soon()
        if ticks % 60 == 5 and not self.playlist_reading and self.only_live_tv() \
                and time.time() - max(self.playlist_read_at, self.tv_rows_at) >= PLAYLIST_EVERY:
            self.playlist_reading = True
            kodi.background('tv-playlist', self.publish_playlist_facts)

    def only_live_tv(self):
        """Whether nothing plays but Live TV (the TV page's preview, or a channel)."""
        return not self.playing() or xbmc.getCondVisibility('VideoPlayer.Content(LiveTV)')

    def publish_playlist_facts(self):
        """What Live TV's other screens take from its playlist, which the TV
        page's rows also read (tvrows.gather): its UHD channels (tv.uhd: the
        guide's and the banner's UHD) and every channel's group (tvrows.GROUPS:
        the overlay's Sports Hub button) and days of catch-up (tvrows.ARCHIVE_DAYS:
        Recents'). Read alone, the playlist is a moment's
        work; nothing changes when it can't be read."""
        try:
            playlist, _ = tvrows.sources(kodi.addon_data_dir())
            text = tvrows.read(playlist).decode('utf-8', 'replace') if playlist else ''
            if tvrows.all_groups(text):
                days = dict(tvrows.ARCHIVE_DAYS)
                tvrows.keep_facts(text)
                self.recents_due |= tvrows.ARCHIVE_DAYS != days  # its catch-up is what the channels still keep
                uhd = tvrows.playlist_uhd(text)
                if kodi.get_property('tv.uhd') != uhd:
                    kodi.set_property('tv.uhd', uhd)
                self.publish_sport_flag()
        except Exception as error:  # the screens keep what they had
            kodi.log_warning('Live TV playlist: %s' % described(error))
        finally:
            self.playlist_read_at = time.time()
            self.playlist_reading = False

    def publish_tv_cards_soon(self):
        """Skyline's TV page's rows (tvrows.py), off the main loop: reading the
        guide takes a second or two."""
        if self.tv_publishing or not xbmc.getCondVisibility('PVR.HasTVChannels'):
            return
        self.tv_publishing = True
        self.tv_rows_at = time.time()
        kodi.background('tv-rows', self.publish_tv_cards)

    def publish_tv_cards(self):
        try:
            started = time.time()
            reminded = tvrows.load_reminders()  # start -> reminder: matched by channel and teams too
            teams = tvrows.team_names(kodi.setting('tv_teams'))
            days = dict(tvrows.ARCHIVE_DAYS)
            on_iplayer = []

            def ask_iplayer():
                try:
                    on_iplayer.append(iplayer.rows(teams, tvrows.mentions))
                except Exception as error:  # the iPlayer rows stay as they were
                    kodi.log_warning('TV page: iPlayer rows: %s' % error)
            asking = kodi.background('iplayer-rows', ask_iplayer)  # the BBC's answers, while the guide is read
            cards = tvrows.gather(teams, reminded)
            self.recents_due |= tvrows.ARCHIVE_DAYS != days  # as publish_playlist_facts
            titles = cards.pop(tvrows.TITLES, {})
            tvrows.fill_reminders(cards)
            if titles != tvrows.saved_titles():
                tvrows.save_titles(titles)
            self.publish_sport_flag()  # the playlist's groups are known now
            changed, first = 0, ''
            asking.join(IPLAYER_WAIT)
            if asking.is_alive():  # the page doesn't wait for the BBC: its rows stay as they were until it answers
                changed = self.publish_tv_rows(cards, titles, keep='iplayer')
                first = ' (without iPlayer in %.1f s)' % (time.time() - started)
                self.tv_rows_good = time.time()
                kodi.set_property('tv.stale', '')
                asking.join(IPLAYER_MOST)
            for found in on_iplayer:
                cards.update(found)
            changed += self.publish_tv_rows(cards, titles, keep='' if on_iplayer else 'iplayer')
            self.tv_rows_good = time.time()
            kodi.set_property('tv.stale', '')
            kodi.log('TV page: %s (%d values changed) in %.1f s%s' % (
                ', '.join('%s %d' % (key, len(cards.get(key) or [])) for key, _ in tvrows.ROWS), changed,
                time.time() - started, first))
        except Exception as error:  # never let it stop the service
            kodi.log_warning('TV page rows: %s' % described(error))
            kodi.set_property('tv.stale', kodi.string(30354) % when_said(self.tv_rows_good))
        finally:
            self.tv_publishing = False

    def publish_tv_rows(self, cards, titles, keep=''):
        """The TV page's rows from their cards (keep: the rows whose key starts
        so stay as they are). How many values changed."""
        props = {}
        for row, (key, title) in enumerate(tvrows.ROWS, 1):
            if keep and key.startswith(keep):
                with self.cards_lock:
                    props.update({name: value for name, value in self.home_cards.items()
                                  if name.startswith('silo.tv.%d.' % row)})
                continue
            props.update(home_cards.row_properties(row, cards.get(key) or [], 'tv', tvrows.CARDS, tvrows.CARD_FIELDS))
            # A group row's title is its group's name (the layout's, from the last gather).
            props['silo.tv.%d.title' % row] = titles.get(key, title)
        shared = ('silo.tv.%d.' % TV_RECENT_ROW, 'silo.tv.%d.' % TV_IPLAYER_ROW)
        with self.cards_lock:
            if any(self.home_cards.get(key) != value for key, value in props.items() if key.startswith(shared)):
                self.recents_due = True  # Recents' Channels are this page's, and iPlayer's Pick Up cards
        return self.publish_values('silo.tv.', props)

    def publish_values(self, prefix, props):
        """A page's values published apart from Home's rows (the TV page's,
        Recents'): only those that changed are set, and the page's values
        props no longer has (a field or a row not published now) go: each
        Home publish copies them forward, and each start sets them again.
        Saved with Home's rows' next publish. How many changed."""
        home = xbmcgui.Window(10000)
        with self.cards_lock:
            changed = 0
            for key, value in props.items():
                if self.home_cards.get(key) != value:
                    home.setProperty(key, value)
                    changed += 1
            for key in [key for key in self.home_cards if key.startswith(prefix) and key not in props]:
                home.clearProperty(key)
                del self.home_cards[key]
                changed += 1
            self.home_cards.update(props)
            if changed:
                self.cards_unsaved = True
        return changed

    def tick_recents(self):
        """Skyline's Recents page's rows (publish_recents_cards): as the page
        opens, unless built in the last RECENTS_FRESH with nothing new since;
        each RECENTS_REFRESH while it shows, sooner when something new
        played or opened; and when asked (recents_due)."""
        shown = xbmc.getCondVisibility(recents.PAGE_SHOWN)
        opened, self.recents_shown = shown and not self.recents_shown, shown
        # Channels is the TV page's Recent Channels as last built, what was on
        # then: built again as the TV page would be (a changed row makes
        # publish_tv_cards ask for Recents again).
        tv_age = time.time() - self.tv_rows_at
        if (opened and tv_age >= TV_OPEN_FRESH) or (shown and tv_age >= TV_REFRESH and self.only_live_tv()):
            self.publish_tv_cards_soon()
        if self.recents_publishing:
            return
        age = time.time() - self.recents_at
        new = bool(self.recents_tracker and self.recents_tracker.changed)
        if opened:
            kodi.background('recents-places', self.fill_places)
        if self.recents_due or (opened and (age >= RECENTS_FRESH or new)) \
                or (shown and (new or age >= RECENTS_REFRESH)):
            self.recents_due = False
            if self.recents_tracker:
                self.recents_tracker.changed = False
            self.recents_publishing = True
            self.recents_at = time.time()
            kodi.background('recents', self.publish_recents_cards)

    def fill_places(self):
        """Recents' place cards' pictures that are asked for: YouTube's first
        recommended video (kept a while), the doorbell's last still (none
        since Kodi started), the Sports page's values as last kept (its
        backdrop: none until that page opens after a start); the rows again
        when one came."""
        try:
            places = recents.load()['places']
            changed = recents.refresh_youtube()
            if 'cameras' in places:
                changed = self.cameras.kept_stills() or changed
            if ('sports' in places or 'match_centre' in places) and not kodi.get_property('hub.backdrop'):
                from . import sportshub
                sportshub.publish(online=False)  # from its cache: nothing asked of ESPN
                changed = bool(kodi.get_property('hub.backdrop')) or changed
            if changed:
                self.recents_due = True
        except Exception as error:  # never let it stop the service
            kodi.log_warning('Recents places: %s' % described(error))

    def publish_recents_cards(self):
        """Recents' rows (recents.rows): what's kept of catch-up and kept
        highlights, Kodi's part-watched Silo titles, the TV page's Recent
        Channels as last published, and the places opened."""
        try:
            started = now = time.time()
            data = recents.load()
            silo = []
            with self.cards_lock:
                tints = recents.home_tints(self.home_cards)  # as Home's card for the title, where it has one
            for kind, dbid, when in recents.still_watching(recents.silo_plays(), self.watching_now()):
                cached = None if recents.hidden(data, kind, dbid, when) else self.details.get(kind, dbid)
                if cached:
                    card = home_cards.card(kind, cached['details'], cached.get('show'), tints.get((kind, str(dbid)), ''))
                    silo.append((when, recents.silo_card(card, kind, dbid, when, now,
                                                         cached['details'].get('resume'))))
            played = iplayer.played_at()
            with self.cards_lock:
                channel_list = recents.channel_cards(self.home_cards, TV_RECENT_ROW)
                on_iplayer = recents.iplayer_cards(self.home_cards, data, played, TV_IPLAYER_ROW, now)
            cards = recents.rows(data, silo, channel_list, now, on_iplayer, recents.live_values(),
                                 tvrows.ARCHIVE_DAYS)
            tvrows.add_tints(cards, tvrows.TINTS)  # a programme's picture colour, as the TV page's cards
            recents.plain_tints(cards)
            props = {}
            for row, (key, title) in enumerate(recents.ROWS, 1):
                props.update(home_cards.row_properties(row, cards.get(key) or [], 'recents', recents.CARDS,
                                                       recents.CARD_FIELDS))
                props['silo.recents.%d.title' % row] = title
            changed = self.publish_values('silo.recents.', props)
            kodi.log('Recents: %s (%d values changed) in %.1f s' % (
                ', '.join('%s %d' % (key, len(cards.get(key) or [])) for key, _ in recents.ROWS), changed,
                time.time() - started))
        except Exception as error:  # never let it stop the service
            kodi.log_warning('Recents rows: %s' % described(error))
        finally:
            self.recents_publishing = False

    def recents_stopped(self, ended=False):
        if not self.recents_tracker:
            return
        try:
            self.recents_tracker.stopped(ended)
        except Exception as error:  # never let it stop playback's other work
            kodi.log_warning('Recents: %s' % error)

    def recents_remove(self, key, programme=''):
        """Remove on a Recents card: gone from the page until it's watched or
        opened again. A Silo title leaves Silo's Continue Watching too, as
        Home's Remove; an iPlayer one the BBC account's (programme: its
        series); a channel leaves Recent Channels (the TV page's too)."""
        kind, _, rest = key.partition(':')
        if kind in ('movie', 'episode') and rest.isdigit():
            recents.hide(kind, rest)
            try:
                answer = self.dismiss(kind, rest)
                if answer.get('error'):
                    kodi.log('Recents: %s %s: %s' % (kind, rest, answer['error']))
            except (ApiError, requests.RequestException) as error:
                kodi.log_warning('Recents: Continue Watching in Silo: %s' % described(error))
        elif kind == 'iplayer' and rest:
            recents.hide(kind, rest)
            if programme:
                iplayer.remove_watching(programme)
        elif kind == 'channel' and rest.isdigit():
            channels.forget(rest)
            kodi.set_property('tv.refresh', '1')  # the TV page's rows, then Recents' Channels (publish_tv_cards)
        elif not recents.forget(key):
            return {'error': 'Not in Recents'}
        self.recents_due = True
        return {'removed': key}

    def publish_neighbours(self, channel, found=None, playing=None):
        """The overlay's previous and next channels (banner.publish_neighbours),
        and the mini TV guide's cards (publish_mini_cards), from one read of
        Kodi's channels (found, with the playing channel's id: publish_tv_title
        passes its own; the 30-second refresh reads them here, where each part
        read them again)."""
        if found is None:
            try:
                found, playing = tvrows.live_channels(), tvrows.playing_channel()
            except Exception as error:  # the cards keep what they had
                kodi.log_warning('TV overlay: channels: %s' % error)
                return
        try:
            from . import banner as banner_window
            banner_window.publish_neighbours(channel, found)
        except Exception as error:  # the buttons show no card
            kodi.log_warning('TV overlay: neighbours: %s' % error)
        self.publish_mini_cards(found, playing)

    def publish_mini_cards(self, found=None, playing=None):
        """Skyline's mini TV guide (plugin.mini_cards) as silokodi.mini.N.*,
        only what changed: as the channel or programme changes and every 30 s
        while Live TV plays, so the panel opens with them. found: Kodi's
        channels already read (tvrows.live_channels), with playing's id."""
        from . import plugin
        try:
            cards = plugin.mini_cards(found, playing)
        except Exception as error:  # the panel keeps what it had
            kodi.log_warning('Mini TV guide: %s' % error)
            return
        for n in range(1, plugin.MINI_CARDS + 1):
            card = cards[n - 1] if len(cards) >= n else {}
            for field in plugin.MINI_FIELDS:
                key, value = 'mini.%d.%s' % (n, field), card.get(field, '')
                if kodi.get_property(key) != value:
                    kodi.set_property(key, value)

    def publish_catchup_logo(self):
        """A programme playing from catch-up: its channel's logo for Skyline's
        player (tv.catchup_logo; Kodi's icon for it is the programme's picture),
        asked only as the channel changes."""
        name = xbmc.getInfoLabel('VideoPlayer.ChannelName') \
            if xbmc.getCondVisibility('PVR.IsPlayingEpgTag') else ''
        if name == getattr(self, 'catchup_for', ''):
            return
        self.catchup_for = name
        try:
            logo = tvrows.channel_logo(name) if name else ''
        except Exception as error:  # the line shows without it
            kodi.log_warning('Catch up: logo: %s' % error)
            logo = ''
        kodi.set_property('tv.catchup_logo', logo)

    def publish_sport_flag(self):
        """Sport playing on Live TV (its channel's group, or a fixture's title):
        Skyline's overlay shows its Sports Hub button (sportshub.py). Asked as the
        programme changes, and after the TV page's rows, which read the groups."""
        from . import sportshub
        title, channel = getattr(self, 'tv_playing', None) or ('', '')
        flag = '1' if channel and sportshub.sporty(tvrows.GROUPS.get(channel), title) else ''
        if kodi.get_property('tv.playing_sport') != flag:
            kodi.set_property('tv.playing_sport', flag)

    def publish_tv_title(self):
        """What Live TV is playing, without the guide's live mark, for
        Skyline's TV page hero (tv.playing_title): its cards' titles are so.
        And its plot, short enough for the hero (tv.playing_plot)."""
        self.publish_catchup_logo()
        title, channel, plot = '', '', ''
        if xbmc.getCondVisibility('VideoPlayer.Content(LiveTV)'):
            title = tvrows.without_marks(xbmc.getInfoLabel('VideoPlayer.Title'))
            channel = xbmc.getInfoLabel('VideoPlayer.ChannelName')
            plot = xbmc.getInfoLabel('VideoPlayer.Plot')
        if plot != getattr(self, 'tv_plot', None):  # by itself: the next episode can have the same title
            self.tv_plot = plot
            kodi.set_property('tv.playing_plot', mapping.shortened(plot, home_cards.PLOT_LIMIT))
        if (title, channel) != getattr(self, 'tv_playing', None):
            self.tv_playing = (title, channel)
            kodi.set_property('tv.playing_title', title)
            # The channel playing (its Kodi id) and every channel, read once for
            # all below: each change, a browsing step (Up/Down) too, read every
            # channel five times and the playing one three (14 JSON-RPC calls).
            playing_id, found = None, None
            if channel:
                try:
                    playing_id = tvrows.playing_channel()
                    found = tvrows.live_channels()
                except Exception as error:  # each part below reads what it needs itself
                    kodi.log_warning('TV page: channels: %s' % error)
            # Its Kodi id: Skyline plays it in its Recent channels card (as Sky Stream's).
            kodi.set_property('tv.playing_id', str(playing_id) if playing_id is not None else '')
            # Whether its channel has catch-up: the hero's Start over (Apple
            # TV's), which seeks the catch-up stream to the programme's start.
            playing = next((c for c in found or () if c.get('channelid') == playing_id), None)
            kodi.set_property('tv.playing_archive', '1' if playing and playing.get('hasarchive') else '')
            self.publish_sport_flag()
            # The banner's picture and LIVE for the channel it shows, browsed
            # (Up/Down) or playing: Kodi gives only the playing programme's.
            try:
                picture, live = tvrows.channel_now(channel, found=found) if channel else ('', False)
            except Exception as error:  # the banner shows the logo
                kodi.log_warning('TV banner: %s' % error)
                picture, live = '', False
            kodi.set_property('tv.banner_picture', picture)
            # Sky Stream's banner: the next programmes alongside (banner.py).
            try:
                from . import banner as banner_window
                banner_window.publish_playing_next(channel, found=found)
            except Exception as error:  # the banner shows none
                kodi.log_warning('TV banner: next: %s' % error)
            self.publish_neighbours(channel, found, playing_id)
            kodi.set_property('tv.banner_live', '1' if live else '')
        self.tv_watch_changed(channel)
        self.tick_live_prompts(channel)
        # The banner window's programme (banner.py) goes as the window closes.
        from . import banner
        banner.clear_if_stale(xbmc.getCondVisibility('Window.IsActive(%d)' % banner.WINDOW))

    def watch_guide_logo(self):
        """The guide's focused channel logo, each tenth of a second while the
        guide is open (a second's tick showed the channel's name before its
        logo); while it's closed, a look each GUIDE_LOGO_IDLE for it opening.
        Each look takes Kodi's GUI lock: ten a second all day, before."""
        wait = GUIDE_LOGO_IDLE
        while not self.monitor.waitForAbort(wait):
            try:
                wait = GUIDE_LOGO_EVERY if self.publish_guide_logo() else GUIDE_LOGO_IDLE
            except Exception as error:  # never let it stop the service
                kodi.log_warning('TV guide logo: %s' % error)
                wait = GUIDE_LOGO_IDLE

    def publish_guide_logo(self):
        """The TV guide's focused channel logo, for Skyline's details at its top
        (guide.logo, with guide.logo_for naming its channel: the skin shows the
        logo, or the name when the channel has none, only once it matches).
        Whether the guide is open."""
        shown = xbmc.getCondVisibility('Window.IsActive(tvguide)')
        name = xbmc.getInfoLabel('Container(51).ListItem.ChannelName') if shown else ''
        if name != getattr(self, 'guide_logo_for', ''):
            self.guide_logo_for = name
            try:
                logo = tvrows.channel_logo(name) if name else ''
            except Exception as error:  # the skin shows the channel's name
                kodi.log_warning('TV guide logo: %s' % error)
                logo = ''
            kodi.set_property('guide.logo', logo)
            kodi.set_property('guide.logo_for', name)
        return shown

    def tick_restart_row(self):
        """The guide's restart row, at most a minute old while the guide is open:
        as it opens (unless built in the last minute), then each minute. And
        ready before it opens: Skyline opens the guide on the row, and Kodi
        gives a list focus only once it has cards, so built only while the
        guide was open, the first opening after each start landed on the
        channels instead. A build is about 0.1 s, on a thread of its own; none
        during a film."""
        age = time.time() - self.restart_published
        if age < RESTART_EVERY:
            return
        if not xbmc.getCondVisibility('Window.IsActive(tvguide)'):
            settled = (self.restart_shown or {}).get('restart.1.title') or self.restart_tries >= RESTART_TRIES
            if (settled and age < RESTART_AHEAD) or not self.only_live_tv() \
                    or not xbmc.getCondVisibility('PVR.HasTVChannels'):
                return
            self.restart_tries += 1
        self.publish_restart_cards_soon()

    def publish_restart_cards_soon(self):
        """publish_restart_cards on a thread of its own: what's on each catch-up
        channel takes Kodi a while, and the main loop's second (Kodi's and the
        player's callbacks) waited for it, each minute, guide open or not."""
        if self.restart_publishing:
            return
        self.restart_publishing = True
        self.restart_published = time.time()
        kodi.background('restart-row', self.publish_restart_cards)

    def publish_restart_cards(self):
        """Skyline's guide's Restart what's on now (plugin.restart_cards) as
        silokodi.restart.N.*, only what changed since the last publish
        (restart_shown: reading each property back took Kodi's GUI lock 264 times)."""
        from . import plugin
        try:
            cards = plugin.restart_cards()
            if self.restart_shown is None:
                self.restart_shown = {}
            for n in range(1, plugin.RESTART_CARDS + 1):
                card = cards[n - 1] if len(cards) >= n else {}
                for field in plugin.RESTART_FIELDS:
                    key, value = 'restart.%d.%s' % (n, field), card.get(field, '')
                    if self.restart_shown.get(key) != value:
                        kodi.set_property(key, value)
                        self.restart_shown[key] = value
        except Exception as error:  # the row stays as it was
            kodi.log_warning('Restart row: %s' % error)
        finally:
            self.restart_publishing = False

    def tick_live_prompts(self, channel):
        """Sky's notes over full-screen Live TV (liveprompts.py)."""
        if channel != self.live_prompts_for:
            self.live_prompts_for = channel
            self.live_prompts.changed()
        try:
            self.live_prompts.tick(bool(channel) and xbmc.getCondVisibility(liveprompts.WATCHING))
        except Exception as error:  # the notes just don't show
            kodi.log_warning('Live TV notes: %s' % error)

    def tv_watch_changed(self, channel, now=None):
        """On now (the TV page's recent channels) rebuilt a moment after a
        channel is watched full screen, or Live TV stops: Kodi has written its
        last-watched time by then. A preview changing channel (the TV page's
        backdrop, following focus) doesn't count, as in On now's order."""
        watching = (channel, bool(channel) and xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'))
        if watching == self.tv_watching:
            return
        before, self.tv_watching = self.tv_watching, watching
        if watching[1] or (before[0] and not channel):
            self.tv_rows_due = (now or time.time()) + TV_WATCHED_WAIT

    def note_tv_watched(self):
        """A channel the TV page previewed, now watched full screen: it counts
        as watched (channels.note_watched). Whether that's settled: not while
        Kodi doesn't yet say which channel plays."""
        if not xbmc.getCondVisibility('Window.IsActive(fullscreenvideo) + VideoPlayer.Content(LiveTV)'):
            return True
        try:
            if channels.load_previews():
                playing = tvrows.playing_channel()
                if not playing:
                    return False
                channels.note_watched(playing)
        except Exception as error:  # never let it stop the service
            kodi.log_warning('TV previews: %s' % error)
        return True

    def remind_tv(self):
        """A match with a reminder (Skyline's TV page) is starting: say so,
        and offer to play it, on a thread of its own (the dialog waits)."""
        try:
            due = tvrows.due_reminders(time.time())
        except Exception as error:  # never let it stop the service
            kodi.log_warning('TV reminders: %s' % error)
            return
        for reminder in due:
            def ask(reminder=reminder):
                if xbmcgui.Dialog().yesno(kodi.string(30225), reminder.get('title') or '',
                                          nolabel=xbmc.getLocalizedString(222), yeslabel=kodi.string(30226),
                                          autoclose=60000):
                    if [i for i in reminder.get('ids') or [] if i]:
                        tvrows.watch(reminder.get('ids'))
                    else:  # the guide never listed its channels: find it there
                        xbmc.executebuiltin('ActivateWindow(TVGuide)')
            kodi.background('tv-reminder', ask)
        if due or self.reminder_lacks_channels(time.time()):
            kodi.set_property('tv.refresh', '1')

    def reminder_lacks_channels(self, now):
        """Whether a reminder set before the guide listed its match (no channels
        yet) kicks off within REMINDER_CHANNELS_AHEAD, with the TV page's rows,
        which give it them (tvrows.fill_reminders), last built over TV_REFRESH
        ago: they're built only for that page now, which may not open first."""
        if now - self.tv_rows_at < TV_REFRESH:
            return False
        try:
            return any(str(start).isdigit() and 0 <= int(start) - now <= REMINDER_CHANNELS_AHEAD
                       and not [i for i in reminder.get('ids') or [] if i]
                       for start, reminder in tvrows.load_reminders().items())
        except Exception as error:  # never let it stop the service
            kodi.log_warning('TV reminders: %s' % error)
            return False

    def _publish_home_cards(self):
        started = time.time()
        props = {}
        home = xbmcgui.Window(10000)
        retitled = False

        took = {}
        keep = set()  # the jobs whose Silo answer may be kept (KEPT_SECTIONS)
        reused = []  # the rows built from a kept answer

        urgent = self.priority_cards

        def fetch(job):
            if job is None:  # left as it is by an urgent publish
                return None
            page, row_id, library_id = job
            kept = self.discover_rows.get(job)
            if kept and time.time() - kept[0] < DISCOVER_KEEP:
                return kept[1]
            row_started = time.time()
            try:
                cards = self.page_cards(page, row_id, library_id, keep=job in keep, reused=reused)
            except (ApiError, requests.RequestException) as error:
                kodi.log_warning('%s row %s: %s' % (page, row_id, described(error)))
                return None
            took[job] = time.time() - row_started
            if discover_row(page, row_id):
                self.discover_rows[job] = (time.time(), cards)
            return cards
        for page, count in PUBLISHED_PAGES.items():
            sources = self.page_sources.get(page, [])
            # A row at a time took seconds (a request to Silo each), and
            # Continue Watching waited on them all after an episode ended.
            # An urgent publish (a stop's) asks only for the rows playback
            # changes, Continue Watching and Next Up; the rest follow.
            jobs = [None if urgent and (self.layout or {}).get('silo.%s.%d.type' % (page, row))
                    not in NEXT_EPISODE_SECTIONS else (page, row_id, library_id)
                    for row, (row_id, library_id) in enumerate(sources[:PUBLISHED_ROWS[page]], 1)]
            keep.update((page, row_id, library_id)
                        for row, (row_id, library_id) in enumerate(sources[:PUBLISHED_ROWS[page]], 1)
                        if (self.layout or {}).get('silo.%s.%d.type' % (page, row)) in KEPT_SECTIONS)
            with ThreadPoolExecutor(CARD_WORKERS) as pool:
                fetched = list(pool.map(fetch, jobs))
            for row, cards in enumerate(fetched, 1):
                if cards is None:  # keep what the row showed
                    prefix = 'silo.%s.%d.' % (page, row)
                    props.update({key: value for key, value in self.home_cards.items() if key.startswith(prefix)})
                    continue
                if row <= INLINE_ROWS.get(page, row):
                    props.update(home_cards.row_properties(row, cards[:count], page, count))
                else:
                    props.update(home_cards.file_row_properties(row, cards, page, self.row_folder()))
            # Each row's title as Silo last gave it with its items (a row that
            # loads from its path, when the skin last loaded it), if changed.
            for row, (row_id, library_id) in enumerate(sources[:MAX_ROWS], 1):
                title = self.row_titles.get((library_id or None, str(row_id)))
                key = 'silo.%s.%d.title' % (page, row)
                if title and self.layout and self.layout.get(key) not in (None, title):
                    self.layout[key] = title
                    self.show_layout({key: title})
                    retitled = True
        if retitled:
            self.db.set_meta('layout', self.layout)
        self.preload_pictures(home_cards.pictures_to_preload(self.home_cards, props))
        changed = 0
        for key, value in props.items():
            if self.home_cards.get(key) != value:
                home.setProperty(key, value)
                changed += 1
        # The TV page's rows are publish_tv_cards', Recents' publish_recents_cards': kept as they are.
        props.update({key: value for key, value in self.home_cards.items()
                      if key.startswith(OWN_PAGES)})
        gone = set(self.home_cards) - set(props)
        for key in gone:
            home.clearProperty(key)
        if os.path.isdir(self.row_folder(create=False)):
            files = {value for cards in (self.home_cards, props) for key, value in cards.items()
                     if key.endswith('.file') and value}
            home_cards.prune_row_files(self.row_folder(), files)
        self.home_cards = props
        if changed or gone or self.cards_unsaved:
            # Saved for the next start (start_quickly) only when something
            # changed: the copy is about a megabyte (some 29,000 values).
            self.cards_unsaved = False
            self.db.set_meta('home_cards', props)
        self.cards_published = time.time()
        asked = {job: seconds for job, seconds in took.items() if (job[1], job[2] or None) not in reused}
        slowest = max(asked, key=asked.get) if asked else None
        kodi.log('Rows published (%d values changed) in %.1f s; %d rows asked for, %d kept%s'
                 % (changed, time.time() - started, len(asked), len(reused),
                    ', slowest %s %s %.1f s' % (slowest[0], slowest[1], asked[slowest]) if slowest else ''))

    def row_folder(self, create=True):
        """Where rows past a skin's inline ones are written (rows.file_row_properties)."""
        folder = os.path.join(kodi.profile_dir(), 'rows')
        if create and not os.path.isdir(folder):
            os.makedirs(folder)
        return folder

    def preload_pictures(self, pictures):
        """Cards' new pictures into Skyline's invisible images (silokodi.preload.N)
        before the cards change, so a card doesn't show its last title's
        picture while its new one loads; then a moment for Kodi to have them
        (its texture cache lists each), at most PRELOAD_WAIT. Only while Home
        shows: elsewhere the cards load afresh when it opens."""
        if not pictures or not xbmc.getCondVisibility('Window.IsActive(home) + Control.IsVisible(%d)'
                                                       % home_cards.PRELOAD_GROUP):
            return
        self.preloads += 1
        mine = self.preloads
        for slot in range(1, home_cards.PRELOAD + 1):
            kodi.set_property('preload.%d' % slot, pictures[slot - 1] if slot <= len(pictures) else '')
        started = time.time()
        waiting = list(pictures)
        while waiting and time.time() - started < PRELOAD_WAIT:
            time.sleep(0.1)
            waiting = [url for url in waiting if not (kodi.jsonrpc(
                'Textures.GetTextures', filter={'field': 'url', 'operator': 'is', 'value': url},
                properties=['url']) or {}).get('textures')]
        time.sleep(PRELOAD_SETTLE)  # from Kodi's cache into memory

        def clear():
            time.sleep(PRELOAD_HOLD)  # the rows refresh their items once a second
            if self.preloads == mine:
                for slot in range(1, home_cards.PRELOAD + 1):
                    kodi.set_property('preload.%d' % slot, '')
        kodi.background('preload-clear', clear)
        kodi.log_debug('Preloaded %d card pictures in %.1f s%s' % (
            len(pictures), time.time() - started, ' (%d not cached)' % len(waiting) if waiting else ''))

    def page_cards(self, page, row_id, library_id, keep=False, reused=None):
        """One row's cards: library titles with their cached details; on the
        Requests page, titles Silo can request too. With keep, Silo's answer
        for the row is kept ROW_KEEP (its key added to reused when it was)."""
        if page == 'requests' and row_id.startswith('brands:'):
            kind = row_id[len('brands:'):]
            items = self.client.discover_brands(kind)
            if kind == 'genres':  # in no order of Silo's: A to Z, as the library's
                items = sorted(items, key=lambda item: (item.get('display_name') or item.get('slug') or '').lower())
            return [home_cards.brand_card(item, BRAND_ROWS[kind], picture)
                    for item, picture in zip(items, self.brand_pictures_for(BRAND_ROWS[kind], items))]
        if page == 'requests':
            entries = [(card.get('kind'), card.get('kodi_id'), card) for card in self.request_cards(row_id)]
        else:
            entries = [(item['type'], item['kodi_id'], item) for item in self.silo_row(row_id, library_id, keep, reused)]
        cards = []
        for kind, kodi_id, source in entries[:home_cards.FILE_CARDS]:
            if not kodi_id:
                cards.append(home_cards.request_card(source))
                continue
            cached = self.details.get(kind, kodi_id)
            if cached:
                # A request card's tint is its status colour (Available's green), not
                # the poster's: there the card takes the title's own (silotint).
                tint = '' if page == 'requests' else source.get('tint')
                card = home_cards.card(kind, cached['details'], cached.get('show'), tint,
                                       self.series_art(source))
                if source.get('next') and not card['left']:
                    card['left'] = home_cards.NEXT_EPISODE
                if source.get('dismiss'):
                    card['dismiss'] = '1'
                if page == 'requests' and source.get('label'):
                    # In the library: Silo's LIBRARY and Available tags, its type and year under it.
                    card['card.sub'] = card['card.wide_sub'] = home_cards.type_year(source)
                    card.update(home_cards.request_status(source))
                    card.update({'request.library': '1', 'request.state': 'Available'})
                cards.append(card)
        if page == 'home':
            numbered = str(row_id) in self.ranked
            placed = home_cards.ranking(self.row_titles.get((None, str(row_id))))
            for number, card in enumerate(cards, 1):
                if numbered:
                    card['rank'] = str(number)
                if placed and number <= home_cards.PLACES:
                    card['place'] = str(number)
        return cards

    def silo_row(self, row_id, library_id, keep=False, reused=None):
        """Silo's answer for a published row (widget_items), kept ROW_KEEP when
        keep (KEPT_SECTIONS): the cards are built from it again each time."""
        key = (str(row_id), library_id or None)
        kept = self.kept_rows.get(key) if keep else None
        if kept and time.time() - kept[0] < ROW_KEEP:
            if reused is not None:
                reused.append(key)
            return kept[1]
        items = self.widget_items(row_id, library_id)
        if keep:
            self.kept_rows[key] = (time.time(), items)
        return items

    def forget_rows(self):
        """Every kept row (another profile's are its own)."""
        self.kept_rows.clear()
        self.discover_rows.clear()
        self.tastes = []

    def publish_playing(self, content_id):
        """The playing title's details as a Silo-style skin's hero and info
        page have them, for its player (silokodi.playing.*): an episode's
        series' ratings and age rating, Silo's badges (Atmos too), its air
        date and its colour, none of which Kodi's player gives."""
        row = self.db.get(content_id) if content_id else None
        props = {}
        if row and row.get('kodi_id') is not None and row.get('kind') in ('movie', 'episode'):
            cached = self.details.get(row['kind'], row['kodi_id'])
            if cached:
                art = cached['details'].get('art') or {}
                props = dict(mapping.skyline_properties(row['kind'], cached['details'], cached.get('show')),
                             **{'silo.tint': mapping.art_text(art.get('silotint') or art.get('tvshow.silotint'))})
        for field in PLAYING_FIELDS:
            kodi.set_property('playing.' + field, props.get('silo.' + field, ''))
        kodi.set_property('playing.cast_file', self.playing_cast(content_id, row))

    def playing_cast(self, content_id, row):
        """The playing title's cast (an episode's own, else its show's) as a
        list for a Silo-style skin's player, each with what else they're in
        (silo.with.names) and the way to their page: its file, or ''."""
        if not row or row.get('kodi_id') is None or row.get('kind') not in ('movie', 'episode'):
            return ''
        try:
            path = kodidb.find_video_db(kodi.database_dir())[0]
            series_id = row.get('parent_id') if row['kind'] == 'episode' else None
            show_id = (self.db.get(series_id) or {}).get('kodi_id') if series_id else None
            with castmates.opened(path) as connection:
                people = castmates.cast_of(connection, row['kind'], row['kodi_id'], show_id)
                titles = castmates.titles_with(connection, [person['name'] for person in people],
                                               [(row['kind'], row['kodi_id']), ('tvshow', show_id)])
            if not people:
                return ''
            folder = os.path.join(kodi.profile_dir(), 'info')
            os.makedirs(folder, exist_ok=True)
            entries = home_cards.cast_entries(people, series_id or content_id)
            return home_cards.info_list_path(folder, 'cast', home_cards.with_their_titles(folder, entries, titles))
        except (OSError, sqlite3.Error) as error:  # Kodi is writing to it, say: the player goes without
            kodi.log('No cast for the player: %s' % error)
            return ''

    def title_videos(self, content_id, item=None):
        """A title's trailers and more: an episode (or season) with none of its
        own shows its series', as the show's page does. item: the title's
        details when already fetched."""
        item = item or self.client.item(content_id)
        videos = mapping.title_videos(item)
        if not videos and item.get('series_id') and item.get('series_id') != content_id:
            videos = mapping.title_videos(self.client.item(item['series_id']))
        return videos

    def brand_pictures_for(self, kind, items):
        """Each studio's, network's or genre's hero picture: its most popular
        title's backdrop and tint, so the Requests page doesn't go black on
        its tiles. Silo takes about a second for each, so they're kept a day
        in syncdb, which a restart keeps (else the first publish after Kodi
        started waited ~10 s on them), and the ones missing are asked
        BRAND_WORKERS at a time."""
        with self.brand_lock:
            if self.brand_pictures is None:
                self.brand_pictures = self.db.meta(BRAND_PICTURES_KEY, {}) or {}
            now = time.time()
            keys = ['%s:%s' % (kind, item.get('slug')) for item in items]
            missing = [(key, item) for key, item in zip(keys, items)
                       if not (key in self.brand_pictures and now - self.brand_pictures[key][0] < BRAND_PICTURE_FOR)]
        if missing:
            with ThreadPoolExecutor(min(BRAND_WORKERS, len(missing))) as pool:
                found = list(pool.map(lambda entry: self.fetch_brand_picture(kind, entry[1]), missing))
            with self.brand_lock:
                for (key, _item), picture in zip(missing, found):
                    if picture is not None:  # not when Silo didn't answer: asked again next time
                        self.brand_pictures[key] = [now, picture]
                self.db.set_meta(BRAND_PICTURES_KEY, self.brand_pictures)
        with self.brand_lock:
            return [self.brand_pictures[key][1] if key in self.brand_pictures else {'backdrop': '', 'tint': ''}
                    for key in keys]

    def fetch_brand_picture(self, kind, item):
        """One studio's, network's or genre's picture from Silo, or None when
        Silo didn't answer."""
        try:
            titles = self.client.discover_browse(kind, item.get('slug'))
        except (ApiError, requests.RequestException):
            return None
        top = next((t for t in titles if t.get('backdrop_path')), {})
        return {'backdrop': mapping.TMDB_IMAGES + 'w1280' + top['backdrop_path'] if top else '',
                'tint': mapping.card_tint(top)}

    def series_art(self, source):
        """A Continue Watching or Next Up episode's wide art as Silo's apps
        show it: the season backdrop, else the series', through the relay.
        Else '' (the episode still)."""
        if not source.get('backdrop'):
            return ''
        key = 'row:%s' % source['content_id']
        for kind in self.db.set_art(key, {'fanart': source['backdrop']}):
            self.syncer.art_changed.add(mapping.art_url(self.port, key, kind))
        if key in self.art_turned_away:
            # Kodi drew the card before its link was current (the saved
            # cards at start-up hold yesterday's) and won't ask again under
            # the same address: the relay ignores the query, Kodi doesn't.
            self.art_turned_away.discard(key)
            self.art_retry[key] = int(time.time())
        url = mapping.art_url(self.port, key, 'fanart')
        return '%s?retry=%d' % (url, self.art_retry[key]) if key in self.art_retry else url

    def note_viewed_page(self):
        """When the skin shows a page for the first time, give its rows their paths."""
        page = xbmcgui.Window(10000).getProperty('silo.page') or 'home'
        if page not in self.viewed_pages:
            self.viewed_pages.add(page)
            if self.layout:
                self.apply_layout(page)


    def request_rows(self):
        """The Requests page's rows as (key, title, style, section): your
        requests on the way, Discover's rows in Silo's order (its title rows
        and the Studios, Networks and Genres rows as brands:<kind> in the
        brand style), then your requests you can watch, always within the rows
        published. None when the profile can't request. A skin that shows
        Silo's Yours apart has section yours and the count
        silokodi.requests_mine."""
        try:
            page = self.client.discover_page()
            mine = self.client.my_requests()
        except (ApiError, requests.RequestException) as error:
            kodi.log('No Requests page: %s' % described(error))
            return None
        kodi.set_property('requests_mine', str(len(mine)))
        filled = {item.get('key') for item in page.get('items') or [] if item.get('results')}
        rows = []
        for row in page.get('row_order') or [{'key': key} for key in filled]:
            key, kind = row.get('key'), row.get('type')
            if kind in BRAND_ROWS:
                rows.append(('brands:%s' % kind, row.get('title') or kind.title(), 'brand'))
            elif key in filled:
                rows.append((key, row.get('title') or key, 'poster'))
        return ([('mine:active', 'Your Requests: In Progress', 'poster', 'yours')]
                + rows[:PUBLISHED_ROWS['requests'] - 2]
                + [('mine:available', 'Your Requests: Available', 'poster', 'yours')])

    def request_cards(self, row):
        """A Requests row as cards (row: mine, its mine:active or
        mine:available half, a discovery key, search:<words> or
        similar:<type>:<tmdb id>);
        a title already in the library carries its Kodi item, so it opens and
        plays as usual."""
        if row.startswith('search:'):
            # Search: only what isn't in the library, which the skin lists itself.
            items = [item for item in self.client.request_search(row[len('search:'):])
                     if item.get('availability') != 'available']
        elif row.startswith('similar:'):
            # A request title's More Like This: Silo's recommendations for it.
            media_type, _, tmdb_id = row[len('similar:'):].partition(':')
            items = self.client.request_detail(media_type, tmdb_id).get('recommendations') or []
        elif row.startswith('browse:'):
            # A studio's, network's or genre's titles: browse:<kind>:<slug>[:<media type>].
            kind, _, rest = row[len('browse:'):].partition(':')
            slug, _, media_type = rest.partition(':')
            items = self.client.discover_browse(kind, slug, media_type or None)
        elif row.startswith('mine'):
            # Yours: on the way first, then those you can watch (Silo's two sections).
            cards = self.cards_for(self.client.my_requests())
            if row == 'mine':
                return cards
            return [card for card in cards if requested_available(card) == (row == 'mine:available')]
        else:
            items = self.client.discover_section(row)
        return self.cards_for(items)

    def cards_for(self, items):
        """Request items as cards, a title in the library carrying its Kodi item."""
        cards = []
        for item in items:
            if item.get('media_type') not in ('movie', 'series'):
                continue
            card = mapping.request_card(item)
            library = self.db.get(card['content_id']) if card['content_id'] else None
            if library and library.get('kodi_id') and library['kind'] in ('movie', 'tvshow'):
                card['kind'], card['kodi_id'] = library['kind'], library['kodi_id']
            cards.append(card)
        return cards

    def make_request(self, media_type, tmdb_id, seasons=None):
        """Request a title: for a series the given seasons, or every aired
        season not yet in the library (Silo's default)."""
        detail = self.client.request_detail(media_type, tmdb_id)
        state = detail.get('request') or {}
        if not state.get('requestable'):
            return {'error': mapping.request_summary(detail)['reason']}
        body = mapping.request_body(detail)
        if seasons and media_type == 'series':
            body['seasons'] = seasons
        answer = self.client.create_request(body)
        self.discover_rows.clear()  # Discover's cards show each title's request state
        return {'state': mapping.REQUEST_STATES.get(answer.get('state'), 'Requested'), 'title': detail.get('title')}

    def media_allowed(self, path):
        """Whether a relay /media path is one of Silo's media routes for a
        playback session this add-on started (MEDIA_ROUTES). The id anywhere
        in the path let any of Silo's routes through, asked with this
        device's sign-in; the relay refuses '.' and '..' segments first."""
        route = next((route for route in MEDIA_ROUTES if path.startswith(route)), None)
        return bool(route) and path[len(route):].split('/', 1)[0] in self.playback.session_ids()

    def check_big_art(self):
        try:
            bigart.check(xbmcgui.getScreenWidth() >= api.UHD_GUI_WIDTH)
        except Exception as error:  # a question, never worth stopping the service for
            kodi.log_warning('Could not check the picture sizes for the menus: %s' % error)

    def use_art_widths(self, gui_width):
        """Picture sizes for the menus' resolution. When they change (4K
        menus on or off), the stored links are dropped so each picture is asked
        for again at its new size as Kodi next shows it, and Silo's pictures
        leave Kodi's own cache (a queued task: one JSON-RPC call per picture),
        which would otherwise keep showing the old size. Home-row cards keep
        their links: one can't be asked for alone (refresh_art only schedules
        the rows), so Kodi would get a 404 and leave it blank; publishing the
        rows brings them at the new size."""
        self.client.art_widths = api.art_widths_for(gui_width)
        if self.db.meta('art_widths', {}) != self.client.art_widths:
            self.db.clear_art(keep_prefix='row:')
            self.enqueue('dropart')
            self.db.set_meta('art_widths', self.client.art_widths)
            kodi.log('Artwork sizes for %d-wide menus: %s' % (gui_width or 0, self.client.art_widths or 'large'))

    def refresh_art(self, content_id):
        """Silo's current artwork links for an item, for the relay. Kodi asks
        for an item's poster, background and logo at once: the others wait for
        the refresh in progress (then find its links) rather than being turned
        away as tried recently, which Kodi showed as a blank picture."""
        with self.art_locks_lock:
            lock, users = self.art_locks.get(content_id) or (threading.Lock(), 0)
            self.art_locks[content_id] = (lock, users + 1)
        try:
            with lock:
                self._refresh_art(content_id)
        finally:
            # The last one out takes the lock away: one was kept for every
            # item ever refreshed, for as long as Kodi ran.
            with self.art_locks_lock:
                lock, users = self.art_locks[content_id]
                if users > 1:
                    self.art_locks[content_id] = (lock, users - 1)
                else:
                    del self.art_locks[content_id]

    def _refresh_art(self, content_id):
        now = time.time()
        if now - self.art_attempts.get(content_id, 0) < ART_RETRY:
            return
        if now - self.art_pruned >= ART_RETRY:
            # Only the last ART_RETRY's attempts count: the rest go, once
            # that long (they were kept for every item ever refreshed).
            self.art_pruned = now
            self.art_attempts = {key: when for key, when in list(self.art_attempts.items())
                                 if now - when < ART_RETRY}
        self.art_attempts[content_id] = now
        if content_id.startswith('row:'):
            # A row card's own art (series_art): publishing the rows again
            # brings Silo's current URL, under a new address (Kodi was
            # turned away from this one).
            self.art_turned_away.add(content_id)
            self.home_cards_soon()
            return
        if content_id.startswith('box_set:'):
            # A box set's art (sync_box_sets): its library's box set answers the current URLs.
            box_id = content_id.split(':', 1)[1]
            for library_id, sets in (self.db.meta('box_sets') or {}).items():
                if box_id in sets:
                    detail = self.client.box_set(box_id, library_id)
                    self.db.set_art(content_id, {kind: url for kind, url in (
                        ('poster', detail.get('poster_url')), ('fanart', detail.get('backdrop_url')))
                        if url and mapping.drawable(url)})
            return
        if content_id.startswith('person:'):
            person = self.client.get('/catalog/people/%s' % content_id.split(':', 1)[1])
            if person.get('photo_url'):
                self.db.set_art(content_id, {'thumb': person['photo_url']})
            return
        row = self.db.get(content_id)
        if not row:
            return
        if row['kind'] == 'season':
            for season in self.client.seasons(row['parent_id']):
                key = season.get('content_id') or 'season:%s:%s' % (row['parent_id'], season.get('season_number'))
                self.db.set_art(key, mapping.artwork(season, mapping.SEASON_ART, self.port, key)[1])
        elif row['kind'] == 'episode':
            for episode in self.client.season_episodes(row['parent_id'], row['season_number']):
                self.db.set_art(episode['content_id'], mapping.artwork(episode, mapping.EPISODE_ART, self.port)[1])
        else:
            item = self.client.item(content_id)
            art_map = mapping.MOVIE_ART if row['kind'] == 'movie' else mapping.SHOW_ART
            self.db.set_art(content_id, mapping.artwork(item, art_map, self.port)[1])
            for key, url in mapping.person_art(item).items():
                self.db.set_art(key, {'thumb': url})


def run():
    migrate.run()  # before anything reads the add-on's data
    Service().run()
