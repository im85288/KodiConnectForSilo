# -*- coding: utf-8 -*-
"""A show's theme tune while its page is open, as Plex and Infuse play one.

The tune is Silo's: a theme.mp3 kept beside the show's media, through Silo's
theme playback grant. A theme never interrupts what the viewer is playing,
and stops when the show's page closes (a video started from the page
replaces it anyway).

Kodi opens what it plays on its main thread, which also draws the page: a
network address held the page up until the server answered. So a theme is
fetched into a small cache first and played from there, once the page has
drawn its episodes; it then starts at once on every later visit."""
import os
import threading
import time

import xbmc
import xbmcgui

PAGE = 'Window.IsVisible(movieinformation)'
PAGE_WAIT = 3.0  # how long a theme waits for the page it was asked for to open
# The page has drawn this show's episodes (Skyline's rail: a show page's list 61,
# an episode page's 64), or long enough has passed. Starting audio re-opens the
# SHIELD's sound output, which stalls the screen a moment: on a page still
# loading that held it up. The page is reused, so the rail must hold this
# show's episodes, not the last show's.
SHOW_RAIL, EPISODE_RAIL = 61, 64
DRAWN_WAIT = 6.0
KEEP = 40  # themes kept (about 1.2 MB each), the most recently played
AUDIO = ('.mp3', '.m4a')
START_WAIT = 5.0  # seconds for Kodi to start the tune before its lowered volume goes back anyway


class ThemePlayer(object):
    def __init__(self, enabled, folder, log=None, volume=lambda: 100, mixer=None):
        self.enabled = enabled
        self.folder = folder
        self.log = log or (lambda message: None)
        # The tune's loudness, a percentage of Kodi's volume (the theme_volume
        # setting). Kodi has one volume, so it's lowered while the tune plays
        # and put back as it stops or anything else starts (restore_volume).
        self.volume = volume
        self.mixer = mixer or KodiVolume()
        self.restore_to = None
        self.missing = set()  # shows Silo has no theme for (asked again after a restart)
        self.url = None
        self.asked_at = 0.0  # when Kodi was asked to play it
        self.heard = False   # seen playing since (tick)
        self.player = xbmc.Player()
        self.lock = threading.Lock()

    def offer(self, show_id, download, show='', rail=SHOW_RAIL):
        """A show's page (or one of its episodes') is opening: play the show's
        theme, if it has one, in the background. download: a function giving
        Silo's tune as (bytes, extension), or None when the show has none.
        show: the show's title, rail: the page's episode list, which the
        theme waits for."""
        if not show_id or not self.enabled():
            return
        thread = threading.Thread(target=self._start, args=(show_id, download, show, rail), name='silokodi-theme')
        thread.daemon = True
        thread.start()

    def fetch(self, show_id, download):
        """The show's theme as a local file (fetched once), or None when it has none."""
        if show_id in self.missing:
            return None
        key = 'silo-%s' % show_id
        path = self.cached(key)
        if path:
            return path
        try:
            tune = download()
        except Exception as error:  # Silo's grant or audio failed: asked again next time
            self.log('Theme unavailable: %s' % error)
            return None
        if not tune:
            self.missing.add(show_id)
            return None
        return self.save(key, tune)

    def cached(self, key):
        for extension in AUDIO:
            path = os.path.join(self.folder, key + extension)
            if os.path.exists(path):
                os.utime(path, None)  # recently played: kept longest
                return path
        return None

    def save(self, key, tune):
        content, extension = tune
        if not os.path.isdir(self.folder):
            os.makedirs(self.folder)
        path = os.path.join(self.folder, key + extension)
        with open(path + '.part', 'wb') as handle:
            handle.write(content)
        os.rename(path + '.part', path)
        self.prune()
        return path

    def prune(self):
        files = sorted((os.path.getmtime(os.path.join(self.folder, name)), name)
                       for name in os.listdir(self.folder) if name.endswith(AUDIO))
        for _, name in files[:-KEEP]:
            os.remove(os.path.join(self.folder, name))

    def _start(self, show_id, download, show='', rail=SHOW_RAIL):
        path = self.fetch(show_id, download)
        if path and path == self.url and self.playing_ours():
            return  # still playing (back on the same show's page)
        if not path:
            self.stop()  # another show's theme shouldn't run on under this one
            return
        if not self.wait_for(PAGE, PAGE_WAIT):
            return
        self.wait_for_rail(show, rail)
        with self.lock:
            if not xbmc.getCondVisibility(PAGE):
                return
            if self.player.isPlaying() and not self.playing_ours():
                return  # the viewer's own playback
            # Known as ours before Kodi starts it (play() only asks): the
            # service's player hears of it starting too (owns), and the tick
            # mustn't put the volume back before Kodi reports it playing.
            self.url, self.asked_at, self.heard = path, time.time(), False
            self.lower_volume()
            self.player.play(path, xbmcgui.ListItem('Theme'), True)

    @staticmethod
    def wait_for_rail(show, rail):
        """Until the page's rail lists this show's episodes (DRAWN_WAIT at most)."""
        deadline = time.time() + DRAWN_WAIT
        label = 'Container(%d).ListItem.TVShowTitle' % rail
        while time.time() < deadline:
            shown = xbmc.getInfoLabel(label)
            if shown and (not show or shown.lower() == show.lower()):
                time.sleep(0.4)  # drawn, then the tune
                return True
            time.sleep(0.2)
        return False

    @staticmethod
    def wait_for(condition, seconds):
        deadline = time.time() + seconds
        while not xbmc.getCondVisibility(condition):
            if time.time() > deadline:
                return False
            time.sleep(0.2)
        return True

    def playing_ours(self):
        try:
            return bool(self.url) and self.player.isPlayingAudio() and self.player.getPlayingFile() == self.url
        except RuntimeError:
            return False

    def owns(self, path):
        """Whether a file Kodi plays (Player.FilenameAndPath) is the tune.
        Kodi tells every player object a playback started or stopped, the
        service's too: for the tune itself it put the lowered volume straight
        back, and its stop counted as the viewer's playback ending."""
        return bool(self.url and path) and (path == self.url or os.path.basename(path) == os.path.basename(self.url))

    def tick(self):
        """Called by the service about every second: the page has closed, or the tune ended."""
        if self.url and not xbmc.getCondVisibility(PAGE):
            self.stop()
        elif self.restore_to is not None:
            if self.playing_ours():
                self.heard = True
            elif self.heard or time.time() - self.asked_at >= START_WAIT:
                self.restore_volume()  # it ended, or never started

    def stop(self):
        with self.lock:
            if self.playing_ours():
                self.player.stop()
            self.url = None
            self.restore_volume()

    def lower_volume(self):
        percent = max(0, min(100, int(self.volume() or 100)))
        if percent >= 100 or self.restore_to is not None:
            return
        current = self.mixer.get()
        if current is None:
            return
        self.restore_to = current
        self.mixer.set(int(round(current * percent / 100.0)))

    def restore_volume(self):
        """Kodi's volume as it was before the tune (the service calls this as any playback starts)."""
        if self.restore_to is not None:
            restore, self.restore_to = self.restore_to, None
            self.mixer.set(restore)


class KodiVolume(object):
    """Kodi's volume, 0-100, through JSON-RPC."""

    @staticmethod
    def call(method, **params):
        import json
        answer = json.loads(xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method,
                                                            'params': params})))
        return answer.get('result')

    def get(self):
        try:
            return int((self.call('Application.GetProperties', properties=['volume']) or {}).get('volume'))
        except (TypeError, ValueError):
            return None

    def set(self, value):
        self.call('Application.SetVolume', volume=int(value))
