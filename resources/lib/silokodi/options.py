# -*- coding: utf-8 -*-
"""Live TV's options panel (Skyline's window 1181, as Sky's sidebar): Menu on
a programme (the banner's, the guide's, a TV page card's, or the one on now)
opens it with only the actions that apply, the likeliest first:

- a football match that has kicked off, with catch-up: From kick-off,
  Second half, and Goals, which lists them in the panel (moments.py)
- under way: Start over (fromstart.py), Watch live, and Watch in Multiview
  while the playlist server has Multiview (that channel big, the rest chosen
  in its channel list: multiview.py's start_from)
- finished: Watch on iPlayer (a BBC channel), Watch from catch-up
- not started: Remind me, or Remove reminder (the TV page's reminders)
- a Recent channels card: Remove from Recent channels too

open() publishes the programme and its actions (silokodi.opt.*: each's
label, its label2 shown on the right, such as a time, and icon) and opens
the window; run() does the one chosen (OK on it: the plugin's option)."""
import json
import time

from . import kodi

WINDOW = 1181
LIST = 5690  # Skyline's options list
SLOTS = 10  # it holds as many: a match's goals and Back
ICONS = {'from_start': 'silo/start_over.png', 'live': 'silo/go_live.png', 'iplayer': 'silo/play_circle.png',
         'catchup': 'silo/play_circle.png', 'remind': 'silo/icon_info.png', 'unremind': 'silo/icon_info.png',
         'remove_recent': 'silo/close.png', 'resume': 'silo/play_circle.png', 'play': 'silo/play_circle.png',
         'watched': 'silo/watched.png', 'unwatched': 'silo/watched_on.png', 'remove_iplayer': 'silo/close.png',
         'episodes': 'silo/episodes.png', 'dismiss': 'silo/close.png', 'watchlist_add': 'silo/menu_watchlist_add.png',
         'watchlist_remove': 'silo/menu_watchlist.png', 'rate': 'silo/menu_rate.png',
         'silo_watched': 'silo/watched.png', 'silo_unwatched': 'silo/watched_on.png', 'not_interested': 'silo/close.png',
         'interested': 'silo/check.png', 'play_resume': 'silo/play_circle.png',
         'play_start': 'silo/start_over.png', 'more': 'silo/icon_info.png',
         'request': 'silo/menu_watchlist_add.png', 'request_details': 'silo/icon_info.png',
         'kick_off': 'silo/sports_hub.png', 'second_half': 'silo/menu_history.png', 'goals': 'silo/goal_net.png',
         'goal': 'silo/sports_hub.png', 'back': 'silo/arrow_left.png', 'multiview': 'silo/multiview.png',
         'reel': 'silo/goal_net.png'}
LABELS = {'from_start': 30264, 'live': 30265, 'iplayer': 30266, 'catchup': 30267, 'remind': 30268,
          'unremind': 30269, 'remove_recent': 30168, 'resume': 30195, 'play': 30194, 'watched': 30205,
          'unwatched': 30206, 'remove_iplayer': 30263, 'episodes': 30276, 'dismiss': 30180,
          'watchlist_add': 30202, 'watchlist_remove': 30203, 'rate': 30204, 'silo_watched': 30205,
          'silo_unwatched': 30206, 'not_interested': 30207, 'interested': 30208, 'play_resume': 30278,
          'play_start': 30279, 'more': 30280, 'request': 30219, 'request_details': 30220,
          'kick_off': 30304, 'second_half': 30305, 'goals': 30306, 'back': 30307, 'multiview': 30311,
          'reel': 30315}
IPLAYER_LOGO = 'silo/iplayer_logo.png'  # Skyline's


def moment_actions(found):
    """A match's moments that can be played (found: moments.match_moments')."""
    return ((['kick_off'] if found.get('kick_off') else []) + (['second_half'] if found.get('second_half') else [])
            + (['goals'] if found.get('goals') else []))


def actions(when, archive, startable, bbc, reminded, recent, moments=None, multiview=False):
    """The actions for a programme (when: past, now or future), likeliest
    first: a match's moments (moments: its moments.match_moments, when it
    has catch-up) before the rest; multiview: the playlist server has it."""
    found = moment_actions(moments) if moments and when != 'future' else []
    if when == 'now':
        found += (['from_start'] if startable else []) + ['live'] + (['multiview'] if multiview else [])
    elif when == 'past':
        found += (['iplayer'] if bbc else []) + (['catchup'] if archive else [])
    else:
        found += ['unremind' if reminded else 'remind']
    return found + (['remove_recent'] if recent else [])


