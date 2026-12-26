# -*- coding: utf-8 -*-
"""Match highlights kept by the IPTV playlist server: the team's highlights on
Sky Sports Premier League ("PL: X v Y Hlts"), else TNT Sports' shorter replay,
saved from the provider's catch-up after they air and kept once the catch-up
has dropped them (it keeps 2 days). A finished match's centre offers them on
its button (Watch highlights).

The server's /highlights.json lists them, newest first: [{'id', 'title'
("Brentford v Newcastle United"), 'start' (when it aired, epoch s),
'channel', 'kind' (highlights or replay), 'seconds', 'url'
(/highlights/<id>.ts: Range requests, so Kodi seeks in it)}].

Goals in a row: the server keeps each goal of the team's matches as a clip of
its own (its goals.py), a few minutes after it's scored, from the live match's
catch-up. Its /goals.json lists them, newest first: [{'id', 'event' (ESPN's),
'title', 'kickoff', 'scored', 'complete', 'goals': [{'minute', 'text' (the
scorer), 'score' (after it), 'side', 'at', 'seconds', 'url' (a kept one's:
/highlights/<clip>.ts)}]}]. The match centre's button and the options panel's
Goals play them one after another (a playlist: Next skips one), then the match
live again when they were started from it (REEL_BACK). One goal chosen by itself
plays its clip too once the match is over (play_goal)."""
import time

import requests

from . import kodi

TIMEOUT = 5
BEFORE = 3600  # s: aired this long before kick-off (by the guide) still counts
AFTER = 4 * 86400  # s after kick-off a match's highlights may air (overnight repeats, a midweek replay)
NOT_KEPT = 30312
GOALS_IN_A_ROW, GOAL_OF, NO_GOALS = 30315, 30316, 30317
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
REEL_BACK = 'reel.back'  # Home property: the channel Goals in a row goes back to, live, once over
REEL_WAIT = 3  # s after a goal ends or stops: the next is playing by then
SAME_GOAL = 120  # s a kept goal's time may be off the match centre's: ESPN puts some right after the match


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


def play(item_id, server=None, start=0):
    """Watch highlights: the kept file from its start (or start seconds in:
    Recents' Resume), the Sports windows closed."""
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
    if start > 0:
        listitem.setProperty('StartOffset', '%.3f' % start)
    tag = listitem.getVideoInfoTag()
    tag.setTitle('%s: %s' % (item.get('title') or '', 'highlights' if item.get('kind') == 'highlights' else 'replay'))
    tag.setPlot('%s, %s' % (item.get('channel') or '', aired))
    kodi.log('Highlights: playing %s (%s)%s' % (item.get('id'), item.get('channel'), ' from %d s' % start if start > 0 else ''))
    xbmc.Player().play(address, listitem)
    return True


# ----- Goals in a row -----

def goal_sets(server=None):
    """The goals the server keeps (/goals.json), or [] (no server, no answer)."""
    from . import multiview
    server = multiview.server_address() if server is None else server
    if not server:
        return []
    try:
        reply = requests.get(server + '/goals.json', timeout=TIMEOUT)
        reply.raise_for_status()
        found = reply.json()
    except (requests.RequestException, ValueError) as error:
        kodi.log_warning('Goals: no answer from the playlist server: %s' % error)
        return []
    return [s for s in found if isinstance(s, dict) and s.get('event')] if isinstance(found, list) else []


def kept_goals(event_id, sets=None):
    """The kept goals of ESPN's event, in the order they were scored ([] if none)."""
    if not event_id:
        return []
    found = next((s for s in (goal_sets() if sets is None else sets) if str(s.get('event')) == str(event_id)), None)
    return [g for g in (found or {}).get('goals') or [] if isinstance(g, dict) and g.get('url')]


def goals_url(event_id, back=''):
    """The plugin call playing a match's goals (back: the channel to go back to, live)."""
    return '%s?mode=goals&event=%s%s' % (PLUGIN, event_id, '&back=%s' % back if back else '')


