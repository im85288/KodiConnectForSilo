# -*- coding: utf-8 -*-
"""Multiview: two to four TV channels at once, as Sky's Multiview, on
Skyline's Multiview page (window PAGE: the TV page's Multiview button).

Kodi plays one video at a time, so the IPTV playlist server makes one (the
homelab's is the dmb repo's iptv-playlist/multiview.py): it tiles the chosen
channels into one 3840x2160 picture, side by side or Spotlight (the first
big, the others down its right), with one channel's sound, switched while it
plays. Its address is the playlist's: IPTV Simple's remote playlist URL less
its file (.../live.m3u), so there's no setting.

- The page plays the picture in its video window, the whole screen, and draws
  each channel's name and the focus over its tile. The sound follows the focus
  onto a tile (the skin sets silo.mv.focus; the service tells the server). OK on
  one of Spotlight's small tiles makes it the big one, its sound and the focus
  with it. OK on any other tile
  plays that channel full screen: the server first lets its connections go (the
  account allows one a tile, and the channel needs one more). Back from it
  comes back to the page, and the picture starts again.
- Up from the tiles: Channels (choose 2 to as many as the account's
  connections, at most 4; any of the guide's channels), Side by side and
  Spotlight (the focused channel big).
- Home properties for the skin: silokodi.mv.on (the server has Multiview, so the
  TV page's button shows; asked at start and every CHECK_EVERY), .count (2-4,
  else empty), .shape
  (side2..side4, spot2..spot4), .layout (side or spotlight), .most, .sound
  (the tile heard, from 1), .live (the picture is up), .note (what's happening,
  or why there's no picture), and silokodi.mv.<n>.name / .now / .logo.

The picture plays through inputstream.ffmpegdirect in timeshift mode, as the
playlist's channels do: a change of channels, layout or Spotlight's big tile
starts the server's picture again (under a second; a new channel a few), and
Kodi's own player stalled for minutes on that. It isn't
a channel: Kodi would keep it among the recent ones.
"""
import threading
import time

import requests
import xbmc
import xbmcgui

from . import kodi

PAGE = 1179              # Skyline's Multiview page
MOST = 4                 # tiles at most (the server's MOST)
LAYOUTS = ('side', 'spotlight')
LOOK_EVERY = 0.25        # seconds between looks at the page
PLAYLIST = 'live.m3u'    # the playlist server's playlist: IPTV Simple's remote playlist's file
CHECK_EVERY = 1800       # seconds between asks whether the server has Multiview (mv.on)
STOP_GRACE = 15          # seconds a channel has to start before a stop counts as its own
RETRY = 5                # seconds before the picture is tried again after it stopped by itself
TRIES = 3                # tries a visit to the page gets
RELEASE_WAIT = 30        # seconds the server may take to let its connections go
STOP_WAIT = 5            # seconds Kodi's player may take to stop the picture
# Skyline's channel list (build_multiview.py): Kodi's own multiple choice can't stop at a number.
PICKER = 'SiloMultiviewPick.xml'
PICK_LIST, PICK_DONE = 50, 60
PLAYED = '/play/multiview.ts'
# Skyline's page (build_multiview.py): a layout's tile n is TILE_BASE + 4 * its place in SHAPES + n - 1.
SHAPES = ('side2', 'side3', 'side4', 'spot2', 'spot3', 'spot4')
TILE_BASE, CHANNELS_BUTTON = 6201, 6241


def server_address():
    """The IPTV playlist server (http://host:port), from IPTV Simple's remote
    playlist (its .../live.m3u); '' for any other playlist: a file, or a
    provider's own address, which is never asked about Multiview."""
    from . import tvrows
    playlist, _ = tvrows.sources(kodi.addon_data_dir())
    if not playlist or not playlist.startswith(('http://', 'https://')):
        return ''
    folder, name = playlist.split('?')[0].rsplit('/', 1)
    return folder if name == PLAYLIST else ''