def iplayer_actions(resumable, watched, continuing, programme):
    """An iPlayer card's actions (the TV page's iPlayer rows), likeliest first."""
    return (['resume' if resumable else 'play', 'unwatched' if watched else 'watched']
            + (['remove_iplayer'] if continuing else []) + (['episodes'] if programme else []))


def publish(values, found, labels=None, label2s=None):
    # The panel's look: 'home' for Silo's cards (Home's menu colour), else Live TV's glass.
    values.setdefault('style', '')
    # Home's wash colour behind the panel, for any card it opens from (Home's rows, the TV page's).
    values.setdefault('tint', home_tint())
    values.setdefault('list', '')  # 'goals' while it lists a match's goals (Back returns)
    for key, value in values.items():
        kodi.set_property('opt.' + key, value)
    publish_slots(found, labels, label2s)


def publish_slots(found, labels=None, label2s=None):
    """The list's actions: each's key, label, label2 (on the right) and icon
    (a goal's, goal.N, is goal's)."""
    for n in range(1, SLOTS + 1):
        key = found[n - 1] if n <= len(found) else ''
        kodi.set_property('opt.%d.key' % n, key)
        label = (labels or {}).get(key) or (kodi.string(LABELS[key]) if key in LABELS else '')
        kodi.set_property('opt.%d.label' % n, label)
        kodi.set_property('opt.%d.label2' % n, (label2s or {}).get(key) or '')
        kodi.set_property('opt.%d.icon' % n, ICONS.get(key) or ICONS.get(key.partition('.')[0], ''))


def open_iplayer_card(card):
    """Open the panel for an iPlayer card of the TV page (card: its home.*
    fields: card.title, card.sub, plot, art.landscape, tv.play, tv.iplayer,
    left, playcount)."""
    from . import iplayer
    from urllib.parse import parse_qs, urlsplit
    path = ''.join(parse_qs(urlsplit(card.get('tv.play') or '').query).get('path') or [])
    if not path:
        return False
    # The TV page's Continue watching on iPlayer cards: the programme, for Remove.
    continuing = card.get('tv.iplayer') or ''
    programme = continuing or iplayer.programme_of(path)
    left = card.get('left') or ''
    found = iplayer_actions('left' in left.lower() and iplayer.resume_at(path) >= 5,
                            card.get('playcount') not in ('', '0', None), bool(continuing), programme)
    title = card.get('card.title') or ''
    publish({'channel': 'BBC iPlayer', 'title': title, 'plot': card.get('plot') or '',
             'times': ' · '.join(part for part in (card.get('card.sub') or '', left) if part and part != 'BBC iPlayer'),
             'live': '', 'note': '', 'picture': card.get('art.landscape') or '', 'logo': IPLAYER_LOGO,
             'target': json.dumps({'kind': 'iplayer', 'path': path, 'play': card.get('tv.play'), 'title': title,
                                   'programme': programme, 'continuing': continuing})}, found)
    kodi.log('Options: %s (iPlayer): %s' % (title, ', '.join(found)))
    import xbmc
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)
    return True


def silo_actions(dismissable, on_watchlist, watched, not_interested):
    """A Silo title's card actions (Silo's card menu), in its order."""
    return ((['dismiss'] if dismissable else []) + ['watchlist_remove' if on_watchlist else 'watchlist_add', 'rate',
            'silo_unwatched' if watched else 'silo_watched', 'interested' if not_interested else 'not_interested'])


LIBRARY = {'movie': ('VideoLibrary.GetMovieDetails', 'movieid', 'moviedetails',
                     ['title', 'art', 'plot', 'year', 'genre']),
           'tvshow': ('VideoLibrary.GetTVShowDetails', 'tvshowid', 'tvshowdetails',
                      ['title', 'art', 'plot', 'year', 'genre']),
           'episode': ('VideoLibrary.GetEpisodeDetails', 'episodeid', 'episodedetails',
                       ['title', 'showtitle', 'season', 'episode', 'art', 'plot'])}