def play_goals(event_id, back='', server=None):
    """Goals in a row: the match's kept goals one after another; back (a
    channel id): that channel live once the last has played (the service's
    Player, reel_next). Whether they play."""
    from . import multiview
    server = multiview.server_address() if server is None else server
    sets = goal_sets(server) if server else []
    goals = kept_goals(event_id, sets)
    if not goals:
        kodi.notify(kodi.string(NO_GOALS))
        return False
    return play_clips(server, event_id, sets, list(enumerate(goals, 1)), len(goals), back)


def play_goal(event_id, at, server=None):
    """One of the match's kept goals: the one scored at (epoch seconds, by ESPN).
    Whether it plays: False, and nothing said, when the server keeps no such goal."""
    from . import multiview
    server = multiview.server_address() if server is None else server
    sets = goal_sets(server) if server and event_id and at else []
    goals = kept_goals(event_id, sets) if sets else []
    near = [(abs((goal.get('at') or 0) - at), n) for n, goal in enumerate(goals, 1)]
    off, n = min(near) if near else (SAME_GOAL + 1, 0)
    if off > SAME_GOAL:
        return False
    return play_clips(server, event_id, sets, [(n, goals[n - 1])], len(goals))


def play_clips(server, event_id, sets, numbered, count, back=''):
    """Play these of a match's count goals ([(its number, the goal)]) as Kodi's queue,
    the Sports windows closed."""
    import xbmc
    import xbmcgui
    from .moments import SPORTS_WINDOWS
    match = next(s for s in sets if str(s.get('event')) == str(event_id)).get('title') or ''
    for window in SPORTS_WINDOWS:
        xbmc.executebuiltin('Dialog.Close(%d)' % window)
    playlist = xbmc.PlayList(xbmc.PLAYLIST_VIDEO)
    playlist.clear()
    for n, goal in numbered:
        address = server + goal['url']
        title = '%s: %s %s' % (kodi.string(GOAL_OF) % (n, count), goal.get('minute') or '', goal.get('text') or '')
        item = xbmcgui.ListItem(title, offscreen=True)
        item.setPath(address)
        item.setMimeType('video/mp2t')
        item.setContentLookup(False)
        tag = item.getVideoInfoTag()
        tag.setTitle(title)
        tag.setPlot('%s  ·  %s' % (match, goal.get('score') or ''))
        playlist.add(address, item)
    if back:
        kodi.set_property(REEL_BACK, str(back))
    else:
        kodi.clear_property(REEL_BACK)
    kodi.log('Goals: playing %d of %s (%s)%s' % (len(numbered), event_id, match, ', then channel %s live' % back if back else ''))
    xbmc.Player().play(playlist)
    return True


def is_goal(path):
    """Whether Kodi plays one of the kept goals (its address)."""
    return '/highlights/' in (path or '') and '-goal-' in (path or '')


def reel_queue():
    """Kodi's video queue if it holds the reel's goals and nothing else, else None."""
    import xbmc
    queue = xbmc.PlayList(xbmc.PLAYLIST_VIDEO)
    try:
        size = queue.size()
        return queue if size and all(is_goal(queue[n].getPath()) for n in range(size)) else None
    except RuntimeError:  # the queue changed as it was read
        return None


def clear_reel(playing):
    """The reel is over, or something else plays (playing): its goals out of
    Kodi's queue. Kodi keeps them there, and a skin then offers the queue's next
    with whatever plays afterwards. A place in the queue with nothing playing is
    the next goal still loading: Kodi gives its place up when the last ends."""
    queue = reel_queue()
    if queue is not None and (playing or queue.getposition() < 0):
        queue.clear()


def reel_next(ended, playing):
    """REEL_WAIT s after a goal of the reel ended (ended) or was stopped, with
    playing (the address Kodi plays, '' for nothing): 'wait' (the next goal
    plays), 'live' (the last ended: back to the channel), else 'done' (stopped,
    or something else plays)."""
    if is_goal(playing):
        return 'wait'
    return 'live' if ended and not playing else 'done'