def shape(layout, count):
    """The skin's name for a layout of count tiles: side2..side4, spot2..spot4; '' under 2."""
    if count < 2:
        return ''
    return '%s%d' % ('spot' if layout == 'spotlight' else 'side', min(count, MOST))


def toggled(picked, key, most):
    """The channels picked (keys) once key is ticked or unticked, and a note: a tick
    past most is refused."""
    if key in picked:
        return [k for k in picked if k != key], ''
    if len(picked) >= most:
        return list(picked), 'Up to %d channels: untick one first' % most
    return list(picked) + [key], ''


def counted(picked, most):
    return '%d of %d chosen' % (len(picked), most)


class Picker(xbmcgui.WindowXMLDialog):
    """Skyline's channel list for Multiview (SiloMultiviewPick.xml): a tick for each
    chosen channel, 2 to most of them; Done answers (self.answer), Back leaves it None."""

    def setup(self, items, keys, picked, most):
        self.items, self.keys, self.picked, self.most, self.answer = items, keys, list(picked), most, None

    def onInit(self):
        self.setProperty('heading', 'Choose up to %d channels' % self.most)
        listing = self.getControl(PICK_LIST)
        listing.reset()
        for item, key in zip(self.items, self.keys):
            item.select(key in self.picked)
        listing.addItems(self.items)
        self.say()
        self.setFocusId(PICK_LIST)

    def say(self, note=''):
        self.setProperty('count', counted(self.picked, self.most))
        self.setProperty('note', note)

    def onClick(self, control_id):
        if control_id == PICK_LIST:
            listing = self.getControl(PICK_LIST)
            position = listing.getSelectedPosition()
            if not 0 <= position < len(self.keys):
                return
            key = self.keys[position]
            self.picked, note = toggled(self.picked, key, self.most)
            listing.getSelectedItem().select(key in self.picked)
            self.say(note)
        elif control_id == PICK_DONE:
            if len(self.picked) < 2:
                self.say('Choose at least 2 channels')
                return
            self.answer = list(self.picked)
            self.close()


def ask_channels(items, keys, picked, most):
    """The keys ticked in Skyline's channel list (Done), or None (Back). Without the
    list (another skin): Kodi's multiple choice, asked again until it's 2 to most."""
    try:
        picker = Picker(PICKER, kodi.addon().getAddonInfo('path'), 'Default', '1080i')
    except Exception as error:  # the skin hasn't the file
        kodi.log_warning('Multiview: no channel list (%s); Kodi\'s own instead' % error)
        picker = None
    if picker is not None:
        picker.setup(items, keys, picked, most)
        picker.doModal()
        answer = picker.answer
        del picker
        return answer
    preselect = [keys.index(k) for k in picked if k in keys]
    while True:
        chosen = xbmcgui.Dialog().multiselect('Choose 2 to %d channels' % most, items,
                                              preselect=preselect, useDetails=True)
        if chosen is None:
            return None
        if 2 <= len(chosen) <= most:
            return [keys[n] for n in chosen]
        kodi.notify('Choose 2 to %d channels' % most, heading='Multiview')
        preselect = chosen


def tile_control(name, n):
    """The page's control for tile n (from 1) of a layout (shape()'s name); None if there's none."""
    if name not in SHAPES or not 1 <= n <= int(name[-1]):
        return None
    return TILE_BASE + 4 * SHAPES.index(name) + n - 1


def tiles_of(status, kodi_channels):
    """The chosen channels in the picture's order: [{'key', 'name', 'now',
    'channelid', 'logo'}] (channelid None for one Kodi doesn't have)."""
    by_key = {c.get('key'): c for c in status.get('channels') or []}
    by_name = {c.get('label'): c for c in kodi_channels}
    out = []
    for key in status.get('chosen') or []:
        channel = by_key.get(key)
        if not channel:
            continue
        mine = by_name.get(channel.get('name')) or {}
        out.append({'key': key, 'name': channel.get('name') or key, 'now': channel.get('now') or '',
                    'channelid': mine.get('channelid'), 'logo': mine.get('icon') or ''})
    return out[:MOST]