def library_header(kind, dbid):
    """The panel's header for a library title: its picture, title logo, name,
    its episode (or year and genres) and plot, from Kodi's library."""
    method, key, answer_key, fields = LIBRARY[kind]
    details = (kodi.jsonrpc(method, properties=fields, **{key: int(dbid)}) or {}).get(answer_key) or {}
    art = details.get('art') or {}
    if kind == 'episode':
        title = details.get('showtitle') or details.get('title') or ''
        line = 'S%d E%d · %s' % (details.get('season') or 0, details.get('episode') or 0, details.get('title') or '')
        picture = art.get('tvshow.landscape') or art.get('tvshow.fanart') or art.get('thumb') or ''
        logo = art.get('tvshow.clearlogo') or ''
    else:
        title = details.get('title') or ''
        line = ' · '.join(part for part in [str(details.get('year') or '')] + (details.get('genre') or [])[:2] if part)
        picture = art.get('landscape') or art.get('fanart') or ''
        logo = art.get('clearlogo') or ''
    return {'title': title, 'times': line, 'plot': details.get('plot') or '', 'picture': picture, 'logo': logo}


def clock(seconds):
    seconds = int(seconds)
    return '%02d:%02d:%02d' % (seconds // 3600, seconds % 3600 // 60, seconds % 60)


def resume_point(kind, dbid):
    """A film's or episode's resume point in seconds (Kodi's), or 0."""
    if kind not in ('movie', 'episode'):
        return 0
    method, key, answer_key, _ = LIBRARY[kind]
    details = (kodi.jsonrpc(method, properties=['resume'], **{key: int(dbid)}) or {}).get(answer_key) or {}
    return (details.get('resume') or {}).get('position') or 0


def home_tint():
    """The colour of Home's wash for the focused row's card, as Skyline's
    SiloHeroTint picks it (home.tint, silo.tint, then the silotint art), read
    while Home still has focus. Under a dialog Skyline can't read it (Kodi
    looks in the dialog for the row) and hid the wash, leaving Home's left
    side near black behind the panel; it shows this colour instead."""
    import xbmc
    row = xbmc.getInfoLabel('Window(Home).Property(silo.row)')
    if not row.isdigit():
        return ''
    item = 'Container(%s).ListItem.%%s' % row
    for label in ('Property(home.tint)', 'Property(silo.tint)', 'Art(silotint)'):
        tint = xbmc.getInfoLabel(item % label)
        if tint:
            return tint
    return ''


def open_silo(kind, dbid, watched, dismissable, playable=False, more=False):
    """Open the panel for a Silo title's card (Home's rows, or Kodi's own lists'
    Silo menu): Silo's card menu as the side panel; playable (the info page's
    episodes and films) puts Resume / Start over first. More options (Kodi's
    own menu) comes last on the info page and with more (a card that is one of
    Kodi's own list items, which has that menu). Whether it opened."""
    from .serviceclient import ask_service
    title = ask_service('command/card', timeout=20, type=kind, dbid=dbid)
    if title.get('error'):
        kodi.notify(title['error'])
        return False
    found = silo_actions(dismissable, bool(title.get('watchlist')), watched, bool(title.get('not_interested')))
    labels = {}
    if playable and kind in ('movie', 'episode'):
        resume = resume_point(kind, dbid)
        found = ((['play_resume'] if resume else []) + ['play_start']
                 + [k for k in found if k != 'not_interested' and k != 'interested'] + ['more'])
        if resume:
            labels['play_resume'] = kodi.string(30278) % clock(resume)
    elif (playable or more) and 'more' not in found:
        found = found + ['more']
    header = library_header(kind, dbid)
    publish(dict(header, channel='', live='', note='', style='home', target=json.dumps({
        'kind': 'silo', 'type': kind, 'dbid': dbid, 'content_id': title['content_id'],
        'rating': title.get('rating') or 0, 'title': header['title']})), found, labels)
    kodi.log('Options: %s (Silo %s): %s' % (header['title'], kind, ', '.join(found)))
    import xbmc
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)
    return True


def open_request(card):
    """Open the panel for a title not in the library (a Requests card, or one
    on a Silo row the server hasn't got): Request (which still asks first)
    and Details (its info page, as OK opens). card: type, tmdb, title, sub,
    plot, picture, library ('1' once it's in Silo), requestable (False once
    requested)."""
    if not card.get('tmdb'):
        return False
    found = (['request'] if card.get('requestable', True) and not card.get('library') else []) + ['request_details']
    publish({'channel': '', 'live': '', 'note': '', 'style': 'home', 'title': card.get('title') or '',
             'times': card.get('sub') or '', 'plot': card.get('plot') or '', 'picture': card.get('picture') or '',
             'logo': '', 'target': json.dumps({'kind': 'request', 'type': card.get('type') or '',
                                               'tmdb': card['tmdb'], 'title': card.get('title') or ''})}, found)
    kodi.log('Options: %s (request): %s' % (card.get('title'), ', '.join(found)))
    import xbmc
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)
    return True


