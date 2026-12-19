# -*- coding: utf-8 -*-
"""Match highlights kept by the IPTV playlist server (dmb's iptv-playlist, its
highlights.py): the team's highlights on Sky Sports Premier League ("PL: X v
Y Hlts"), else TNT Sports' shorter replay, saved from the provider's catch-up
after they air and kept once the catch-up has dropped them (it keeps 2 days).
A finished match's centre offers them on its button (Watch highlights).

The server's /highlights.json lists them, newest first: [{'id', 'title'
("Brentford v Newcastle United"), 'start' (when it aired, epoch s),
'channel', 'kind' (highlights or replay), 'seconds', 'url'
(/highlights/<id>.ts: Range requests, so Kodi seeks in it)}]."""
import time

import requests

from . import kodi

TIMEOUT = 5
BEFORE = 3600  # s: aired this long before kick-off (by the guide) still counts
AFTER = 4 * 86400  # s after kick-off a match's highlights may air (overnight repeats, a midweek replay)
NOT_KEPT = 30312
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'


def listing(server=None):
    """The highlights the server keeps, or [] (Live TV's playlist isn't the server's, no answer)."""
    from . import multiview
    server = multiview.server_address() if server is None else server
    if not server:
        return []
    try:
        reply = requests.get(server + '/highlights.json', timeout=TIMEOUT)
        reply.raise_for_status()
        found = reply.json()
    except (requests.RequestException, ValueError) as error:
        kodi.log_warning('Highlights: no answer from the playlist server: %s' % error)
        return []
    return [k for k in found if isinstance(k, dict) and k.get('id') and k.get('url')] if isinstance(found, list) else []


def find(kept, home_words, away_words, kickoff):
    """A match's highlights among kept: both its sides named in the title, aired
    after its kick-off (within AFTER); the first aired, or None."""
    from .moments import names_both
    found = [k for k in kept if names_both(k.get('title') or '', home_words, away_words)
             and kickoff - BEFORE <= (k.get('start') or 0) <= kickoff + AFTER]
    return min(found, key=lambda k: k.get('start') or 0) if found else None


def play_url(item_id):
    return '%s?mode=highlights&id=%s' % (PLUGIN, item_id)


def play(item_id, server=None):
    """Watch highlights: the kept file from its start, the Sports windows closed."""
    import xbmc
    import xbmcgui
    from . import multiview
    from .moments import SPORTS_WINDOWS
    server = multiview.server_address() if server is None else server
    item = next((k for k in listing(server) if k.get('id') == item_id), None) if item_id else None
    if not item:
        kodi.notify(kodi.string(NOT_KEPT))
        return False
    for window in SPORTS_WINDOWS:
        xbmc.executebuiltin('Dialog.Close(%d)' % window)
    address = server + item['url']
    aired = time.strftime('%a %d %b, %H:%M', time.localtime(item.get('start') or 0))
    listitem = xbmcgui.ListItem(item.get('title') or '', offscreen=True)
    listitem.setPath(address)
    listitem.setMimeType('video/mp2t')
    listitem.setContentLookup(False)
    tag = listitem.getVideoInfoTag()
    tag.setTitle('%s: %s' % (item.get('title') or '', 'highlights' if item.get('kind') == 'highlights' else 'replay'))
    tag.setPlot('%s, %s' % (item.get('channel') or '', aired))
    kodi.log('Highlights: playing %s (%s)' % (item.get('id'), item.get('channel')))
    xbmc.Player().play(address, listitem)
    return True