def ordered(chosen, picked):
    """The new choice's order: channels already chosen keep their places, new ones after."""
    return [k for k in chosen if k in picked] + [k for k in picked if k not in chosen]


def change_wait(before, after):
    """Seconds the picture takes to show a change from before to after, each
    (layout, channel keys in tile order): the server switches the sound, and
    Side by side's order, at once; starts its picture again for a layout or
    Spotlight's big tile (under a second); opens a new channel first (a few
    seconds). 0: at once."""
    if sorted(before[1]) != sorted(after[1]):
        return 6
    if before[0] != after[0] or (after[0] == 'spotlight' and before[1] != after[1]):
        return 2
    return 0


def spotlit(keys, focus):
    """keys with the focused tile's channel (focus: from 1) first: Spotlight's big one."""
    if not 1 <= focus <= len(keys):
        return list(keys)
    return [keys[focus - 1]] + [k for n, k in enumerate(keys) if n != focus - 1]


def kodi_channels():
    answer = kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv',
                          properties=['icon', 'channelnumber', 'hidden']) or {}
    return answer.get('channels') or []


class Multiview(object):
    def __init__(self, monitor):
        self.monitor = monitor
        self.status = {}
        self.tiles = []
        # What this module started: {'kind': 'picture' or 'channel', 'file', 'at', 'started', 'shown', 'waiting'}
        self.ours = None
        self.tries = []          # when the picture was started on this visit to the page
        self.heard = ''          # the focus last told to the server
        self.picking = False
        self.checked = 0         # when the server was last asked whether it has Multiview

    # ----- the playlist server -----

    def check(self):
        """mv.on: the server answers for Multiview (Skyline shows its TV page button only then)."""
        self.checked = time.time()
        if not server_address():
            kodi.clear_property('mv.on')
            return
        try:
            on = 'tiles' in self.call('/multiview.json', timeout=5)
        except (requests.RequestException, ValueError):
            on = False
        if on:
            kodi.set_property('mv.on', '1')
        else:
            kodi.clear_property('mv.on')

    def call(self, path, timeout=10, post=False, **form):
        """GET or POST (post, or a form) the server; its JSON. A refused choice is {'error': ...}."""
        server = server_address()
        if not server:
            raise requests.RequestException('Live TV has no playlist server')
        if post or form:
            reply = requests.post(server + path, data=form, timeout=timeout)
        else:
            reply = requests.get(server + path, timeout=timeout)
        if reply.status_code == 400:
            return reply.json()
        reply.raise_for_status()
        return reply.json()

    def picture_address(self):
        return server_address() + PLAYED

    def refresh(self):
        """The server's choice, as the skin's properties; False when there's no server."""
        try:
            status = self.call('/multiview.json')
        except (requests.RequestException, ValueError) as error:
            kodi.log_warning('Multiview: no answer from the playlist server: %s' % error)
            self.publish({})
            kodi.set_property('mv.note', 'Multiview needs Live TV from the IPTV playlist server')
            kodi.clear_property('mv.on')
            return False
        kodi.set_property('mv.on', '1')
        self.publish(status)
        return True

    def publish(self, status):
        self.status = status
        self.tiles = tiles_of(status, kodi_channels() if status else [])
        count = len(self.tiles) if len(self.tiles) >= 2 else 0
        layout = status.get('layout') if status.get('layout') in LAYOUTS else 'side'
        kodi.set_property('mv.count', str(count) if count else '')
        kodi.set_property('mv.shape', shape(layout, count))
        kodi.set_property('mv.layout', layout)
        kodi.set_property('mv.most', str(status.get('tiles') or ''))
        kodi.set_property('mv.sound', str(int(status.get('audio') or 0) + 1) if count else '')
        for n in range(1, MOST + 1):
            tile = self.tiles[n - 1] if n <= count else {}
            kodi.set_property('mv.%d.name' % n, tile.get('name', ''))
            kodi.set_property('mv.%d.now' % n, tile.get('now', ''))
            kodi.set_property('mv.%d.logo' % n, tile.get('logo', ''))
        if status and not count:
            kodi.set_property('mv.note', 'Choose 2 to %s channels' % (status.get('tiles') or MOST))
        elif count:
            kodi.clear_property('mv.note')

    # ----- the service's thread -----

    def watch(self):
        """The page: the picture while it's up, the sound with the focus."""
        was_open = False
        while not self.monitor.abortRequested():
            try:
                is_open = xbmc.getCondVisibility('Window.IsVisible(%d)' % PAGE)
                if is_open and not was_open:
                    self.opened()
                elif not is_open and time.time() - self.checked >= CHECK_EVERY:
                    self.checked = time.time()
                    kodi.background('multiview-check', self.check)
                ours = self.ours
                if ours and ours['kind'] == 'channel' and xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'):
                    ours['shown'] = True  # back on the page after this: Back from it
                if is_open:
                    self.keep_picture()
                    self.follow_focus()
                else:
                    self.stray_picture()
                was_open = is_open
            except Exception as error:  # never let it end the thread
                kodi.log_warning('Multiview: %s' % error)
            if self.monitor.waitForAbort(LOOK_EVERY):
                return

    # ----- the page -----

    def opened(self):
        kodi.clear_property('mv.live')
        self.tries, self.heard = [], ''
        if self.refresh() and len(self.tiles) >= 2 and xbmc.getCondVisibility('Control.HasFocus(%d)' % CHANNELS_BUTTON):
            # The page opened before its layout was known (the skin then starts on Channels): the tile
            # focused last time, else the first.
            last = xbmc.getInfoLabel('Window(Home).Property(silo.mv.last)')
            control = tile_control(kodi.get_property('mv.shape'), int(last) if last.isdigit() else 1) \
                or tile_control(kodi.get_property('mv.shape'), 1)
            xbmc.executebuiltin('SetFocus(%d)' % control)
        if self.status and len(self.tiles) < 2 and not self.picking:
            kodi.background('multiview-pick', self.pick)  # nothing chosen yet: the channels first
        elif len(self.tiles) >= 2 and not (self.ours and self.ours['kind'] == 'channel'):
            # Opened over what was playing (the TV page's channel): the picture takes its place.
            self.tries.append(time.time())
            self.play_picture()

    def keep_picture(self):
        """The page is up: the picture plays behind it, unless a channel is full
        screen (Back from it comes here, and the picture starts again)."""
        if len(self.tiles) < 2 or self.picking or xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)'):
            return
        ours, now = self.ours, time.time()
        if ours and ours['kind'] == 'picture':
            return
        if ours and ours['kind'] == 'channel':
            if ours.get('waiting') or (not ours.get('shown') and now - ours['at'] < STOP_GRACE):
                return
            self.done()
            self.tries = []
        elif xbmc.getCondVisibility('Player.HasMedia'):
            return  # something else was started over the page: leave it
        elif self.tries and (len(self.tries) >= TRIES or now - self.tries[-1] < RETRY):
            return  # it stopped by itself: again, a few times, not at once
        self.tries.append(now)
        self.play_picture()

    def stray_picture(self):
        """The page has gone (Back) but the picture plays: stopped, and the
        server told to let its connections go at once (the next channel needs one)."""
        if self.ours and self.ours['kind'] == 'picture':
            kodi.log('Multiview: the page has gone; picture stopped')
            self.done()
            kodi.background('multiview-release', self.let_go)

    def let_go(self):
        self.stop_picture()
        self.release()

    def stop_picture(self):
        """Stop the picture and wait (STOP_WAIT at most) until Kodi's player has let it go,
        before the server is told to release: Kodi, told to reconnect, asks for the picture
        again when its stream ends while it still plays, and that starts FFmpeg again."""
        if xbmc.getInfoLabel('Player.Filenameandpath') != self.picture_address():
            return
        xbmc.Player().stop()
        until = time.time() + STOP_WAIT
        while xbmc.getCondVisibility('Player.HasMedia') and time.time() < until:
            if self.monitor.waitForAbort(0.1):
                return

    def play_picture(self):
        address = self.picture_address()
        item = xbmcgui.ListItem('Multiview', offscreen=True)
        item.setPath(address)
        item.setMimeType('video/mp2t')
        item.setContentLookup(False)
        item.setProperty('inputstream', 'inputstream.ffmpegdirect')
        item.setProperty('inputstream.ffmpegdirect.is_realtime_stream', 'false')
        item.setProperty('inputstream.ffmpegdirect.stream_mode', 'timeshift')
        item.getVideoInfoTag().setTitle('Multiview')
        kodi.clear_property('mv.live')
        kodi.set_property('mv.note', 'Starting Multiview…')
        self.ours = {'kind': 'picture', 'file': address, 'at': time.time(), 'started': False}
        kodi.log('Multiview: the picture (%s)' % ', '.join(t['name'] for t in self.tiles))
        xbmc.Player().play(address, item, windowed=True)

    def follow_focus(self):
        """The sound follows the focus onto a tile (silo.mv.focus: the skin sets it on a
        tile's focus and clears it on the buttons', which keep the sound where it is)."""
        focus = xbmc.getInfoLabel('Window(Home).Property(silo.mv.focus)')
        if not focus.isdigit() or int(focus) > len(self.tiles):
            self.heard = ''
            return
        if focus == self.heard:
            return
        self.heard = focus
        if focus == kodi.get_property('mv.sound'):
            return
        kodi.set_property('mv.sound', focus)
        kodi.background('multiview-sound', self.tell_sound, int(focus))

    def tell_sound(self, n):
        try:
            self.call('/multiview/audio', n=str(n - 1))
        except (requests.RequestException, ValueError) as error:
            kodi.log_warning('Multiview: sound not switched: %s' % error)

    # ----- the page's buttons -----

    def pick(self):
        """Channels: any of the guide's, 2 to as many as the account allows."""
        if self.picking:
            return
        self.picking = True
        try:
            if not self.refresh():
                return
            status = self.status
            most = int(status.get('tiles') or 2)
            choices = status.get('channels') or []
            chosen = status.get('chosen') or []
            logos = {c.get('label'): c.get('icon') or '' for c in kodi_channels()}
            items = []
            for channel in choices:
                item = xbmcgui.ListItem(channel.get('name') or '', channel.get('now') or '', offscreen=True)
                logo = logos.get(channel.get('name'), '')
                if logo:
                    item.setArt({'icon': logo, 'thumb': logo})
                items.append(item)
            keys = [c.get('key') for c in choices]
            picked = ask_channels(items, keys, [k for k in chosen if k in keys], most)
            if picked is None:
                return
            wanted = ordered(chosen, [k for k in keys if k in picked])  # new ones in the guide's order
            if wanted == chosen:
                return
            self.choose(keys=','.join(wanted))
        finally:
            self.picking = False

    def set_layout(self, layout):
        """Side by side or Spotlight (the focused channel big; again on Spotlight: the newly focused one)."""
        if layout not in LAYOUTS or len(self.tiles) < 2:
            return
        keys = [t['key'] for t in self.tiles]
        if layout == 'spotlight':
            focus = xbmc.getInfoLabel('Window(Home).Property(silo.mv.last)')
            keys = spotlit(keys, int(focus) if focus.isdigit() else 1)
        if layout == self.status.get('layout') and keys == [t['key'] for t in self.tiles]:
            return
        self.choose(keys=','.join(keys), layout=layout)

    def choose(self, **form):
        before = (self.status.get('layout'), list(self.status.get('chosen') or []))
        try:
            answer = self.call('/multiview/set', **form)
        except (requests.RequestException, ValueError) as error:
            kodi.notify('No answer from the playlist server', heading='Multiview')
            kodi.log_warning('Multiview: choice not sent: %s' % error)
            return
        if answer.get('error'):
            kodi.notify(answer['error'], heading='Multiview')
            return
        self.publish(answer)  # the server keeps the sound with its channel, wherever its tile is now
        wait = change_wait(before, (answer.get('layout'), list(answer.get('chosen') or [])))
        if wait and self.ours and self.ours['kind'] == 'picture':
            # The server starts its picture again; Kodi plays straight on.
            kodi.set_property('mv.note', 'Changing…')
            threading.Timer(wait, self.clear_note, args=('Changing…',)).start()

    @staticmethod
    def clear_note(text):
        if kodi.get_property('mv.note') == text:
            kodi.clear_property('mv.note')

    def full(self, n):
        """OK on tile n (from 1): Spotlight's small tile becomes the big one; the big
        one (any in Side by side) full screen, once the server has let its connections go."""
        if self.status.get('layout') == 'spotlight' and 2 <= n <= len(self.tiles):
            return self.swap_in(n)
        tile = self.tiles[n - 1] if 1 <= n <= len(self.tiles) else None
        if not tile or not tile.get('channelid'):
            kodi.notify('Not one of Kodi\'s TV channels', heading='Multiview')
            return
        kodi.log('Multiview: %s full screen' % tile['name'])
        self.ours = {'kind': 'channel', 'file': '', 'at': time.time(), 'started': False, 'shown': False,
                     'waiting': True}
        kodi.set_property('mv.note', 'Opening %s…' % tile['name'])
        kodi.clear_property('mv.live')
        self.stop_picture()
        self.release()
        self.ours.update(at=time.time(), waiting=False)
        kodi.clear_property('mv.note')
        kodi.jsonrpc('Player.Open', item={'channelid': int(tile['channelid'])})

    def swap_in(self, n):
        """Spotlight's tile n (from 2) the big one, its sound with it, and the focus on it there."""
        keys = spotlit([t['key'] for t in self.tiles], n)
        kodi.log('Multiview: %s big' % self.tiles[n - 1]['name'])
        self.choose(keys=','.join(keys), layout='spotlight', audio='0')
        control = tile_control(kodi.get_property('mv.shape'), 1)
        if control:
            xbmc.executebuiltin('SetFocus(%d)' % control)

    def release(self):
        try:
            answer = self.call('/multiview/release', timeout=RELEASE_WAIT, post=True)
            kodi.log('Multiview: connections let go (%s of %s in use)' % (answer.get('in_use'), answer.get('allowed')))
        except (requests.RequestException, ValueError) as error:
            kodi.log_warning('Multiview: connections not let go: %s' % error)

    # ----- Kodi's player -----

    def av_started(self, playing_file):
        ours = self.ours
        if not ours:
            return
        if ours['kind'] == 'picture' and playing_file == ours['file']:
            ours['started'] = True
            kodi.set_property('mv.live', '1')
            if kodi.get_property('mv.note') == 'Starting Multiview…':
                kodi.clear_property('mv.note')
        elif ours['kind'] == 'channel' and not ours.get('waiting'):
            ours['started'] = True
        elif ours['started'] or time.time() - ours['at'] > STOP_GRACE:
            self.done()  # something else is playing now

    def stopped(self, failed=False):
        """Playback stopped, ended or failed. What ours replaced stops first,
        before its picture comes: that stop isn't ours."""
        ours = self.ours
        if not ours or ours.get('waiting'):
            return
        if not ours['started'] and not failed and time.time() - ours['at'] < STOP_GRACE:
            return
        if ours['kind'] == 'channel':
            self.tries = []  # Back from it: the picture again at once
        self.done()

    def done(self):
        self.ours = None
        kodi.clear_property('mv.live')