def run_request(key, target):
    import xbmc
    from urllib.parse import urlencode
    mode = {'request': 'request', 'request_details': 'request_info'}.get(key)
    if mode:
        xbmc.executebuiltin('RunPlugin(plugin://plugin.video.kodiconnectforsilo/?%s)'
                            % urlencode({'mode': mode, 'type': target['type'], 'tmdb': target['tmdb']}))


def run_silo(key, target):
    import xbmc
    from . import context
    from .serviceclient import ask_service
    plugin = 'plugin://plugin.video.kodiconnectforsilo/'
    if key in ('play_resume', 'play_start'):
        item = {'movieid' if target['type'] == 'movie' else 'episodeid': int(target['dbid'])}
        kodi.jsonrpc('Player.Open', item=item, options={'resume': key == 'play_resume'})
    elif key == 'more':
        # Kodi's own menu for the focused card, once the panel has closed: sent
        # while it's still closing, the action goes to the panel and is lost.
        for _ in range(30):
            if not xbmc.getCondVisibility('Window.IsVisible(%d)' % WINDOW):
                break
            xbmc.sleep(50)
        xbmc.sleep(100)
        xbmc.executebuiltin('Action(ContextMenu)')
    elif key == 'dismiss':
        context._dismiss(target['type'], target['dbid'])
    elif key in ('watchlist_add', 'watchlist_remove'):
        answer = ask_service('command/watchlist', timeout=20, id=target['content_id'],
                             add='1' if key == 'watchlist_add' else '0')
        if answer.get('error'):
            kodi.notify(answer['error'])  # as the info page's button
    elif key == 'rate':
        xbmc.executebuiltin('RunPlugin(%s?mode=rate&id=%s&current=%s)' % (plugin, target['content_id'],
                                                                         target.get('rating') or 0))
    elif key in ('silo_watched', 'silo_unwatched'):
        xbmc.executebuiltin('RunPlugin(%s?mode=mark&type=%s&dbid=%s&action=%s)' % (
            plugin, target['type'], target['dbid'], 'watched' if key == 'silo_watched' else 'unwatched'))
    elif key in ('not_interested', 'interested'):
        context._not_interested(target['content_id'], key == 'not_interested')


def run_iplayer(key, target):
    import xbmc
    from . import iplayer
    if key in ('resume', 'play'):
        xbmc.executebuiltin('RunPlugin(%s)' % target['play'])
    elif key in ('watched', 'unwatched'):
        # Kodi's play count for the episode's address: our cards' tick and iPlayer WWW's
        # (iplayer.watched); Mark watched tells the BBC account too, so its Continue
        # watching moves on to the next episode (Mark unwatched is Kodi's only).
        kodi.jsonrpc('Files.SetFileDetails', file=target['path'], media='video',
                     playcount=1 if key == 'watched' else 0)
        if key == 'watched' and not iplayer.tell_bbc_watched(target['path']):
            kodi.notify(kodi.string(30277))
        # The service rebuilds the rows: Continue watching is asked of iPlayer WWW afresh.
        kodi.set_property('tv.refresh', '1')
    elif key == 'remove_iplayer' and target.get('continuing'):
        iplayer.remove_watching(target['continuing'])
        xbmc.sleep(3000)  # iPlayer WWW tells the BBC, then the service rebuilds the TV page's rows
        kodi.set_property('tv.refresh', '1')
    elif key == 'episodes' and target.get('programme'):
        iplayer.play(iplayer.programme_episodes_path(target['programme'], target.get('title') or ''))


def note(when, startable, bbc, showing=None, channel_name=''):
    """Where Start over (and a match's moments) play from, under the list:
    another channel's catch-up (showing: the match's, moments.for_programme)
    is named."""
    if showing and showing.get('name') and showing['name'] != channel_name:
        return '%s  ·  %s' % (kodi.string(30271), showing['name'])
    if when == 'now' and startable:
        return kodi.string(30270) if bbc else kodi.string(30271)
    return kodi.string(30271) if showing else ''


