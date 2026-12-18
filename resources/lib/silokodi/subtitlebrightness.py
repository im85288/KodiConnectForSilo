# -*- coding: utf-8 -*-
"""Subtitle brightness by dynamic range, as Silo's apps dim subtitles
(playback.subtitle_brightness, settings revision 32): a percentage each for
SDR, HDR and Dolby Vision, set for the profile or this device in Silo, so
white text doesn't glare on a bright HDR picture.

Kodi has one subtitle text colour (subtitles.colorpick). As a title starts,
the viewer's own colour is scaled by the percentage for what Kodi plays
(VideoPlayer.HdrType), and put back when playback stops. The viewer's colour
is kept in a file while dimmed, so a crash or power cut mid-film still gets
it back at the next start. Text subtitles only: Kodi draws a picture-based
track (PGS, VobSub) as it comes.
"""
import json
import os
import threading
import time

import xbmc

from . import fileio, kodi

SETTING = 'playback.subtitle_brightness'
KODI_COLOUR = 'subtitles.colorpick'
SAVED = 'subtitle_colour.json'  # the viewer's own colour while a dimmed one is set
WAIT_SECONDS = 5  # at most, for Kodi to report what it plays
LOWEST = 10  # Silo's own floor


def dynamic_range(hdr_type):
    """Silo's key for what Kodi plays: Kodi's VideoPlayer.HdrType is
    dolbyvision, hdr10, hdr10plus or hlg, empty for SDR."""
    hdr_type = (hdr_type or '').strip().lower()
    if hdr_type == 'dolbyvision':
        return 'dolbyVision'
    return 'hdr' if hdr_type else 'sdr'


def percent(values, key):
    """The percentage for a range (100 when unset or out of Silo's bounds)."""
    try:
        value = int((values or {}).get(key))
    except (TypeError, ValueError):
        return 100
    return value if LOWEST <= value <= 100 else 100


def dimmed(colour, value):
    """An AARRGGBB colour with its red, green and blue scaled to value %."""
    colour = (colour or '').strip().upper()
    if len(colour) != 8 or value >= 100:
        return colour
    try:
        channels = [int(colour[i:i + 2], 16) for i in (0, 2, 4, 6)]
    except ValueError:
        return colour
    alpha, rgb = channels[0], channels[1:]
    return '%02X' % alpha + ''.join('%02X' % int(c * value / 100.0 + 0.5) for c in rgb)


def _saved_path():
    return os.path.join(kodi.profile_dir(), SAVED)


def _saved():
    try:
        with open(_saved_path()) as handle:
            return json.load(handle).get('colour') or ''
    except (IOError, OSError, ValueError):
        return ''


def _save(colour):
    # Written whole, then swapped in (fileio): a power cut mid-write left an
    # empty file, so the viewer's colour was lost and the dimmed one stayed.
    try:
        fileio.write_json(_saved_path(), {'colour': colour})
        return True
    except (IOError, OSError) as error:
        kodi.log_warning('Subtitle brightness: could not keep the colour: %s' % error)
        return False


def _forget():
    try:
        os.remove(_saved_path())
    except OSError:
        pass


def kodi_colour():
    return (kodi.jsonrpc('Settings.GetSettingValue', setting=KODI_COLOUR) or {}).get('value') or ''


def set_kodi_colour(colour):
    kodi.jsonrpc('Settings.SetSettingValue', setting=KODI_COLOUR, value=colour)


# apply's thread and the stop's restore take turns; each start and stop moves
# the generation on, so an apply that loses the race to a stop does nothing.
_lock = threading.Lock()
_generation = [0]


def _next_generation():
    with _lock:
        _generation[0] += 1
        return _generation[0]


def restore():
    """Playback stopped (or the service starts after a crash): the viewer's
    own colour back, if a dimmed one is set."""
    _next_generation()
    with _lock:
        colour = _saved()
        if not colour:
            return False
        set_kodi_colour(colour)
        _forget()
    kodi.log('Subtitle brightness: colour back to %s' % colour)
    return True


def target(values, hdr_type, own):
    """(the colour to set, the range, its percentage) for a title."""
    key = dynamic_range(hdr_type)
    value = percent(values, key)
    return dimmed(own, value), key, value


def apply(client, wait=WAIT_SECONDS):
    """A title starts: Silo's brightness for its dynamic range, on Kodi's
    subtitle colour. Nothing when Silo has none below 100 for this device."""
    mine = _next_generation()

    def run():
        try:
            answer = client.get('/settings/values/effective', keys=SETTING)
        except Exception as error:  # Silo unreachable or older than revision 32
            kodi.log_debug('Subtitle brightness: not read (%s)' % error)
            return
        values = next((item.get('value') for item in answer.get('items') or []
                       if item.get('key') == SETTING), None) or {}
        hdr_type = ''
        for _ in range(int(wait * 2)):
            if xbmc.getCondVisibility('Player.HasVideo'):
                hdr_type = xbmc.getInfoLabel('VideoPlayer.HdrType')
                if hdr_type or xbmc.getInfoLabel('VideoPlayer.VideoResolution'):
                    break
            time.sleep(0.5)
        with _lock:
            if mine != _generation[0] or not xbmc.getCondVisibility('Player.HasVideo'):
                return  # stopped (or the next title started) meanwhile
            own = _saved() or kodi_colour()
            colour, key, value = target(values, hdr_type, own)
            if colour == kodi_colour():
                return  # as it should be
            if value < 100:
                if not _saved() and not _save(own):
                    return  # dimming without a note of the viewer's colour couldn't be undone
            else:
                _forget()
            set_kodi_colour(colour)
        kodi.log('Subtitle brightness: %d%% for %s (%s)' % (value, key, colour))
    return kodi.background('subtitle-brightness', run)

