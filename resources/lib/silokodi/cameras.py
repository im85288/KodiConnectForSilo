# -*- coding: utf-8 -*-
"""Home cameras: Skyline's Cameras page and the doorbell panel.

A camera server on the LAN (the Cameras server setting) lists the cameras with
their live addresses, makes a live grid of them all as one video (/grid.ts:
Kodi plays one video at a time), keeps a still of each, and passes on the
doorbell's rings.

- The cameras are Home properties for the skin: silokodi.cam.count, and
  silokodi.cam.<n>.id / .name / .image / .age for n = 1, 2...
- The Cameras page (Skyline's window PAGE) plays the grid in its video window,
  not full screen: the page draws each camera's name and the focus over its
  tile. Until the grid's picture comes (silokodi.cam.grid_live), the tiles
  show each camera's last still. OK on a tile plays that camera full screen;
  Back from it comes back to the page, and the grid starts again.
- Under the grid, a strip of what happened lately (silokodi.cam.recent.ring /
  .sighting / .motion): the doorbell's last ring, the last person, vehicle,
  animal or package seen, and the last motion, from the server's list;
  asked again every RECENT_EVERY seconds while the page shows.
- The service waits on the server's /events; a ring opens the doorbell panel
  (window PANEL: silokodi.cam.door.*) over whatever is on, for PANEL_SECONDS,
  with the doorbell's stills twice a second (a second video can't play in it).
  OK there plays the doorbell full screen, and once it stops, what was playing
  starts again where it was.

Stills are saved into special://temp/silocam/, a new file each time: Kodi
loads pictures there as they are, never into its texture cache, and a new name
makes it load the new picture. .prev is the one before, drawn under it, so the
panel never blinks while the next one loads.
"""
import json
import os
import threading
import time

import requests
import xbmc
import xbmcgui
import xbmcvfs

from . import dates, kodi, onshow
from .shown import Shown

PAGE, PANEL = 1185, 1196         # Skyline's Cameras page and doorbell panel
MOST = 6                         # tiles in the grid (the server's GRID_MOST)
PANEL_EVERY = 0.5                # seconds between the panel's stills
PANEL_SECONDS = 30               # the panel closes itself after this
LOOK_EVERY = 0.25                # seconds between looks at the page and the panel
LIST_EVERY = 300                 # seconds between fetches of the camera list
EVENTS_WAIT = 50                 # seconds the server holds a wait for rings
STOP_GRACE = 15                  # seconds a camera has to start before a stop counts as its own
GRID_RETRY = 5                   # seconds before the grid is tried again after it stopped by itself
GRID_TRIES = 3                   # tries a page gets (the server down: its stills stay)
RING_FRESH = 60                  # an older ring (missed while Kodi was off) is left alone
PAGE_IDLE = onshow.HOLD          # seconds with no key pressed before the page goes back to Home
KEPT = 2                         # stills kept per camera: the one shown and the one under it
FOLDER = 'special://temp/silocam/'
RECENT_EVERY = 30                # seconds between asks for the strip while the page shows
RECENT_DAYS = {'ring': 7, 'sighting': 7, 'motion': 2}  # older than this, a strip's item is left out


def recent_texts(recent, now):
    """The strip's texts from the server's recent: 'Doorbell 14:32', 'Person · Rear · 13:05', 'Motion · Garage ·
    Wed 15:02'; '' for what's missing or too old. Kept short: they share one row with the weather and the lock."""
    out = {}
    for slot in ('ring', 'sighting', 'motion'):
        item = (recent or {}).get(slot) or {}
        moment = item.get('at') or 0
        if not moment or now - moment > RECENT_DAYS[slot] * 86400:
            out[slot] = ''
        elif slot == 'ring':
            out[slot] = 'Doorbell %s' % dates.time_or_day(moment, now)
        else:
            out[slot] = ' · '.join(p for p in ((item.get('kind') or slot).capitalize(), item.get('name') or '',
                                               dates.time_or_day(moment, now)) if p)
    return out