def open_for(name, start=None, recent='', now=None):
    """Open the panel for the channel's programme (start: when it started;
    None: the one on now). Whether it opened."""
    # Here, not at the top: the panel opens for Silo titles too (Home's,
    # the info page's Menu), which need neither.
    from . import banner, fromstart, moments
    now = now or time.time()
    channel = banner.shown_channel(name)
    show = fromstart.programme(banner.broadcasts(channel, now), start, now) if channel else None
    if not show:
        kodi.notify('Not in the guide')
        return False
    from . import iplayer, tvrows
    when = 'past' if show['end'] <= now else 'now' if show['start'] <= now else 'future'
    bbc = iplayer.on_iplayer(name) and iplayer.installed()
    startable = fromstart.startable(channel)
    title = tvrows.without_marks(show.get('title') or show.get('label') or '')
    # Set here or on the match's fixture (its kick-off, not the channel's start):
    # the same match (tvrows.same_match), not just the same second.
    reminded = when == 'future' and tvrows.reminded_near(int(show['start']), tvrows.load_reminders(),
                                                         [str(channel['channelid'])], title)
    # A match under way or over: its moments, and the catch-up they play from (its own, or
    # another channel's showing it: Sky Sports Main Event keeps none), which Start over uses too.
    found_moments, showing = moments.for_programme(channel, show, title, now) if when != 'future' else (None, None)
    simulcast = showing if showing and showing['channelid'] != channel['channelid'] else None
    startable = startable or (simulcast is not None and when == 'now')
    found = actions(when, bool(channel.get('hasarchive')), startable, bbc, reminded, recent.isdigit(), found_moments,
                    multiview=bool(kodi.get_property('mv.on')))
    label2s = moment_label2s(found_moments)
    if 'from_start' in found or 'catchup' in found:
        label2s['from_start'] = label2s['catchup'] = kodi.clock(int(show['start']))
    today = time.localtime(now)[:3]
    values = {'channel': name, 'title': title, 'plot': show.get('plot') or '',
              # The programme's picture (the guide's), else none; the channel's logo on it.
              'picture': show.get('thumbnail') or '', 'logo': channel.get('icon') or '',
              'times': '%s – %s' % (banner.at(show['start'], today), banner.at(show['end'], today)),
              'live': '1' if when == 'now' else '', 'note': note(when, startable, bbc, showing, name),
              'target': json.dumps({'channel': name, 'channelid': channel['channelid'], 'start': int(show['start']),
                                    'when': when,
                                    'broadcastid': show.get('broadcastid'), 'title': title, 'recent': recent,
                                    'keys': found, 'label2s': label2s, 'showing': showing, 'simulcast': bool(simulcast),
                                    'moments': moment_target(found_moments)})}
    publish(values, found, label2s=label2s)
    kodi.log('Options: %s on %s (%s): %s' % (title, name, when, ', '.join(found)))
    import xbmc
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)
    return True


def moment_label2s(found):
    """The moments' label2s: when kick-off and the second half were, how many goals."""
    if not found:
        return {}
    out = {key: kodi.clock(found[key]) for key in ('kick_off', 'second_half') if found.get(key)}
    if found.get('goals'):
        out['goals'] = str(len(found['goals']))
    return out


def moment_target(found):
    """What run() needs of a match's moments (the panel's target)."""
    if not found:
        return None
    return {'kick_off': found.get('kick_off') or 0, 'second_half': found.get('second_half') or 0,
            'event': found.get('event') or '',
            'goals': [{key: goal[key] for key in ('at', 'minute', 'text', 'score')}
                      for goal in found.get('goals') or []][:SLOTS - 1]}


def show_goals(target):
    """Goals: the panel lists the match's goals, each with the score after
    it, then Back (Back on the remote too: Skyline's list sends it here
    while opt.list is goals); first Goals in a row, with how many, once the
    playlist server keeps any of them (highlights.kept_goals)."""
    import xbmc
    from . import highlights
    goals = (target.get('moments') or {}).get('goals') or []
    kept = highlights.kept_goals((target.get('moments') or {}).get('event'))
    reel = ['reel'] if kept else []
    keys = reel + ['goal.%d' % n for n in range(1, len(goals) + 1)][:SLOTS - 1 - len(reel)] + ['back']
    publish_slots(keys, {'goal.%d' % n: '%s  %s' % (g['minute'], g['text']) for n, g in enumerate(goals, 1)},
                  dict({'goal.%d' % n: g['score'] for n, g in enumerate(goals, 1)}, **({'reel': str(len(kept))} if kept else {})))
    kodi.set_property('opt.list', 'goals')
    xbmc.executebuiltin('SetFocus(%d,0,absolute)' % LIST)


