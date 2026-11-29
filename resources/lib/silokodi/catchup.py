# -*- coding: utf-8 -*-
"""Catch-up that plays the past programme, not live TV.

Some IPTV playlists (Xstream Pro's, for one) give each channel a catch-up
address that is the live one with ?utc=... added; Xtream Codes providers
that ignore it then stream live TV for any past programme. Their archive is
streaming/timeshift.php, so this rewrites each such catch-up-source in the
playlists Kodi's IPTV Simple add-on reads from a local file, whenever the
file changes, and has Kodi reload them. Logs give counts, never addresses
(they carry the provider login).

The same playlists fix every channel's stream mode as live, which keeps
IPTV Simple's timeshift from applying: channels without catch-up couldn't
be paused. They're made timeshift (catch-up channels play in catch-up mode
either way).

And Kodi never passes a live channel's audio through: it keeps pace with
the broadcast by nudging decoded audio, so a UHD channel's Dolby Atmos
(E-AC-3) reached the receiver as plain PCM 5.1. IPTV Simple's own
realtime="false" tag lets a channel pass through; it's added to UHD
channels (by name or group), where the Atmos is."""
import glob
import os
import re

import xbmc

from . import kodi

LIVE_CATCHUP = re.compile(r'catchup-source="(https?://[^/"]+)/live/([^/"]+)/([^/"]+)/(\d+)\.(?:ts|m3u8)\?utc=[^"]*"')
ARCHIVE = ('catchup-source="{0}/streaming/timeshift.php?username={1}&password={2}&stream={3}'
           '&start={{Y}}-{{m}}-{{d}}:{{H}}-{{M}}&duration={{duration:60}}"')
LIVE_MODE = '#KODIPROP:inputstream.ffmpegdirect.stream_mode=live'
TIMESHIFT_MODE = '#KODIPROP:inputstream.ffmpegdirect.stream_mode=timeshift'
GROUP = re.compile(r'group-title="([^"]*)"')
SETTING = re.compile(r'<setting id="(m3uPathType|m3uPath)"(?: default="true")?>([^<]*)</setting>')


def rewrite(text):
    """The playlist with each live-address catch-up-source made an archive
    one, each live stream mode made timeshift and each UHD channel's audio
    allowed through (realtime="false"), and how many lines were changed."""
    text, archives = LIVE_CATCHUP.subn(lambda m: ARCHIVE.format(*m.groups()), text)
    modes = text.count(LIVE_MODE)
    text, uhd = pass_uhd_audio(text)
    return text.replace(LIVE_MODE, TIMESHIFT_MODE), archives + modes + uhd


def pass_uhd_audio(text):
    """Each UHD channel's #EXTINF (UHD in its name or group, not just in an
    address) tagged realtime="false", and how many were tagged."""
    lines = text.split('\n')
    tagged = 0
    for index, line in enumerate(lines):
        if not line.startswith('#EXTINF:') or 'realtime=' in line:
            continue
        group = GROUP.search(line)
        if 'UHD' in line.rpartition(',')[2] or (group and 'UHD' in group.group(1)):
            duration, _, rest = line[len('#EXTINF:'):].partition(' ')
            lines[index] = '#EXTINF:%s realtime="false" %s' % (duration, rest)
            tagged += 1
    return '\n'.join(lines), tagged


def playlists(addon_data):
    """The local playlist files of IPTV Simple's instances (m3uPathType 0)."""
    found = []
    for path in glob.glob(os.path.join(addon_data, 'pvr.iptvsimple', 'instance-settings-*.xml')):
        try:
            with open(path, encoding='utf-8') as handle:
                settings = dict(SETTING.findall(handle.read()))
        except OSError:
            continue
        if settings.get('m3uPathType', '0') == '0' and settings.get('m3uPath'):
            found.append(settings['m3uPath'])
    return found


class Rewriter(object):
    """Checks the playlists now and then; reloads Live TV after a rewrite,
    though not while something plays (it would stop)."""

    def __init__(self):
        self.seen = {}
        self.reload_due = False

    def check(self, playing):
        for path in playlists(kodi.addon_data_dir()):
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if self.seen.get(path) == mtime:
                continue
            with open(path, encoding='utf-8', errors='surrogateescape') as handle:
                text, count = rewrite(handle.read())
            if count:
                temporary = path + '.silokodi'
                with open(temporary, 'w', encoding='utf-8', errors='surrogateescape') as handle:
                    handle.write(text)
                os.replace(temporary, path)
                self.reload_due = True
                kodi.log('Catch-up: %d playlist lines rewritten (archive, timeshift, UHD audio)' % count)
            self.seen[path] = os.path.getmtime(path)
        if self.reload_due and not playing:
            self.reload_due = False
            reload_live_tv()


def reload_live_tv(pause=8):
    """Have IPTV Simple read its playlists again: off, then on once Kodi's
    Live TV has stopped (turned on again at once, it stayed stopped)."""
    kodi.jsonrpc('Addons.SetAddonEnabled', addonid='pvr.iptvsimple', enabled=False)
    xbmc.Monitor().waitForAbort(pause)
    kodi.jsonrpc('Addons.SetAddonEnabled', addonid='pvr.iptvsimple', enabled=True)
    kodi.log('Catch-up: reloaded Live TV')


# ----- seeking (the skin's Left / Right, held, and the overlay's bar) -----

def minute_step(by, position):
    """The seconds to seek by for a step of by seconds from position (the
    picture's clock time, PVR.TimeShiftCur: "8:03:13"), landing on a whole
    minute in the step's direction; by itself when position isn't known.
    The provider's catch-up starts only on whole minutes (catchup_granularity
    60): a seek to 08:01:17 opens 08:01 and Kodi seeks again for the rest,
    reopening the same minute two or three times, ~2.5 s each, the picture
    black meanwhile; a seek to 08:02:00 opens once."""
    parts = (position or '').strip().split(':')
    if len(parts) < 2 or not all(p.isdigit() for p in parts):
        return by
    second = int(parts[-1]) if len(parts) == 3 else 0
    landing = (second + by) % 60
    return by + (60 - landing) % 60 if by > 0 else by - landing


def seek(by):
    """Seek the playing channel by about by seconds, to a whole minute."""
    import xbmc
    from . import kodi
    step = minute_step(by, xbmc.getInfoLabel('PVR.TimeShiftCur'))
    kodi.jsonrpc('Player.Seek', playerid=1, value={'seconds': step})