def age_text(seconds):
    """A still's age as the Home app writes it: now, 4s, 3m, 2h."""
    if seconds is None:
        return ''
    seconds = int(seconds)
    if seconds < 2:
        return 'now'
    if seconds < 60:
        return '%ds' % seconds
    if seconds < 3600:
        return '%dm' % (seconds // 60)
    return '%dh' % (seconds // 3600)


def clear_stills(folder):
    """The stills a last run left in folder (KEPT prunes only the run's own, so
    each Kodi start's stayed for good): removed as the add-on starts. How many."""
    try:
        names = [name for name in os.listdir(folder) if name.endswith('.jpg')]
    except OSError:  # no folder yet
        return 0
    gone = 0
    for name in names:
        try:
            os.remove(os.path.join(folder, name))
            gone += 1
        except OSError:
            pass
    return gone


def server_address():
    return (kodi.setting('cameras_server') or '').strip().rstrip('/')


def resume_options(seconds):
    """Player.Open's resume option for a time in seconds."""
    seconds = int(seconds)
    return {'hours': seconds // 3600, 'minutes': seconds // 60 % 60, 'seconds': seconds % 60, 'milliseconds': 0}


def reopen_item(was):
    """Player.Open's item and options to start again what was playing
    (was: from playing_now)."""
    if was.get('channelid'):
        return {'channelid': was['channelid']}, {}
    options = {'resume': resume_options(was['time'])} if was.get('time', 0) > 5 else {}
    for kind in ('movieid', 'episodeid'):
        if was.get(kind):
            return {kind: was[kind]}, options
    return {'file': was['file']}, options


class Cameras(object):
    def __init__(self, monitor):
        self.monitor = monitor
        self.session = requests.Session()
        self.cameras = []          # the server's list: id, name, kind, live
        self.listed_at = 0
        self.listed_from = None
        self.refreshing = False    # the strip being asked for again
        self.door_fetching = False  # the panel's still being fetched: one at a time
        self.lock = threading.Lock()  # counter and kept: the page's tiles fetch at once
        self.counter = 0
        self.kept = {}             # camera id: its still files, newest last
        self.panel_until = 0
        self.door = None           # the camera whose ring opened the panel
        # What this module started playing: {'kind': 'grid' or 'camera', 'id', 'file', 'at', 'started'}
        self.ours = None
        self.came_back = None      # what was playing before a camera from the panel: put back after
        self.grid_tries = []       # when the grid was started on this visit to the page
        self.folder = xbmcvfs.translatePath(FOLDER)
        cleared = clear_stills(self.folder)
        if cleared:
            kodi.log('Cameras: %d stills from a last run removed' % cleared)
        # The list's properties (refresh_list's), set only when they change: the list is
        # asked for every 30 s while the page shows, and is nearly always the same.
        self.shown = Shown()

    # ----- the camera server -----

    def get(self, path, timeout=10, **params):
        reply = self.session.get(server_address() + path, params=params, timeout=timeout)
        reply.raise_for_status()
        return reply

    def refresh_list(self, force=False):
        """The cameras, as Home properties for the skin; an empty list when there's no server."""
        server = server_address()
        if not force and server == self.listed_from and time.time() - self.listed_at < LIST_EVERY:
            return self.cameras
        cameras, recent = [], None
        if server:
            try:
                listed = self.get('/cameras.json').json()
                cameras, recent = (listed.get('cameras') or [])[:MOST], listed.get('recent')
            except (requests.RequestException, ValueError) as error:
                kodi.log_warning('Cameras: no list from the camera server: %s' % error)
                cameras = self.cameras if server == self.listed_from else []
        self.cameras, self.listed_at, self.listed_from = cameras, time.time(), server
        values = {}
        for n in range(1, MOST + 1):
            camera = cameras[n - 1] if n <= len(cameras) else None
            values['cam.%d.id' % n] = camera['id'] if camera else ''
            values['cam.%d.name' % n] = camera['name'] if camera else ''
        values['cam.count'] = str(len(cameras)) if cameras else ''
        if recent is not None or not cameras:
            for slot, text in recent_texts(recent, time.time()).items():
                values['cam.recent.' + slot] = text
        self.shown.update(values)
        return cameras

    def refresh_recent(self):
        """The strip again, in the background (the page's loop doesn't wait on the server)."""
        if self.refreshing:
            return
        self.refreshing = True

        def run():
            try:
                self.refresh_list(force=True)
            finally:
                self.refreshing = False
        threading.Thread(target=run).start()

    def find(self, camera_id):
        return next((c for c in self.refresh_list() if c['id'] == camera_id), None)

    def grid_address(self):
        return server_address() + '/grid.ts'

    def fetch_still(self, camera, cached=False):
        """The camera's newest still saved to a new file: (path, age in seconds), or (None, None).
        cached: the one the server kept, without starting the camera."""
        try:
            reply = self.get('/still/%s.jpg' % camera['id'], timeout=15, **({'cached': 1} if cached else {}))
        except requests.RequestException as error:
            kodi.log_debug('Cameras: no still for %s: %s' % (camera['name'], error))
            return None, None
        try:
            age = float(reply.headers.get('X-Still-Age') or 0)
        except ValueError:
            age = None
        os.makedirs(self.folder, exist_ok=True)  # the page's tiles fetch at once: never two makedirs racing
        with self.lock:  # two fetches at once never share a name, nor delete the file shown
            self.counter += 1
            path = os.path.join(self.folder, '%s-%d.jpg' % (camera['id'], self.counter))
        with open(path, 'wb') as handle:
            handle.write(reply.content)
        with self.lock:
            kept = self.kept.setdefault(camera['id'], [])
            kept.append(path)
            gone = kept[:-KEPT]
            del kept[:-KEPT]
        for old in gone:
            try:
                os.remove(old)
            except OSError:
                pass
        return path, age

    def show_still(self, prefix, camera, cached=False, with_age=True):
        """with_age: its age too (the page's tiles show it; the panel doesn't)."""
        path, age = self.fetch_still(camera, cached)
        if path is None:
            return
        shown = kodi.get_property(prefix + '.image')
        if shown and shown != path:
            kodi.set_property(prefix + '.prev', shown)
        kodi.set_property(prefix + '.image', path)
        if with_age:
            kodi.set_property(prefix + '.age', age_text(age))

    # ----- the service's threads -----

    def watch(self):
        """The page and the panel: the grid while the page is up, the panel's stills while it is."""
        page_was_open, next_still = False, 0
        while not self.monitor.abortRequested():
            try:
                page_open = xbmc.getCondVisibility('Window.IsVisible(%d)' % PAGE)
                panel_open = xbmc.getCondVisibility('Window.IsVisible(%d)' % PANEL)
                if page_open and not page_was_open:
                    self.page_opened()
                ours = self.ours
                if ours and ours['kind'] == 'camera' and xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'):
                    ours['shown'] = True  # back on the page after this: Back from it
                if page_open and xbmc.getCondVisibility('System.IdleTime(%d)' % PAGE_IDLE):
                    # A video holds off the screensaver: a page left open would play (and the
                    # server make) the grid for good. Home stops it.
                    kodi.log('Cameras: the page was left open; back to Home')
                    xbmc.executebuiltin('ActivateWindow(Home)')
                elif page_open:
                    self.keep_grid()
                    if time.time() - self.listed_at > RECENT_EVERY:
                        self.refresh_recent()
                else:
                    self.stray_grid()
                if panel_open and self.door and not self.door_fetching and time.time() >= next_still:
                    # One still at a time: the server may hold a first one up to 10 s (the
                    # request's timeout is 15), and fetches piling up came back out of order.
                    next_still = time.time() + PANEL_EVERY
                    self.door_fetching = True
                    threading.Thread(target=self.door_still, args=(self.door,)).start()
                if panel_open and self.panel_until and time.time() > self.panel_until:
                    self.close_panel()
                page_was_open = page_open
            except Exception as error:  # never let it end the thread
                kodi.log_warning('Cameras: %s' % error)
            if self.monitor.waitForAbort(LOOK_EVERY):
                return

    def door_still(self, door):
        try:
            self.show_still('cam.door', door, with_age=False)
        finally:
            self.door_fetching = False

    def watch_rings(self):
        """Wait on the camera server's events; a ring opens the panel."""
        last = None
        while not self.monitor.abortRequested():
            try:
                if not server_address():
                    last = None
                    self.refresh_list()
                    if self.monitor.waitForAbort(30):
                        return
                    continue
                if last is None:  # where the server's events stand: rings from before aren't new
                    last = self.get('/events', after=0, wait=0).json().get('last', 0)
                    self.refresh_list(force=True)
                    continue
                answer = self.get('/events', timeout=EVENTS_WAIT + 15, after=last, wait=EVENTS_WAIT).json()
                for event in answer.get('events') or []:
                    if event.get('kind') == 'ring' and time.time() - event.get('at', 0) < RING_FRESH:
                        self.ring(event)
                last = answer.get('last', last)
                self.refresh_list()
            except Exception as error:  # never let it end the thread: no panel on a ring till Kodi restarted
                if isinstance(error, (requests.RequestException, ValueError)):
                    kodi.log_debug('Cameras: waiting for rings: %s' % error)
                else:
                    kodi.log_warning('Cameras: waiting for rings: %s' % error)
                last = None
                if self.monitor.waitForAbort(15):
                    return

    # ----- the page -----

    def kept_stills(self):
        """Recents' Cameras card, when no still has come since Kodi started: the
        ones the server kept (the doorbell's, mostly; others are only in the
        grid), without starting any camera. True when one came."""
        if any(p and os.path.exists(p) for p in (kodi.get_property('cam.%d.image' % n) for n in range(1, MOST + 1))):
            return False
        for n, camera in enumerate(self.refresh_list(), 1):
            self.show_still('cam.%d' % n, camera, cached=True, with_age=False)
        return any(kodi.get_property('cam.%d.image' % n) for n in range(1, MOST + 1))

    def page_opened(self):
        """The tiles' last stills, while the grid starts."""
        for n in range(1, MOST + 1):
            kodi.clear_property('cam.%d.image' % n)
        kodi.clear_property('cam.grid_live')
        self.grid_tries = []
        for n, camera in enumerate(self.refresh_list(force=True), 1):
            threading.Thread(target=self.show_still, args=('cam.%d' % n, camera, True)).start()

    def keep_grid(self):
        """The page is up: the grid plays behind it, unless a camera is full screen
        (Back from it comes here, and the grid starts again)."""
        if not self.cameras or xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'):
            return
        ours, now = self.ours, time.time()
        if ours and ours['kind'] == 'grid':
            return
        if ours and ours['kind'] == 'camera':
            # OK on a tile: the page shows until Kodi goes full screen with the camera. Back
            # from full screen (Skyline's stops it; Kodi's own leaves it playing behind the
            # page), or one that never started within its grace: the grid again.
            if not ours.get('shown') and now - ours['at'] < STOP_GRACE:
                return
            self.done(put_back=False)
            self.grid_tries = []
        elif xbmc.getCondVisibility('Player.HasMedia'):
            return  # something else is playing (it was started over the page): leave it
        elif self.grid_tries and (len(self.grid_tries) >= GRID_TRIES or now - self.grid_tries[-1] < GRID_RETRY):
            return  # it stopped by itself: again, a few times, not at once
        self.grid_tries.append(now)
        self.play_grid()

    def stray_grid(self):
        """The page has gone but the grid plays (Back as it connected: Home stops only what
        has started): stopped, or it would play unseen, and the server make it, for good.
        Only a grid this module started: the watch looks four times a second whenever the
        page is closed, so nothing is read then (the setting was, each time)."""
        ours = self.ours
        if not ours or ours['kind'] != 'grid':
            return
        if xbmc.getInfoLabel('Player.Filenameandpath') == ours['file']:
            kodi.log('Cameras: the grid without its page; stopped')
            xbmc.Player().stop()

    def play_grid(self):
        item = xbmcgui.ListItem(kodi.string(30289), offscreen=True)
        item.setPath(self.grid_address())
        item.getVideoInfoTag().setTitle(kodi.string(30289))
        kodi.clear_property('cam.grid_live')
        self.ours = {'kind': 'grid', 'id': '', 'file': self.grid_address(), 'at': time.time(), 'started': False}
        kodi.log('Cameras: the grid')
        xbmc.Player().play(self.grid_address(), item, windowed=True)

    # ----- the doorbell panel -----

    def ring(self, event):
        door = self.find(event.get('camera')) or {'id': event.get('camera'), 'name': event.get('name') or 'Doorbell'}
        kodi.log('Cameras: %s rang' % door['name'])
        if not kodi.setting_bool('doorbell_panel'):
            return
        self.door = door
        kodi.set_property('cam.door.id', door['id'])
        kodi.set_property('cam.door.name', door['name'])
        self.panel_until = time.time() + PANEL_SECONDS
        # Wake the screensaver (a JSON-RPC action does; it is then swallowed).
        if xbmc.getCondVisibility('System.ScreenSaverActive'):
            kodi.jsonrpc('Input.ExecuteAction', action='noop')
        if not xbmc.getCondVisibility('Window.IsVisible(%d)' % PANEL):
            xbmc.executebuiltin('ActivateWindow(%d)' % PANEL)

    def close_panel(self):
        self.panel_until = 0
        xbmc.executebuiltin('Dialog.Close(%d)' % PANEL)

    # ----- playing a camera -----

    def playing_now(self):
        """What's playing, to start again after a camera: its library id,
        channel or address, and where it was. None when nothing is."""
        players = kodi.jsonrpc('Player.GetActivePlayers') or []
        player = next((p for p in players if p.get('type') == 'video'), None)
        if not player:
            return None
        item = (kodi.jsonrpc('Player.GetItem', playerid=player['playerid'], properties=['file']) or {}).get('item') or {}
        where = kodi.jsonrpc('Player.GetProperties', playerid=player['playerid'], properties=['time']) or {}
        clock = where.get('time') or {}
        seconds = clock.get('hours', 0) * 3600 + clock.get('minutes', 0) * 60 + clock.get('seconds', 0)
        was = {'file': item.get('file') or '', 'time': seconds, 'label': item.get('label') or ''}
        kind = item.get('type')
        if kind == 'channel':
            was['channelid'] = item.get('id')
        elif kind in ('movie', 'episode') and item.get('id'):
            was[kind + 'id'] = item['id']
        return was if was['file'] or was.get('channelid') else None

    def play(self, camera_id, from_panel=False):
        """Play a camera live, full screen. From the panel: what was playing starts again after."""
        camera = self.find(camera_id) or (self.door if self.door and self.door['id'] == camera_id else None)
        if not camera or not camera.get('live'):
            self.refresh_list(force=True)
            camera = self.find(camera_id)
        if not camera or not camera.get('live'):
            kodi.notify(kodi.string(30288), heading=kodi.string(30289))
            return
        if from_panel:
            self.close_panel()
            if self.ours is None:  # the page's grid starts again by itself; a camera's own came_back stays
                self.came_back = self.playing_now()
        item = xbmcgui.ListItem(camera['name'], offscreen=True)
        item.setPath(camera['live'])
        tag = item.getVideoInfoTag()
        tag.setTitle(camera['name'])
        kodi.clear_property('cam.grid_live')
        self.ours = {'kind': 'camera', 'id': camera['id'], 'file': camera['live'], 'at': time.time(), 'started': False}
        kodi.log('Cameras: %s live%s' % (camera['name'], ', then back to %s' % self.came_back['label']
                                         if self.came_back else ''))
        xbmc.Player().play(camera['live'], item)

    def av_started(self, playing_file):
        """A picture came: ours, or something else replacing it."""
        ours = self.ours
        if not ours:
            return
        if playing_file == ours['file']:
            ours['started'] = True
            if ours['kind'] == 'grid':
                kodi.set_property('cam.grid_live', '1')
        elif ours['started'] or time.time() - ours['at'] > STOP_GRACE:
            self.done(put_back=False)  # something else is playing now

    def stopped(self, failed=False):
        """Playback stopped, ended or failed. What ours replaced stops first,
        before its picture comes: that stop isn't ours."""
        ours = self.ours
        if not ours:
            return
        if not ours['started'] and not failed and time.time() - ours['at'] < STOP_GRACE:
            return
        self.done(put_back=ours['kind'] == 'camera')

    def done(self, put_back):
        self.ours = None
        kodi.clear_property('cam.grid_live')
        was, self.came_back = self.came_back, None
        if was and put_back:
            item, options = reopen_item(was)
            kodi.log('Cameras: back to %s' % (was['label'] or json.dumps(item)))
            # Not from inside Kodi's player callback.
            threading.Timer(0.5, kodi.jsonrpc, args=('Player.Open',), kwargs={'item': item, 'options': options}).start()