def show_main(target):
    """Back from the goals: the programme's actions again, Goals focused."""
    import xbmc
    keys = target.get('keys') or []
    publish_slots(keys, label2s=target.get('label2s') or {})
    kodi.set_property('opt.list', '')
    xbmc.executebuiltin('SetFocus(%d,%d,absolute)' % (LIST, keys.index('goals') if 'goals' in keys else 0))


def moment_at(key, target):
    """When the moment an action plays happened (epoch seconds), or 0."""
    found = target.get('moments') or {}
    if key in ('kick_off', 'second_half'):
        return found.get(key) or 0
    goals = found.get('goals') or []
    n = key.partition('.')[2]
    return goals[int(n) - 1]['at'] if n.isdigit() and 0 < int(n) <= len(goals) else 0


def run(n):
    """The chosen action (the panel's n-th; 'back': Back pressed in the
    goals), on the programme the panel shows. Goals and Back change the
    list in the panel; any other closes it first."""
    import xbmc
    key = 'back' if n == 'back' else kodi.get_property('opt.%s.key' % n)
    try:
        target = json.loads(kodi.get_property('opt.target') or '{}')
    except ValueError:
        target = {}
    if key == 'goals' and target:
        return show_goals(target)
    if key == 'back' and target:
        return show_main(target)
    xbmc.executebuiltin('Dialog.Close(%d)' % WINDOW)
    if not key or not target:
        return
    kodi.log('Options: %s on %s' % (key, target.get('title')))
    if target.get('kind') == 'iplayer':
        return run_iplayer(key, target)
    if target.get('kind') == 'silo':
        return run_silo(key, target)
    if target.get('kind') == 'request':
        return run_request(key, target)
    from . import banner, fromstart  # a programme's actions (Live TV)
    showing = target.get('showing') or {}
    if key == 'reel':
        # Goals in a row; once over, the channel live again if the match is on now.
        from . import highlights
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        highlights.play_goals((target.get('moments') or {}).get('event') or '',
                              back=target.get('channelid') if target.get('when') == 'now' else '')
    elif key in ('kick_off', 'second_half') or key.startswith('goal.'):
        from . import highlights, moments
        at = moment_at(key, target)
        if at and showing:
            xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
            # A goal of a programme that's over: its kept clip, if there is one (moments.from_centre).
            if key.startswith('goal.') and target.get('when') == 'past' and highlights.play_goal(
                    (target.get('moments') or {}).get('event') or '', at):
                return
            moments.play(showing['channelid'], showing['start'], moments.start_at(at))
    elif key == 'from_start' and target.get('simulcast') and showing:
        # A channel keeping no catch-up: the same match's on another channel, from its start.
        from . import moments
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        moments.play(showing['channelid'], showing['start'])
    elif key == 'from_start':
        if fromstart.play(target['channel'], target['start']):
            xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
    elif key == 'live':
        from . import moments
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        moments.play_live(target['channelid'])
    elif key == 'multiview':
        # The service's: the channel list, then the page (multiview.py's start_from).
        from .serviceclient import ask_service
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        answer = ask_service('command/multiview', timeout=15, action='start', channel=target.get('channel') or '')
        if answer.get('error'):
            kodi.notify(answer['error'])
    elif key == 'iplayer':
        from . import iplayer
        if iplayer.play_programme(target['channel'], target['start']):
            xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
    elif key == 'catchup' and target.get('broadcastid'):
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        kodi.jsonrpc('Player.Open', item={'broadcastid': int(target['broadcastid'])})
    elif key in ('remind', 'unremind'):
        from . import tvrows
        tvrows.toggle_reminder(str(target['start']), [str(target['channelid'])], target.get('title') or '')
        kodi.set_property('tv.refresh', '1')  # the TV page's cards say so
    elif key == 'remove_recent' and str(target.get('recent') or '').isdigit():
        from .channels import forget as forget_channel
        forget_channel(target['recent'])
        kodi.set_property('tv.refresh', '1')  # the service rebuilds the TV page's rows
