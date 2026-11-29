# -*- coding: utf-8 -*-
"""From the beginning (the Menu key in Live TV, as Sky's red button): a
programme already under way, or finished, played from its start without
tuning to the live channel first (no spoilers): the banner's programme, the
one on now on the channel shown or playing, or the guide's.

BBC channels play from BBC iPlayer first (iplayer.py: the programme's
episode, its simulcast while it's on, through iPlayer WWW), then the
provider's catch-up; other channels from the provider's catch-up."""
import time

from . import banner, kodi

NEAR = 90  # seconds between a programme's start and the one asked for


def startable(channel, iplayer_channel=None):
    """Whether a channel's programmes can start from the beginning: its
    catch-up, or BBC iPlayer for a BBC channel."""
    if not channel:
        return False
    if channel.get('hasarchive'):
        return True
    from . import iplayer
    on_iplayer = iplayer.on_iplayer(channel.get('label') or '') if iplayer_channel is None else iplayer_channel
    return bool(on_iplayer) and iplayer.installed()


def programme(shows, start=None, now=None):
    """The programme that started at start (epoch seconds), else the one on now."""
    now = now or time.time()
    if start is not None:
        return min((s for s in shows if abs(s['start'] - start) <= NEAR), key=lambda s: abs(s['start'] - start),
                   default=None)
    return next((s for s in shows if s['start'] <= now < s['end']), None)


def play(name, start=None, now=None):
    """Play the channel's programme (start: when it started; None: the one on
    now) from its beginning. Whether it plays."""
    now = now or time.time()
    channel = banner.shown_channel(name)
    if not channel:
        kodi.log('From the beginning: no channel "%s"' % name)
        return False
    show = programme(banner.broadcasts(channel, now), start, now)
    if not show:
        kodi.notify('Not in the guide')
        return False
    if show['start'] > now:
        kodi.notify('It hasn\'t started yet')
        return False
    title = show.get('title') or show.get('label') or ''
    from . import iplayer
    if iplayer.on_iplayer(name) and iplayer.installed():
        found = iplayer.find_episode(name, int(show['start']))
        if found:
            pid, label, image, plot = found
            kodi.log('From the beginning: %s on %s from BBC iPlayer (%s)' % (title, name, pid))
            iplayer.play(iplayer.episode_path(pid, label, image, plot))
            return True
        kodi.log('From the beginning: %s on %s isn\'t on BBC iPlayer' % (title, name))
    if channel.get('hasarchive') and show.get('broadcastid'):
        kodi.log('From the beginning: %s on %s from catch-up' % (title, name))
        kodi.jsonrpc('Player.Open', item={'broadcastid': int(show['broadcastid'])})
        return True
    kodi.notify('This programme can\'t start from the beginning')
    return False
