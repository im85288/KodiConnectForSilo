# -*- coding: utf-8 -*-
"""Live TV's options panel (Skyline's window 1181, as Sky's sidebar): Menu on
a programme (the banner's, the guide's, a TV page card's, or the one on now)
opens it with only the actions that apply, the likeliest first:

- under way: Start from the beginning (fromstart.py), Watch live
- finished: Watch on iPlayer (a BBC channel), Watch from catch-up
- not started: Set a reminder, or Remove reminder (the TV page's reminders)
- a Recent channels card: Remove from Recent channels too

open() publishes the programme and its actions (silokodi.opt.*) and opens
the window; run() does the one chosen (OK on it: the plugin's option)."""
import json
import time

from . import banner, fromstart, kodi

WINDOW = 1181
SLOTS = 6  # Skyline's options list holds as many
ICONS = {'from_start': 'silo/start_over.png', 'live': 'silo/go_live.png', 'iplayer': 'silo/play_circle.png',
         'catchup': 'silo/play_circle.png', 'remind': 'silo/icon_info.png', 'unremind': 'silo/icon_info.png',
         'remove_recent': 'silo/close.png', 'resume': 'silo/play_circle.png', 'play': 'silo/play_circle.png',
         'watched': 'silo/icon_info.png', 'unwatched': 'silo/icon_info.png', 'remove_iplayer': 'silo/close.png',
         'episodes': 'silo/icon_info.png'}
LABELS = {'from_start': 30264, 'live': 30265, 'iplayer': 30266, 'catchup': 30267, 'remind': 30268,
          'unremind': 30269, 'remove_recent': 30168, 'resume': 30272, 'play': 30273, 'watched': 30274,
          'unwatched': 30275, 'remove_iplayer': 30263, 'episodes': 30276}
IPLAYER_LOGO = 'silo/iplayer_logo.png'  # Skyline's


def actions(when, archive, startable, bbc, reminded, recent):
    """The actions for a programme (when: past, now or future), likeliest first."""
    found = []
    if when == 'now':
        found += (['from_start'] if startable else []) + ['live']
    elif when == 'past':
        found += (['iplayer'] if bbc else []) + (['catchup'] if archive else [])
    else:
        found += ['unremind' if reminded else 'remind']
    return found + (['remove_recent'] if recent else [])


def iplayer_actions(resumable, watched, continuing, programme):
    """An iPlayer card's actions (the TV page's iPlayer rows), likeliest first."""
    return (['resume' if resumable else 'play', 'unwatched' if watched else 'watched']
            + (['remove_iplayer'] if continuing else []) + (['episodes'] if programme else []))


def publish(values, found):
    for key, value in values.items():
        kodi.set_property('opt.' + key, value)
    for n in range(1, SLOTS + 1):
        key = found[n - 1] if n <= len(found) else ''
        kodi.set_property('opt.%d.key' % n, key)
        kodi.set_property('opt.%d.label' % n, kodi.string(LABELS[key]) if key else '')
        kodi.set_property('opt.%d.icon' % n, ICONS.get(key, ''))


def open_iplayer_card(card):
    """Open the panel for an iPlayer card of the TV page (card: its home.*
    fields: card.title, card.sub, plot, art.landscape, tv.play, tv.iplayer,
    left, playcount)."""
    from . import iplayer
    from urllib.parse import parse_qs, urlsplit
    path = ''.join(parse_qs(urlsplit(card.get('tv.play') or '').query).get('path') or [])
    if not path:
        return False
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


def run_iplayer(key, target):
    import xbmc
    from . import iplayer
    if key in ('resume', 'play'):
        xbmc.executebuiltin('RunPlugin(%s)' % target['play'])
    elif key in ('watched', 'unwatched'):
        # Kodi's play count for the episode's address: our cards' tick and iPlayer WWW's
        # (iplayer.watched); Mark as watched tells the BBC account too, so its Continue
        # watching moves on to the next episode (Mark as unwatched is Kodi's only).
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


def note(when, startable, bbc):
    """Where Start from the beginning plays from, under the list."""
    if when != 'now' or not startable:
        return ''
    return kodi.string(30270) if bbc else kodi.string(30271)


def open_for(name, start=None, recent='', now=None):
    """Open the panel for the channel's programme (start: when it started;
    None: the one on now). Whether it opened."""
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
    reminded = when == 'future' and str(int(show['start'])) in tvrows.load_reminders()
    found = actions(when, bool(channel.get('hasarchive')), startable, bbc, reminded, recent.isdigit())
    title = tvrows.without_marks(show.get('title') or show.get('label') or '')
    today = time.localtime(now)[:3]
    values = {'channel': name, 'title': title, 'plot': show.get('plot') or '',
              # The programme's picture (the guide's), else none; the channel's logo on it.
              'picture': show.get('thumbnail') or '', 'logo': channel.get('icon') or '',
              'times': '%s – %s' % (banner.at(show['start'], today), banner.at(show['end'], today)),
              'live': '1' if when == 'now' else '', 'note': note(when, startable, bbc),
              'target': json.dumps({'channel': name, 'channelid': channel['channelid'], 'start': int(show['start']),
                                    'broadcastid': show.get('broadcastid'), 'title': title, 'recent': recent})}
    publish(values, found)
    kodi.log('Options: %s on %s (%s): %s' % (title, name, when, ', '.join(found)))
    import xbmc
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)
    return True


def run(n):
    """The chosen action (the panel's n-th), on the programme the panel shows."""
    import xbmc
    key = kodi.get_property('opt.%s.key' % n)
    try:
        target = json.loads(kodi.get_property('opt.target') or '{}')
    except ValueError:
        target = {}
    xbmc.executebuiltin('Dialog.Close(%d)' % WINDOW)
    if not key or not target:
        return
    kodi.log('Options: %s on %s' % (key, target.get('title')))
    if target.get('kind') == 'iplayer':
        return run_iplayer(key, target)
    if key == 'from_start':
        if fromstart.play(target['channel'], target['start']):
            xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
    elif key == 'live':
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        kodi.jsonrpc('Player.Open', item={'channelid': int(target['channelid'])})
    elif key == 'iplayer':
        from . import iplayer
        if iplayer.play_programme(target['channel'], target['start']):
            xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
    elif key == 'catchup' and target.get('broadcastid'):
        xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        kodi.jsonrpc('Player.Open', item={'broadcastid': int(target['broadcastid'])})
    elif key in ('remind', 'unremind'):
        from . import tvrows
        tvrows.toggle_reminder(str(target['start']), str(target['channelid']), target.get('title') or '')
        kodi.set_property('tv.refresh', '1')  # the TV page's cards say so
    elif key == 'remove_recent' and str(target.get('recent') or '').isdigit():
        from .plugin import forget_channel
        forget_channel(target['recent'])
        kodi.set_property('tv.refresh', '1')  # the service rebuilds the TV page's rows
