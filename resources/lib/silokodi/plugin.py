# -*- coding: utf-8 -*-
"""The plugin entry point: playback of library items and the add-on's menu.

The plugin runs in a short-lived process per call. Everything that needs the
Silo session goes through the service's loopback relay.
"""
import json
import os
import re
import time

try:
    from urllib.parse import parse_qsl, unquote, urlencode
except ImportError:  # pragma: no cover
    raise

import xbmc
import xbmcgui
import xbmcplugin

# Kept light: Kodi starts a fresh Python for every play and widget refresh,
# and on a 2 GB device the ~7 MB that requests costs is worth saving. Sign-in
# code (which needs requests) is imported only when used.
from . import channels, display, kodi, mapping, pagefacts, tracks
from . import rows as home_cards
from .library import CAST_LIMIT, details_of
from .serviceclient import ask_service
from .store import Store

ADAPTIVE = 'inputstream.adaptive'


def custom_row(handle, slot):
    """A custom menu's row on Skyline's custom page (the widget path the
    skin noted in silo.custom.<slot>.path), as the service keeps it
    (customrows.py): its items at once, each opening or playing its own
    address as before."""
    started = time.time()
    path = xbmcgui.Window(10000).getProperty('silo.custom.%s.path' % slot) if slot.isdigit() else ''
    answer = ask_service('command/custom_row', timeout=30, row=path) if path else {}
    for entry in answer.get('items') or []:
        item = xbmcgui.ListItem(entry.get('label') or '', offscreen=True)
        item.setArt(entry.get('art') or {})
        tag = item.getVideoInfoTag()
        tag.setTitle(entry.get('label') or '')
        tag.setPlot(entry.get('plot') or '')
        if entry.get('runtime'):
            tag.setDuration(int(entry['runtime']))
        if entry.get('type'):
            tag.setMediaType(entry['type'])
        if not entry.get('folder'):
            item.setProperty('IsPlayable', 'true')
        xbmcplugin.addDirectoryItem(handle, entry['file'], item, isFolder=bool(entry.get('folder')))
    xbmcplugin.setContent(handle, 'videos')
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
    kodi.log('Custom row %s: %d items in %.2f s' % (slot, len(answer.get('items') or []), time.time() - started))


def run(argv):
    base, handle = argv[0], int(argv[1])
    if len(argv) > 2 and argv[2].startswith('?custom_row='):
        # Skyline's custom rows: the row's own path follows (raw, with its own
        # ?...&mode=...), so the slot is read before anything parses it.
        return custom_row(handle, argv[2][len('?custom_row='):].split('&', 1)[0])
    params = dict(parse_qsl(argv[2].lstrip('?'))) if len(argv) > 2 else {}
    mode = params.get('mode')
    if mode == 'play':
        return play(handle, params, len(argv) > 3 and argv[3] == 'resume:true')
    if mode in ('listmenu', 'personmenu'):
        # Menu or long OK on Skyline's list pages: Browse, Search, Collection and
        # the person page (zz_skyline_home.xml; personmenu, its older name).
        from .context import list_menu
        return list_menu()
    if mode == 'listinfo':
        # Info on Skyline's Home, Movies, Series and list pages (zz_skyline_home.xml):
        # Silo's info page, as OK opens it; Kodi's own Info opens its bare dialog
        # for the lists filled from a path. Anything but a title: Kodi's Info.
        from .context import focused_title
        found = focused_title()
        if not found:
            xbmc.executebuiltin('Action(Info)')
            return
        if xbmc.getCondVisibility('Window.IsVisible(movieinformation)'):
            # Over an info page (a person's titles): Kodi can't open a second one, so
            # OK's own way, which closes both pages and notes the trail for Back.
            xbmc.executebuiltin('Action(Select)')
            return
        what, kind, ident = found
        if what == 'request':
            return request_info(base, kind, ident)
        return info(kind, ident)
    if mode == 'homeplay':
        # Skyline's Play/Pause key on Home, Movies and Series (zz_skyline_home.xml).
        from .context import home_play
        return home_play()
    if mode == 'homeback':
        # Back on Home (zz_skyline_home.xml): Skyline's TV page, past its preview.
        from .context import home_back
        return home_back()
    if mode == 'infomenu':
        # Menu or long OK on Skyline's info page (zz_skyline_home.xml).
        from .context import info_menu
        return info_menu()
    if mode == 'homemenu':
        # Home's context menu key (zz_skyline_home.xml).
        from .context import home_menu
        return home_menu(params.get('key') == 'menu')
    if mode == 'signin':
        return sign_in()
    if mode == 'display':
        return ask_about_display()
    if mode == 'signout':
        return sign_out()
    if mode == 'profile':
        return switch_profile()
    if mode == 'reload_skin':
        # For skin development: reload the skin's XML without restarting Kodi.
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return xbmc.executebuiltin('ReloadSkin()')
    if mode == 'big_art':
        # Kodi's picture sizes for 4K menus (advancedsettings.xml), or back.
        from . import bigart
        return bigart.choose()
    if mode in ('skin_state', 'skin_option'):
        # A skin's settings screen: how this add-on's screensaver and Kodi's
        # spoiler setting stand, or one switched (skinoptions).
        from . import skinoptions
        return skinoptions.toggle(params.get('name')) if mode == 'skin_option' else skinoptions.state()
    if mode in ('skin_choice', 'skin_reset'):
        # A skin's list of values for a setting (screensaver delay, rewind on
        # unpause, theme volume, My teams), or all its options back to default.
        from . import skinoptions
        return skinoptions.choose(params.get('name')) if mode == 'skin_choice' else skinoptions.reset()
    if mode == 'previous':
        return play_previous(params.get('dbid'))
    if mode == 'show':
        return show_of(params.get('episode'))
    if mode == 'mark':
        return mark(params.get('type'), params.get('dbid'), params.get('action'))
    if mode == 'info':
        # trail=keep: the same page again (after a trailer), with focus=<control>|<item> the
        # card that played it focused (infotrail.py).
        return info(params.get('type'), params.get('dbid'), how=params.get('trail') or 'fresh',
                    restore=focus_param(params.get('focus')))
    if mode == 'infoback':
        # Back on an info page reached from another (Skyline's window 1194): that page again.
        return info_back(base)
    if mode == 'playitem':
        return play_item(params.get('type') or '', params.get('dbid') or '')
    if mode == 'shuffle':
        return shuffle_play(params.get('scope') or '', params.get('id'))
    if mode == 'subtitles':
        return subtitles()
    if mode == 'rate':
        return rate(params.get('id') or '', params.get('current') or '')
    if mode == 'watchlist':
        return toggle_watchlist(params.get('id') or '', params.get('add') == '1')
    if mode == 'track_choice':
        return choose_track(params.get('kind') or 'audio', params.get('id') or '', params.get('type') or '',
                            params.get('dbid') or '')
    if mode == 'sections':
        return sections(base, handle, params.get('type'))
    if mode == 'widget' and params.get('type') == 'missing':
        return person_missing(base, handle, params.get('tmdb'))
    if mode == 'widget':
        return widget(handle, params.get('section') or 'continue_watching', params.get('library'),
                      params.get('collection'), params.get('title'), raw_tail(argv, 'exclude_show'),
                      params.get('person'), params.get('type'))
    if mode == 'recent_channels':
        return recent_channels(base, handle)
    if mode == 'on_now_channels':
        return on_now_channels(base, handle)
    if mode == 'next_on':
        return next_on(base, handle)
    if mode == 'channel_step':
        return channel_step(-1 if params.get('dir') == '-1' else 1)
    if mode == 'last_channel':
        # Left or Right in Live TV with no banner (Skyline's silo_live_left/right): the
        # channel watched before this one, as the OK screen's first.
        return last_channel()
    if mode == 'play_channel':
        return play_channel(params.get('id'))
    if mode == 'play_catchup':
        return play_catchup(params.get('channel'), params.get('start'))
    if mode == 'tv_preview':
        # Skyline's TV page opened: the last channel watched, in its preview box.
        from .tvrows import preview
        return preview()
    if mode == 'tv_watch':
        # Skyline's TV page: a match on several channels.
        from .tvrows import watch
        return watch((params.get('ids') or '').split(','))
    if mode == 'tv_remind':
        return tv_remind(params.get('start') or '', (params.get('ids') or '').split(','), params.get('title') or '')
    if mode == 'banner_step':
        # Left (-1) or Right (+1) in Live TV (Skyline's silo_live_left/right timers,
        # which open the banner first if it isn't up): the programme before or after.
        from . import banner
        return banner.step(-1 if params.get('dir') == '-1' else 1)
    if mode == 'banner_play':
        # OK in Skyline's banner window: play, or set a reminder (the window stays).
        from . import banner
        if banner.play():
            xbmc.executebuiltin('Dialog.Close(%d)' % banner.WINDOW)
        return None
    if mode == 'tv_seek':
        # Live TV's Left / Right while behind live (catch-up), held, and the
        # overlay's bar: seek to a whole minute (catchup.minute_step).
        from . import catchup
        by = params.get('by') or ''
        return catchup.seek(int(by)) if by.lstrip('-').isdigit() else None
    if mode == 'options':
        # Menu in Live TV, the guide and the TV page (Skyline's timers and Home keymap):
        # the options panel (options.py) for the banner's stepped programme, the
        # guide's (channel and date), or the one on now on the channel shown or playing.
        from . import banner, iplayer, options
        if params.get('stepped') == '1':
            shown = banner.props()
            if shown['channel'] and shown['start'].isdigit():
                options.open_for(shown['channel'], int(shown['start']))
        elif params.get('channel'):
            options.open_for(params['channel'], iplayer.guide_start(params.get('date') or ''))
        else:
            options.open_for(banner.shown_name())
        return None
    if mode == 'match_centre':
        # OK on a result or fixture in Skyline's Sports page (matchcentre.py).
        from . import matchcentre
        return matchcentre.open_match(params.get('event') or '', params.get('card') or '')
    if mode == 'sports_hub':
        # The Sports Hub button in Skyline's Live TV overlay, or (full=1) the
        # TV page's Sports button: full screen with the next match (sportshub.py).
        from . import sportshub
        return sportshub.open_hub(params.get('full') == '1')
    if mode == 'camera':
        # A camera's tile on Skyline's Cameras page, or the doorbell panel's OK (cameras.py).
        answer = ask_service('command/camera', timeout=15, id=params.get('id', ''), panel=params.get('panel', ''))
        if answer.get('error'):
            kodi.notify(answer['error'])
        return
    if mode == 'sports_team':
        # The Sports page's Your team button: the Premier League's clubs (sportshub.py).
        from . import sportshub
        return sportshub.pick_team()
    if mode == 'option':
        # OK on an action in the options panel.
        from . import options
        return options.run(params.get('n') or '')
    if mode == 'tv_scrub':
        # The overlay bar's Left / Right move a target; OK or a pause (Skyline's timer) seeks there once.
        from . import catchup
        return catchup.scrub(int(params.get('dir') or 0), params.get('go') == '1')
    if mode == 'forget_channel':
        return forget_channel(params.get('id'))
    if mode == 'youtube':
        # A Sports page highlight on YouTube, played by the YouTube add-on.
        video = re.sub(r'[^A-Za-z0-9_-]', '', params.get('id') or '')
        if video:
            # Home's Continue Watching's YouTube cards (continuerow.py) give where it was
            # left (at, seconds): opened by address, the YouTube add-on starts at the beginning.
            at = int(params.get('at') or 0) if (params.get('at') or '').isdigit() else 0
            options = {'resume': {'hours': at // 3600, 'minutes': at % 3600 // 60, 'seconds': at % 60,
                                  'milliseconds': 0}} if at >= 5 else None
            kodi.jsonrpc('Player.Open', item={'file': 'plugin://plugin.video.youtube/play/?v=%s' % video},
                         **({'options': options} if options else {}))
        return None
    if mode == 'iplayer':
        # A TV page card's iPlayer episode, played by iPlayer WWW (iplayer.py).
        from . import iplayer
        return iplayer.play(params.get('path') or '')
    if mode == 'iplayer_epg':
        # A BBC programme in the guide or banner with no catch-up: on iPlayer, by channel and start.
        from . import iplayer
        start = params.get('start') or ''
        start = int(start) if start.isdigit() else iplayer.guide_start(params.get('date') or '')
        return iplayer.play_programme(params.get('channel') or '', start) if start else None
    if mode == 'episodes':
        # A Silo-style skin's episode row: a season's library episodes with Silo's
        # missing and upcoming ones among them (folder= last, as Kodi writes it).
        return season_row(handle, raw_tail(argv, 'folder'))
    if mode == 'noop':
        return
    if mode == 'gap_request':
        return request_season(params.get('series') or '', params.get('season') or '', params.get('title') or '')
    if mode == 'videos':
        return videos(base, handle, params.get('id'))
    if mode == 'also_in':
        return also_in(base, handle, params.get('id'))
    if mode == 'cast':
        return cast(base, handle, params.get('type'), params.get('dbid'), params.get('rtype'), params.get('tmdb'))
    if mode == 'person':
        # The name as the skin wrote it (it can't URL-encode one), last in the path.
        return person_page(params.get('id'), raw_tail(argv, 'name'))
    if mode == 'requests':
        # The skin can't URL-encode the search words, so take them as written
        # (they may hold & or =), up to the refresh suffix.
        query = argv[2] if len(argv) > 2 else ''
        words = unquote(query.split('search=', 1)[1].rsplit('&refresh=', 1)[0]) if 'search=' in query else ''
        row = 'search:' + words if words else params.get('row') or 'mine'
        return request_row(base, handle, row)
    if mode == 'request_info':
        return request_info(base, params.get('type') or 'movie', params.get('tmdb') or '')
    if mode == 'request':
        return make_request(params.get('type') or 'movie', params.get('tmdb') or '')
    if mode == 'collections':
        return collections(base, handle, params.get('libraries') or '', int(params.get('top') or 0))
    if mode in ('sync', 'fullsync', 'libraries', 'reset', 'top10'):
        return command(mode)
    return menu(base, handle)


def play(handle, params, resume):
    answer = ask_service('play', id=params.get('id', ''), resume='1' if resume else '0')
    if answer.get('error'):
        kodi.notify(answer['error'])
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return
    item = xbmcgui.ListItem(answer.get('title') or '', path=answer['url'], offscreen=True)
    item.setContentLookup(False)
    if answer.get('mime_type'):
        item.setMimeType(answer['mime_type'])
    if answer.get('hls') and xbmc.getCondVisibility('System.AddonIsEnabled(%s)' % ADAPTIVE):
        item.setProperty('inputstream', ADAPTIVE)
    if answer.get('start_offset'):
        item.setProperty('StartOffset', '%.3f' % answer['start_offset'])
    if answer.get('subtitles'):
        item.setSubtitles(answer['subtitles'])
    # Silo lists its own subtitles; don't let Kodi scan a "folder" on the server.
    item.setProperty('no-ext-subs-scan', 'true')
    xbmcplugin.setResolvedUrl(handle, True, item)


def sign_in():
    from . import auth
    store = Store(kodi.profile_dir())
    if auth.sign_in(store):
        ask_service('command/signed_in', timeout=10)
        kodi.notify(kodi.string(30107) % (store.get('profile_name') or store.get('username') or ''))
        # From the settings screen (its Sign in button), the answers would be lost
        # when it closes (kodi.save_settings): the service asks on Home instead.
        if not kodi.settings_open():
            display.ask_once(store)


def ask_about_display():
    """The service's once-only question for those already signed in."""
    display.ask_once(Store(kodi.profile_dir()))


def switch_profile():
    """Watch as another of the account's Silo profiles: the service then
    brings Home's rows, Requests and watch states in line with it."""
    from . import auth
    from .api import ApiError, SiloClient
    store = Store(kodi.profile_dir())
    client = SiloClient(store, kodi.version(), xbmc.getInfoLabel('System.FriendlyName'))
    try:
        switched = auth.choose_profile(store, client, switching=True)
    except ApiError as error:
        from . import errors
        kodi.log_warning('Switching profile: %s' % error)
        kodi.notify(errors.plain(error))
        return
    if switched:
        ask_service('command/profile_switched', timeout=10)
        kodi.notify(kodi.string(30159) % (store.get('profile_name') or ''))
        xbmc.executebuiltin('Container.Refresh')


def sign_out():
    if not xbmcgui.Dialog().yesno('KodiConnectForSilo', kodi.string(30108)):
        return
    answer = ask_service('command/signout', timeout=20)
    kodi.notify(answer['error'] if answer.get('error') else kodi.string(30295))


def command(name):
    if name == 'reset' and not xbmcgui.Dialog().yesno('KodiConnectForSilo', kodi.string(30109)):
        return
    if name == 'libraries':
        return choose_libraries()
    if name == 'top10':
        return choose_top10()
    answer = ask_service('command/%s' % name, timeout=10)
    if answer.get('error'):
        kodi.notify(answer['error'])
    elif name == 'fullsync':
        kodi.notify(kodi.string(30213 if answer.get('waiting') else 30212))


def choose_libraries():
    answer = ask_service('command/list_libraries', timeout=20)
    if answer.get('error'):
        kodi.notify(answer['error'])
        return
    libraries = answer.get('libraries') or []
    if not libraries:
        kodi.notify(kodi.string(30110))
        return
    labels = ['%s (%s)' % (library['name'], library['type']) for library in libraries]
    selected = [index for index, library in enumerate(libraries) if library['synced']]
    chosen = xbmcgui.Dialog().multiselect(kodi.string(30111), labels, preselect=selected)
    if chosen is None:
        return
    excluded = [library['id'] for index, library in enumerate(libraries) if index not in chosen]
    kodi.save_settings({'excluded_libraries': ','.join(excluded)})
    ask_service('command/sync', timeout=10)


def choose_top10():
    """Which Home rows are drawn as Netflix's Top 10 (numbered, a numeral
    beside each poster). Silo's poster rows only: its Continue Watching style
    rows have their own cards."""
    answer = ask_service('command/sections', timeout=20)
    if answer.get('error'):
        kodi.notify(answer['error'])
        return
    rows = [row for row in answer.get('sections') or [] if not row.get('wide')]
    chosen = xbmcgui.Dialog().multiselect(kodi.string(30183), [row['title'] for row in rows],
                                          preselect=[index for index, row in enumerate(rows) if row.get('ranked')])
    if chosen is None:
        return
    kodi.save_settings({'top10_rows': ','.join(str(rows[index]['id']) for index in chosen) or 'none'})
    ask_service('command/top10', timeout=10)


CHANNEL_FIELDS = ['channelnumber', 'icon', 'broadcastnow', 'hidden']


def tv_channels(fields=None):
    return (kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv', properties=fields or CHANNEL_FIELDS)
            or {}).get('channels') or []


def playing_channel():
    """The Live TV channel playing, by its Kodi id, or None."""
    for player in kodi.jsonrpc('Player.GetActivePlayers') or []:
        item = (kodi.jsonrpc('Player.GetItem', playerid=player['playerid'], properties=[]) or {}).get('item') or {}
        if item.get('type') == 'channel':
            return item.get('id')
    return None


def channel_item(base, channel, menu=False):
    """A channel as Skyline's Live TV cards show it: what's on, its picture,
    progress, time left and LIVE. silo.* properties carry what Kodi gives
    only to its own channel items."""
    import datetime
    from . import tvrows
    now = channel.get('broadcastnow') or {}
    item = xbmcgui.ListItem(channel.get('label') or '', offscreen=True)
    item.setArt({'icon': channel.get('icon') or '', 'thumb': channel.get('icon') or ''})
    stop = tvrows.broadcast_stop(now)
    item.setProperties({'silo.channelid': str(channel['channelid']), 'silo.channel': channel.get('label') or '',
                        'silo.number': str(channel.get('channelnumber') or ''),
                        'silo.now': now.get('title') or '',
                        'silo.progress': str(int(now.get('progresspercentage') or 0)),
                        # As the TV page's cards: the programme's picture, its time left, live.
                        'silo.picture': now.get('thumbnail') or '',
                        'silo.left': tvrows.left(stop, datetime.datetime.now(datetime.timezone.utc)) if stop else '',
                        'silo.live': '1' if channels.is_live(now.get('genre')) else ''})
    if menu:
        item.addContextMenuItems([(kodi.string(30168), 'RunPlugin(%s?mode=forget_channel&id=%d)'
                                   % (base, channel['channelid']))])
    return item


def recent_channels(base, handle):
    """Live TV's recently watched channels for a Silo-style skin's row, as
    TiviMate's: newest first, not the playing one, none the viewer removed."""
    for channel in channels.recent(tv_channels(), channels.last_watched(), playing_channel(), channels.load_removed()):
        xbmcplugin.addDirectoryItem(handle, '%s?mode=play_channel&id=%d' % (base, channel['channelid']),
                                    channel_item(base, channel, menu=True), isFolder=False)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def on_now_channels(base, handle):
    """Skyline's Live TV overlay, On now: every other channel and what's on, by number."""
    for channel in channels.on_now(tv_channels(), playing_channel()):
        xbmcplugin.addDirectoryItem(handle, '%s?mode=play_channel&id=%d' % (base, channel['channelid']),
                                    channel_item(base, channel), isFolder=False)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


MINI_CARDS = 40  # Skyline's mini TV guide's places (MINI_CARDS there)
MINI_FIELDS = ('name', 'logo', 'now', 'started', 'progress', 'live', 'next', 'next_time', 'channelid', 'playing',
               'quality')


def mini_cards(found=None, playing=None, uhd=None):
    """Skyline's mini TV guide (Right in Live TV, as Sky's) as {field: text}
    (MINI_FIELDS): every channel by number from the playing one (its wrapping
    list opens on it), with what's on (started when, how far in, LIVE),
    what's next, and HD / UHD (the playlist's UHD channels: tv.uhd). The
    service publishes them (silokodi.mini.N.*), so the panel opens with
    them: a plugin listing arrived after it."""
    if found is None:
        playing = playing_channel()
        found = tv_channels(CHANNEL_FIELDS + ['broadcastnext'])
    uhd = kodi.get_property('tv.uhd') if uhd is None else uhd
    cards = []
    for channel in channels.from_playing(found, playing)[:MINI_CARDS]:
        on, nxt = channel.get('broadcastnow') or {}, channel.get('broadcastnext') or {}
        started = channels.utc_seconds(on['starttime']) if on.get('starttime') else None
        after = channels.utc_seconds(nxt['starttime']) if nxt.get('starttime') else None
        from . import tvrows
        # Nothing on (the Match day channel between matches): its name, not an empty row.
        cards.append({'name': channel.get('label') or '', 'logo': channel.get('icon') or '',
                      'now': tvrows.without_marks(on.get('title') or '') or channel.get('label') or '',
                      'started': kodi.clock(started) if started else '',
                      'progress': str(int(on.get('progresspercentage') or 0)),
                      'live': '1' if channels.is_live(on.get('genre')) else '',
                      'next': tvrows.without_marks(nxt.get('title') or ''),
                      'next_time': kodi.clock(after) if after else '',
                      'channelid': str(channel['channelid']),
                      'playing': '1' if channel.get('channelid') == playing else '',
                      'quality': 'UHD' if '|%s|' % (channel.get('label') or '') in uhd else 'HD'})
    return cards


NEXT_ON = 10  # programmes in the overlay's Next on row


def next_on(base, handle):
    """Skyline's Live TV overlay, Next on <channel>: the playing channel's
    programmes after the one on now; OK sets or removes a reminder (tv_remind)."""
    from urllib.parse import quote
    from . import banner, tvrows
    playing = playing_channel()
    channel = next((c for c in tv_channels() if c.get('channelid') == playing), None)
    if channel:
        now = time.time()
        for show in banner.following(banner.broadcasts(channel, now), now, NEXT_ON):
            title = tvrows.without_marks(show.get('title') or '')
            item = xbmcgui.ListItem(title, offscreen=True)
            item.setArt({'icon': channel.get('icon') or '', 'thumb': show.get('thumbnail') or channel.get('icon') or ''})
            item.setProperties({'silo.channelid': str(playing), 'silo.channel': channel.get('label') or '',
                                'silo.now': '%s  %s' % (kodi.clock(show['start']), title),
                                # Not LIVE: it hasn't started (the card's time says when).
                                'silo.picture': show.get('thumbnail') or '', 'silo.progress': '0', 'silo.live': ''})
            xbmcplugin.addDirectoryItem(handle, '%s?mode=tv_remind&start=%d&ids=%d&title=%s'
                                        % (base, show['start'], playing, quote(title)), item, isFolder=False)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def channel_step(step):
    """The overlay's previous / next channel buttons: the channel before or
    after the playing one by number."""
    found = channels.neighbour(tv_channels(), playing_channel(), step)
    if found:
        kodi.jsonrpc('Player.Open', item={'channelid': found['channelid']})
        recent_reload(found['channelid'])


def last_channel():
    """The channel watched before the playing one, played (even one removed
    from the OK screen's row: that only tidies the row)."""
    before = channels.previous(tv_channels(), channels.last_watched(), playing_channel())
    if not before:
        kodi.notify('No other channel watched yet')
        return
    kodi.log('Live TV: back to %s' % before.get('label'))
    kodi.jsonrpc('Player.Open', item={'channelid': before['channelid']})
    recent_reload(before['channelid'])


def recent_reload(channel_id):
    """Once the channel switched to is playing, have Skyline reload its recent
    channels row (silokodi.recent_changed in its path), so the next Left/Right
    lists the channel just left first."""
    monitor = xbmc.Monitor()
    for _ in range(40):
        if playing_channel() == channel_id or monitor.waitForAbort(0.25):
            break
    kodi.set_property('recent_changed', str(int(time.time())))


def play_channel(channel_id):
    if not str(channel_id or '').isdigit():
        return
    if playing_channel() == int(channel_id):
        # Already playing (Skyline's TV page shows it in its preview): full screen.
        xbmc.executebuiltin('ActivateWindow(fullscreenvideo)')
        return
    kodi.jsonrpc('Player.Open', item={'channelid': int(channel_id)})
    recent_reload(int(channel_id))


def tv_remind(start, ids, title):
    """Skyline's TV page: an upcoming match's reminder, set or removed; the
    service says when it starts and offers to play it. A fixture the guide
    doesn't list yet has no channels (ids): they're filled in once it does."""
    from .tvrows import toggle_reminder
    ids = [i for i in ids if i]
    if not start.isdigit():
        return
    on = toggle_reminder(start, ids, title)
    kodi.notify(kodi.string(30223) % title if on else kodi.string(30224) % title)
    kodi.set_property('tv.refresh', '1')  # the card says so
    if xbmc.getCondVisibility('Window.IsVisible(1184) | Window.IsVisible(1186)'):  # and the Sports Hub's
        from . import sportshub
        sportshub.publish(online=False)
    if kodi.get_property('mc.start') == start:  # and the match centre's button
        kodi.set_property('mc.reminded', '1' if on else '')



forget_channel = channels.forget  # long press on a recent channel (options, context)


RESTART_AFTER = 5 * 60   # a programme this far in is worth restarting; before, the one just ended
RESTART_CARDS = 24  # Skyline 0.28.0+ has as many places (RAIL_CARDS)
FILLER = re.compile(r'^This is |off ?air|no event', re.I)  # a part-time channel between events


def restart_choices(found, watched, now, earlier=None):
    """Skyline's guide's "Restart what's on now", as Sky Stream's: the
    programmes on now on catch-up channels, to their end; in a programme's
    first RESTART_AFTER, the one that just ended (earlier(channel, start):
    the programme ending as it starts, or None), so the row stays full
    around the hour, when most channels change programme at once. The
    channels watched most recently first, then by number.
    [(channel, programme, its start and end epoch seconds)]."""
    from .channels import utc_seconds
    out = []
    for channel in found:
        on = channel.get('broadcastnow') or {}
        if channel.get('hidden') or not channel.get('hasarchive') or not on.get('starttime') or not on.get('endtime'):
            continue
        start, end = utc_seconds(on['starttime']), utc_seconds(on['endtime'])
        if now - start < RESTART_AFTER:
            on = earlier(channel, start) if earlier else None
            if not on or not on.get('starttime') or not on.get('endtime'):
                continue
            start, end = utc_seconds(on['starttime']), utc_seconds(on['endtime'])
        if FILLER.search(on.get('title') or ''):
            continue
        out.append((channel, on, start, end))
    out.sort(key=lambda c: (-watched.get(c[0].get('channelid'), 0), c[0].get('channelnumber') or 9999))
    return out[:RESTART_CARDS]


def ended_before(channel, start):
    """The channel's programme that ended as the one on now started (Kodi's
    guide), for restart_choices; None if the guide has a gap there."""
    from .channels import utc_seconds
    broadcasts = (kodi.jsonrpc('PVR.GetBroadcasts', channelid=channel['channelid'],
                               properties=['title', 'plot', 'thumbnail', 'genre', 'starttime', 'endtime']) or {}) \
        .get('broadcasts') or []
    return next((b for b in broadcasts if b.get('endtime') and abs(utc_seconds(b['endtime']) - start) <= 60), None)


RESTART_FIELDS = ('title', 'started', 'thumb', 'logo', 'plot', 'minutes', 'length', 'quality', 'live', 'channelid', 'start')


def restart_cards(now=None):
    """The restart row's cards as {field: text} (RESTART_FIELDS), for the
    service to publish (silokodi.restart.N.*): Skyline's guide draws them at
    once, where a plugin listing took about 5 s to arrive."""
    from . import tvrows
    now = now or time.time()
    uhd = kodi.get_property('tv.uhd')  # tvrows.playlist_uhd's "|name|name|"
    cards = []
    for channel, on, start, end in restart_choices(tv_channels(CHANNEL_FIELDS + ['hasarchive']),
                                                   channels.last_watched(), now, ended_before):
        cards.append({'title': tvrows.without_marks(on.get('title') or ''),
                      'started': 'Started at %s' % kodi.clock(start),
                      'thumb': on.get('thumbnail') or '', 'logo': channel.get('icon') or '',
                      'plot': on.get('plot') or '', 'minutes': str(int((end - start) // 60)),
                      'length': tvrows.length(end - start),
                      'quality': 'UHD' if '|%s|' % (channel.get('label') or '') in uhd else 'HD',
                      'live': '1' if channels.is_live(on.get('genre')) else '',
                      'channelid': str(channel['channelid']), 'start': str(int(start))})
    return cards



def play_catchup(channel_id, start):
    """Skyline's Catch up card: the channel's programme that started at start
    (epoch seconds), from catch-up; Kodi's IPTV add-on builds the archive's
    address from the programme's id, found among the channel's broadcasts."""
    if not str(channel_id or '').isdigit() or not str(start or '').isdigit():
        return
    import datetime
    wanted = datetime.datetime.fromtimestamp(int(start), datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    broadcasts = (kodi.jsonrpc('PVR.GetBroadcasts', channelid=int(channel_id), properties=['starttime']) or {}) \
        .get('broadcasts') or []
    found = next((b for b in broadcasts if b.get('starttime') == wanted), None)
    kodi.log('Catch up: channel %s at %s: %s' % (channel_id, wanted, 'programme %s' % found['broadcastid']
                                                                   if found else 'not in Kodi\'s guide'))
    if found:
        kodi.jsonrpc('Player.Open', item={'broadcastid': found['broadcastid']})
    else:
        kodi.notify('That programme is no longer in the guide')



def videos(base, handle, content_id):
    """A title's YouTube videos (trailers and more, from Silo) for a Silo-style
    skin's info page row; the skin plays one through the YouTube add-on."""
    answer = ask_service('command/videos', timeout=15, id=content_id) if content_id else {}
    for video in answer.get('videos') or []:
        listitem = xbmcgui.ListItem(video['name'], 'YouTube', offscreen=True)
        listitem.setArt({'thumb': video['thumb'], 'icon': video['thumb']})
        listitem.setProperty('silo.thumb', video['thumb'])  # as the info page's file has it
        listitem.setProperty('silo.video.key', video['key'])
        xbmcplugin.addDirectoryItem(handle, base + '?mode=videos', listitem, isFolder=False)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def cast(base, handle, kind, dbid, request_type=None, tmdb_id=None):
    """A title's cast for a Silo-style skin's info page: name, role and
    photo. The skin's own list, as Kodi's (control 50) searches the library
    for a name when one is chosen; the skin opens the person page. A title
    not in the library (a request's info page) has no dbid: its cast comes
    from Silo's request details by TMDB id."""
    people = []
    if kind in ('movie', 'tvshow', 'episode') and str(dbid or '').isdigit() and int(dbid) > 0:
        details, _ = details_of(kind, int(dbid))
        people = sorted((details or {}).get('cast') or [], key=lambda person: person.get('order', 999))
    elif request_type and str(tmdb_id or '').isdigit():
        summary = ask_service('command/request_detail', timeout=30, type=request_type, tmdb=tmdb_id)
        people = summary.get('cast') or [] if not summary.get('error') else []
    for person in people:
        listitem = xbmcgui.ListItem(person.get('name') or '', person.get('role') or '', offscreen=True)
        listitem.setArt({'thumb': person.get('thumbnail') or '', 'icon': person.get('thumbnail') or ''})
        # As the info page's file has them (no label2 or art in a playlist).
        listitem.setProperty('silo.role', person.get('role') or '')
        listitem.setProperty('silo.thumb', person.get('thumbnail') or '')
        xbmcplugin.addDirectoryItem(handle, base + '?mode=person', listitem, isFolder=False)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def person_page(content_id, name):
    """Open a Silo-style skin's person page (window 1195) for a title's cast
    member: the person's facts as Home window properties (silo.person.*);
    the page lists their titles itself (mode=widget&person=...)."""
    answer = ask_service('command/person', timeout=15, id=content_id or '', name=name or '')
    if answer.get('error'):
        kodi.notify('No details for %s' % name if answer['error'] == 'not found' else answer['error'])
        return
    home = xbmcgui.Window(10000)
    for key in ('id', 'tmdb', 'name', 'bio', 'born', 'age', 'died', 'place', 'photo'):
        home.setProperty('silo.person.%s' % key, answer.get(key) or '')
    home.setProperty('silo.person.type', '')  # All
    xbmc.executebuiltin('ActivateWindow(1195)')


def person_missing(base, handle, tmdb_id):
    """The person page's Not on server: titles to request (credits.py)."""
    from . import credits
    for card in credits.missing(tmdb_id):
        url = '%s?%s' % (base, urlencode({'mode': 'request', 'type': card['type'], 'tmdb': card['tmdb']}))
        xbmcplugin.addDirectoryItem(handle, url, request_listitem(card), isFolder=False)
    xbmcplugin.setContent(handle, 'videos')
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def raw_tail(argv, key):
    """A parameter a skin can't URL-encode (a title, search words): taken as
    written, from key= to the end, so it must come last in the path."""
    query = argv[2] if len(argv) > 2 else ''
    marker = '&%s=' % key
    if marker not in query and not query.lstrip('?').startswith(key + '='):
        return ''
    return unquote(query.split(key + '=', 1)[1])


def widget(handle, section, library=None, collection=None, title=None, exclude_show='', person=None, kind=None):
    """A Silo row (a home row, Continue Watching by default, a library's own
    row, or one of its collections) for a skin widget, as the matching Kodi
    library items so art, resume and play behave as usual. exclude_show
    leaves out a show's episodes (Up Next's row skips the show it offers).
    person lists a person's titles (kind: movie, series or both)."""
    query = {'section': section}
    if person:
        query.update(person=person, type=kind or '')
    if library:
        query['library'] = library
    if collection:
        query['collection'] = collection
    if title:
        xbmcplugin.setPluginCategory(handle, title)
    started = time.time()
    answer = ask_service('command/widget', timeout=20, **query)
    asked = time.time()
    if answer.get('title'):
        # Names the folder when the row is browsed rather than used as a widget.
        xbmcplugin.setPluginCategory(handle, answer['title'])
    kinds = set()
    shows = {}  # an episode's show, read once per row
    for entry in answer.get('items') or []:
        item = library_item(entry['type'], entry['kodi_id'], shows, entry.get('cached'))
        if item:
            url, listitem, folder = item
            if exclude_show and listitem.getVideoInfoTag().getTVShowTitle() == exclude_show:
                continue
            listitem.setProperty('silo.tint', entry.get('tint') or '')
            if entry.get('next') and not listitem.getProperty('silo.left'):
                listitem.setProperty('silo.left', home_cards.NEXT_EPISODE)
            if entry.get('dismiss'):
                listitem.setProperty('silo.dismiss', '1')
            if entry.get('rank'):
                listitem.setProperty('silo.rank', entry['rank'])
            if entry.get('place'):
                listitem.setProperty('silo.place', entry['place'])
            if entry.get('caption'):
                # A card's own line under its title (Coming Soon's date and episode).
                listitem.setProperty('silo.caption', entry['caption'])
            kinds.add(entry['type'])
            xbmcplugin.addDirectoryItem(handle, url, listitem, isFolder=folder)
    # A skin draws a folder by its content: posters for films and shows.
    xbmcplugin.setContent(handle, {frozenset(['movie']): 'movies', frozenset(['episode']): 'episodes',
                                   frozenset(['tvshow']): 'tvshows'}.get(frozenset(kinds), 'videos'))
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
    # How long a row takes, and where: the service (Silo) or Kodi's library.
    kodi.log('Row %s%s: %d items, %.2f s from the service, %.2f s from Kodi\'s library (%.2f s in JSON-RPC)'
             % (section, '/' + library if library else '', len(answer.get('items') or []), asked - started,
                time.time() - asked, kodi.JSONRPC_SECONDS[0]))


def request_row(base, handle, row):
    """A Requests row: titles in the library as their Kodi items, the rest
    as cards a Silo-style skin can request from (silo.request.* properties)."""
    answer = ask_service('command/requests', timeout=30, row=row)
    if answer.get('error'):
        kodi.notify(answer['error'])
    for card in answer.get('cards') or []:
        if card.get('kodi_id'):
            item = library_item(card['kind'], card['kodi_id'])
            if item:
                item[1].setProperty('silo.request.label', card.get('label') or '')
                item[1].setProperty('silo.request.tint', card.get('tint') or '')
                # Silo's tags and line for a title in the library, as on the Requests page.
                item[1].setProperties({'silo.request.library': '1', 'silo.request.status': 'Available',
                                       'silo.request.caption': home_cards.type_year(card)})
                xbmcplugin.addDirectoryItem(handle, item[0], item[1], isFolder=item[2])
            continue
        url = '%s?%s' % (base, urlencode({'mode': 'request', 'type': card['type'], 'tmdb': card['tmdb']}))
        xbmcplugin.addDirectoryItem(handle, url, request_listitem(card), isFolder=False)
    xbmcplugin.setContent(handle, 'videos')
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def request_listitem(card):
    """A title Silo can request as a Kodi item: TMDB art and info, and the
    silo.request.* properties a Silo-style skin draws and requests from."""
    listitem = xbmcgui.ListItem(card['title'], offscreen=True)
    listitem.setArt({'poster': card['poster'], 'thumb': card['poster'], 'fanart': card['backdrop']})
    tag = listitem.getVideoInfoTag()
    tag.setTitle(card['title'])
    tag.setPlot(card['overview'])
    if card.get('year'):
        tag.setYear(int(card['year']))
    if card.get('rating'):
        tag.setRating(float(card['rating']), 0, 'themoviedb', True)
    listitem.setProperties({'silo.request.type': card['type'], 'silo.request.tmdb': str(card['tmdb']),
                            'silo.request.label': card['label'], 'silo.request.state': card['state'],
                            'silo.request.tint': card.get('tint') or '',
                            'silo.request.requestable': 'true' if card['requestable'] else 'false',
                            'silo.rating': 'TMDB %.1f' % card['rating'] if card.get('rating') else '',
                            # The hero's and info page's TMDB mark, as a library title's.
                            'silo.rating.tmdb': '%.1f' % card['rating'] if card.get('rating') else '',
                            # Silo's tags on the poster and its line under it ("MOVIE · 2026").
                            'silo.request.library': '1' if card['state'] == 'available' else '',
                            'silo.request.status': 'Available' if card['state'] == 'available' else card['label'],
                            'silo.request.caption': home_cards.type_year(card)})
    return listitem


def request_info(base, media_type, tmdb_id, how='fresh', restore=None):
    """Open a requestable title's info page with Silo's full details: cast,
    genres, network or studio, and its recommendations as More Like This."""
    summary = ask_service('command/request_detail', timeout=30, type=media_type, tmdb=tmdb_id)
    if summary.get('error') or not summary.get('card'):
        return kodi.notify(summary.get('error') or 'Not found on Silo')
    listitem = request_listitem(summary['card'])
    tag = listitem.getVideoInfoTag()
    tag.setMediaType('tvshow' if media_type == 'series' else 'movie')
    genres = summary.get('genres') or []
    tag.setGenres(genres)
    # The facts line as a library title's: its first two genres.
    listitem.setProperties({'silo.genre': genres[0] if genres else '', 'silo.genres': ', '.join(genres[:2])})
    tag.setStudios(summary.get('studios') or [])
    tag.setDirectors(summary.get('directors') or [])
    tag.setTagLine(summary.get('tagline') or '')
    tag.setTvShowStatus(summary.get('status') or '')
    tag.setMpaa(summary.get('mpaa') or '')
    if summary.get('runtime'):
        tag.setDuration(summary['runtime'] * 60)
    tag.setCast([xbmc.Actor(person['name'], person['role'], index, person['thumbnail'])
                 for index, person in enumerate(summary.get('cast') or [])])
    if summary.get('season_count'):
        listitem.setProperty('silo.request.seasons', str(summary['season_count']))
        listitem.setProperty('TotalSeasons', str(summary['season_count']))
    similar = urlencode({'mode': 'requests', 'row': 'similar:%s:%s' % (media_type, tmdb_id)})
    listitem.setProperty('silo.similar', '%s?%s' % (base, similar))
    # Its cast from these details (the plugin's cast list asked Silo again).
    info_lists(listitem, home_cards.cast_entries([dict(person, order=index) for index, person
                                                  in enumerate(summary.get('cast') or [])]), [])
    from . import infotrail
    infotrail.shown(listitem, {'mode': 'request_info', 'type': media_type, 'tmdb': tmdb_id}, how, restore)
    xbmcgui.Dialog().info(listitem)


def make_request(media_type, tmdb_id):
    """Ask, then request a title from Silo: for a series with several seasons
    still to get, choose which. The skin's rows reload after."""
    summary = ask_service('command/request_detail', timeout=30, type=media_type, tmdb=tmdb_id)
    if summary.get('error') or not summary.get('requestable'):
        return kodi.notify(summary.get('error') or summary.get('reason') or 'Not available to request')
    title, seasons = summary.get('title') or '', summary.get('seasons') or []
    chosen = []
    if media_type == 'series' and len(seasons) > 1:
        picked = xbmcgui.Dialog().multiselect('Request %s: which seasons?' % title,
                                              [season['label'] for season in seasons],
                                              preselect=list(range(len(seasons))))
        if not picked:
            return
        chosen = [seasons[index]['number'] for index in picked]
    elif not xbmcgui.Dialog().yesno('Silo', 'Request %s?' % title):
        return
    answer = ask_service('command/request', timeout=30, type=media_type, tmdb=tmdb_id,
                         seasons=','.join(str(number) for number in chosen))
    if answer.get('error'):
        return kodi.notify(answer['error'])
    kodi.notify('%s: %s' % (answer.get('title') or title, answer.get('state') or 'Requested'))
    kodi.set_property('library_updated', str(int(time.time())))


def add_collection(base, handle, card):
    """One collection as a folder opening its titles: poster, count and, when
    known, its first titles' posters and backdrop."""
    item = xbmcgui.ListItem(card['title'], offscreen=True)
    # A property, not label2: Kodi overwrites a folder's label2 with sort details.
    item.setProperty('silo.count', str(card.get('count') or ''))
    art = {'poster': card['poster'], 'thumb': card['poster']} if card.get('poster') else {}
    if card.get('hero') or card.get('backdrop'):
        # Its first title's backdrop, at the relay's lasting address when
        # known: a skin's hero behind the card and on the collection's page.
        art['fanart'] = card.get('hero') or card['backdrop']
    item.setArt(art)
    # Its first titles' posters, for a Silo-style skin's fanned card.
    for number, url in enumerate(card.get('fan') or [], 1):
        item.setProperty('silo.fan%d' % number, url)
    item.getVideoInfoTag().setPlot('%d titles' % (card.get('count') or 0))
    query = {'mode': 'widget', 'section': 'collection', 'library': card['library'], 'collection': card['id'],
             'title': card['title']}
    xbmcplugin.addDirectoryItem(handle, '%s?%s' % (base, urlencode(query)), item, isFolder=True)


def also_in(base, handle, content_id):
    """The library collections a film or series is in (Silo's "Also in"), for
    a Silo-style skin's info page row; each opens the collection's titles."""
    answer = ask_service('command/also_in', timeout=15, id=content_id) if content_id else {}
    for card in answer.get('collections') or []:
        add_collection(base, handle, card)
    xbmcplugin.setContent(handle, 'sets')
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def collections(base, handle, library_ids, top=0):
    """Silo's Collections section for a page's libraries: each collection a
    folder with its poster and count, opening its titles. top: only the
    biggest few, then a "See all" folder (a page's Collections row)."""
    answer = ask_service('command/collections', timeout=20, libraries=library_ids)
    if answer.get('error'):
        kodi.notify(answer['error'])
    xbmcplugin.setPluginCategory(handle, 'Collections')
    cards = answer.get('collections') or []
    if top:
        cards = sorted(cards, key=lambda card: -(card.get('count') or 0))[:top]
    for card in cards:
        add_collection(base, handle, card)
    if top and len(answer.get('collections') or []) > len(cards):
        more = xbmcgui.ListItem(kodi.string(30165), offscreen=True)
        more.setProperty('silo.see_all', 'true')
        xbmcplugin.addDirectoryItem(handle, '%s?%s' % (base, urlencode({'mode': 'collections', 'libraries': library_ids})),
                                    more, isFolder=True)
    xbmcplugin.setContent(handle, 'sets')
    # A Silo-style skin shows this folder as fanned cards (Container.Property(silo.fans)).
    xbmcplugin.setProperty(handle, 'silo.fans', 'true')
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def sections(base, handle, kind=None):
    """Every row on the profile's Silo home screen, each usable as a widget;
    with kind (such as collection), only rows of that type."""
    answer = ask_service('command/sections', timeout=20)
    if answer.get('error'):
        kodi.notify(answer['error'])
    if kind == 'collection':
        xbmcplugin.setPluginCategory(handle, 'Collections')
    for section in answer.get('sections') or []:
        if kind and section.get('type') != kind:
            continue
        item = xbmcgui.ListItem(section['title'], offscreen=True)
        item.setArt({'icon': 'DefaultVideoPlaylists.png'})
        xbmcplugin.addDirectoryItem(handle, '%s?%s' % (base, urlencode({'mode': 'widget', 'section': section['id']})),
                                    item, isFolder=True)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


SEASON_FOLDER = re.compile(r'tvshows/titles/(\d+)/(-?\d+)/')
ROW_EPISODE_FIELDS = ['title', 'plot', 'runtime', 'art', 'resume', 'playcount', 'file', 'firstaired',
                      'showtitle', 'season', 'episode', 'tvshowid']


def season_row(handle, folder):
    """A season's episode cards (folder: Kodi's videodb path of the season,
    as its seasons list gives it): its episodes in the library, as Kodi's own
    list has them, with the ones Silo knows but hasn't got (episodegaps) in
    their places."""
    from . import episodegaps
    found = SEASON_FOLDER.search(folder or '')
    if not found:
        return xbmcplugin.endOfDirectory(handle, succeeded=False)
    show_id, season = int(found.group(1)), int(found.group(2))
    episodes = (kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=show_id, season=season,
                             properties=ROW_EPISODE_FIELDS, sort={'method': 'episode'}) or {}).get('episodes') or []
    show = (kodi.jsonrpc('VideoLibrary.GetTVShowDetails', tvshowid=show_id, properties=['file', 'title', 'art'])
            or {}).get('tvshowdetails') or {}
    series = mapping.content_id_from_path(show.get('file') or '')
    gaps = {'episodes': [], 'request': None}
    if series and season > 0:
        gaps = ask_service('command/episode_gaps', timeout=5, id=series, season=season)
        if gaps.get('error'):
            kodi.log_warning('Missing and upcoming episodes: %s' % gaps['error'])
            gaps = {'episodes': [], 'request': None}
    by_number = {episode.get('episode'): episode for episode in episodes}
    items = []
    for what, value in episodegaps.entries(list(by_number), gaps.get('episodes') or []):
        if what == 'episode':
            episode = by_number[value]
            items.append((episode['file'], row_episode(episode), False))
        else:
            # Not playable: the skin runs its silo.gap.action instead.
            items.append(('plugin://plugin.video.kodiconnectforsilo/?mode=noop',
                          gap_card(what, value, season, show, series, gaps.get('request')), False))
    xbmcplugin.setContent(handle, 'episodes')
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_UNSORTED)
    xbmcplugin.addDirectoryItems(handle, items, len(items))
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def row_episode(episode):
    """A library episode as Kodi's own list has it: its id, art (the air date
    as 'siloaired' with it), watched and resume marks."""
    item = xbmcgui.ListItem(episode.get('title') or '', offscreen=True)
    item.setArt(episode.get('art') or {})
    tag = item.getVideoInfoTag()
    tag.setDbId(int(episode['episodeid']))
    tag.setMediaType('episode')
    tag.setTitle(episode.get('title') or '')
    tag.setPlot(episode.get('plot') or '')
    tag.setTvShowTitle(episode.get('showtitle') or '')
    tag.setSeason(int(episode.get('season') or 0))
    tag.setEpisode(int(episode.get('episode') or 0))
    tag.setFirstAired(episode.get('firstaired') or '')
    if episode.get('runtime'):
        tag.setDuration(int(episode['runtime']))
    if episode.get('playcount'):
        tag.setPlaycount(int(episode['playcount']))
    resume = episode.get('resume') or {}
    if resume.get('position'):
        tag.setResumePoint(float(resume['position']), float(resume.get('total') or 0))
    item.setProperty('IsPlayable', 'true')
    return item


GAP_TAGS = {'upcoming': 'UPCOMING', 'missing': 'MISSING'}


def gap_card(what, value, season, show, series, request):
    """A missing or upcoming episode's card (a run of missing ones: one card).
    Its second line, as an episode's air date: when it airs or aired. A missing
    one carries its season's request: OK requests it (the skin runs
    silo.gap.action)."""
    from . import episodegaps
    run = value if what == 'stack' else [value]
    first, last = run[0], run[-1]
    kind = 'missing' if what == 'stack' else first['kind']
    item = xbmcgui.ListItem(first.get('title') or '', offscreen=True)
    tag = item.getVideoInfoTag()
    tag.setMediaType('episode')
    tag.setTvShowTitle(show.get('title') or '')
    tag.setSeason(season)
    tag.setEpisode(int(first.get('episode_number') or 0))
    if what == 'stack':
        tag.setTitle('%d missing episodes' % len(run))
        item.setLabel('%d missing episodes' % len(run))
        aired = '%s – %s' % (mapping.aired_label(first.get('air_date')), mapping.short_date(last.get('air_date')))
        item.setProperty('silo.gap.code', 'S%d E%d–E%d' % (season, first['episode_number'], last['episode_number']))
    else:
        tag.setTitle(first.get('title') or '')
        tag.setPlot(first.get('overview') or '')
        aired = episodegaps.air_label(first.get('air_date'))
    # Its own still when Silo has one; else the show's backdrop (16:9, as the card).
    show_art = show.get('art') or {}
    still = first.get('still_url') if first.get('still_is_episode_still') else ''
    item.setArt({'thumb': still or show_art.get('fanart') or show_art.get('landscape') or '', 'siloaired': aired})
    item.setProperty('silo.gap', kind)
    state = (request or {}).get('state') if kind == 'missing' else ''
    item.setProperty('silo.gap.tag', {'requested': 'REQUESTED'}.get(state, GAP_TAGS[kind]))
    if state == 'requestable':
        item.setProperty('silo.gap.focus_tag', 'REQUEST SEASON %d' % season)
    if kind == 'missing' and series:
        item.setProperty('silo.gap.action', 'plugin://plugin.video.kodiconnectforsilo/?%s' % urlencode(
            {'mode': 'gap_request', 'series': series, 'season': season, 'title': show.get('title') or ''}))
    return item


def request_season(series, season, title):
    """OK on a missing episode's card: request its season from Silo, as the
    season's request state offers it; or say why not."""
    state = ask_service('command/season_request', timeout=30, id=series, season=season)
    if state.get('error'):
        return kodi.notify(state['error'])
    if state.get('state') == 'requested':
        return kodi.notify('Season %s is already requested%s' % (
            season, '' if state.get('by_viewer') else ' by someone else'))
    if state.get('state') != 'requestable':
        return kodi.notify('Season %s can\'t be requested' % season)
    if not xbmcgui.Dialog().yesno('Silo', 'Request season %s of %s?' % (season, title) if title
                                  else 'Request season %s?' % season):
        return
    answer = ask_service('command/season_request', timeout=30, id=series, season=season, send='1')
    if answer.get('error'):
        return kodi.notify(answer['error'])
    kodi.notify('Season %s: %s' % (season, answer.get('answer') or 'Requested'))
    # The row again, its cards now Requested.
    kodi.set_property('library_updated', str(int(time.time())))


def play_previous(dbid):
    """Play the episode before this one (an info page's previous button)."""
    if not str(dbid or '').isdigit():
        return
    current = (kodi.jsonrpc('VideoLibrary.GetEpisodeDetails', episodeid=int(dbid),
                            properties=['tvshowid', 'season', 'episode']) or {}).get('episodedetails') or {}
    episodes = (kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=current.get('tvshowid'),
                             properties=['season', 'episode']) or {}).get('episodes') or []
    key = (current.get('season'), current.get('episode'))
    earlier = [e for e in episodes if (e['season'], e['episode']) < key and (e['season'] or not key[0])]
    if not earlier:
        return kodi.notify('This is the first episode')
    previous = max(earlier, key=lambda e: (e['season'], e['episode']))
    xbmc.executebuiltin('Dialog.Close(movieinformation)')
    kodi.jsonrpc('Player.Open', item={'episodeid': previous['episodeid']}, options={'resume': False})


def show_of(episode_id):
    """An episode page's Show pill: its series' page. The skin can't read
    the series' id from the episode, so it's looked up here."""
    if not str(episode_id or '').isdigit():
        return
    details = (kodi.jsonrpc('VideoLibrary.GetEpisodeDetails', episodeid=int(episode_id),
                            properties=['tvshowid']) or {}).get('episodedetails') or {}
    if details.get('tvshowid'):
        info('tvshow', details['tvshowid'])



def mark(kind, dbid, action):
    """A More action on a title: watched, unwatched (a show's every
    episode) or start (play from the beginning). The open info page learns
    the new state (Window(movieinformation).Property(silo.marked))."""
    if kind not in ('movie', 'episode', 'tvshow') or not str(dbid or '').isdigit() or \
            action not in ('watched', 'unwatched', 'start'):
        return
    dbid = int(dbid)
    method, key = {'movie': ('Movie', 'movieid'), 'episode': ('Episode', 'episodeid'),
                   'tvshow': ('TVShow', 'tvshowid')}[kind]
    if action == 'start':
        xbmc.executebuiltin('Dialog.Close(movieinformation)')
        return kodi.jsonrpc('Player.Open', item={key: dbid}, options={'resume': False})
    count = 0 if action == 'unwatched' else 1
    if kind == 'tvshow':
        for episode in (kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=dbid) or {}).get('episodes') or []:
            kodi.jsonrpc('VideoLibrary.SetEpisodeDetails', episodeid=episode['episodeid'], playcount=count)
    else:
        kodi.jsonrpc('VideoLibrary.Set%sDetails' % method, playcount=count,
                     resume={'position': 0, 'total': 0}, **{key: dbid})
    # The page shows the new state; no notice (as the Rate button).
    xbmcgui.Window(12003).setProperty('silo.marked', action)


def focus_param(value):
    """focus=<control>|<item> (item from 1, as Kodi's CurrentItem; blank for a
    button) as infotrail.restore wants it, or None."""
    control, _, item = (value or '').partition('|')
    if not control.isdigit():
        return None
    return {'control': control, 'item': int(item) - 1 if item.isdigit() and int(item) > 0 else None}


def info_back(base):
    """Back on an info page reached from another: the page it came from,
    with the card picked there focused (infotrail.py)."""
    from . import infotrail
    found = infotrail.back()
    if not found:
        return
    page, restore = found
    if page.get('mode') == 'request_info':
        return request_info(base, page.get('type') or 'movie', page.get('tmdb') or '', how='back', restore=restore)
    return info(page.get('type'), page.get('dbid'), how='back', restore=restore)


def info(kind, dbid, how='fresh', restore=None):
    """Open a library title's info page, with the details a Silo-style skin
    shows. A skin's info page can't open another one itself (its More Like
    This rail closes the page and asks for the next one here). how and
    restore: the trail Back follows (infotrail.shown)."""
    if kind not in ('movie', 'tvshow', 'episode', 'set') or not str(dbid or '').isdigit():
        return
    if kind == 'set':
        return box_set_info(int(dbid), how, restore)
    details, show = details_of(kind, int(dbid))
    if not details:
        return
    item = library_item(kind, int(dbid), cached={'details': details, 'show': show})
    if item:
        url, listitem, _ = item
        listitem.setPath(url)
        videos, also = [], None
        content_id = mapping.content_id_from_path(url)
        if not content_id and kind == 'tvshow':
            # A show opens from its library path (videodb://), which has no
            # Silo id; its folder in Kodi (KodiConnectForSilo's) has.
            show = (kodi.jsonrpc('VideoLibrary.GetTVShowDetails', tvshowid=int(dbid), properties=['file'])
                    or {}).get('tvshowdetails') or {}
            content_id = mapping.content_id_from_path(show.get('file') or '')
        if content_id:
            extra = ask_service('command/tint', timeout=5, id=content_id, videos=1, also_in=1, tracks=1)
            videos = extra.get('videos') or []
            also = extra.get('also_in')
            listitem.setProperty('silo.tint', extra.get('tint') or '')
            # Its colours as Silo's apps lay them on the page (pagefacts.page_colours).
            listitem.setProperties(extra.get('page_colours') or pagefacts.page_colours({}))
            # A Silo-style skin's Trailer button plays this through the YouTube
            # add-on (or offers to install it); its Watchlist button toggles.
            listitem.setProperty('silo.trailer', extra.get('trailer') or '')
            listitem.setProperty('silo.content_id', content_id)
            # Its Audio and Subtitles choices kept on Silo, for the info line ('' Auto).
            for track_kind, text in (extra.get('tracks') or {}).items():
                listitem.setProperty('silo.%s.choice' % track_kind, text or '')
            listitem.setProperty('silo.watchlist', extra.get('watchlist') or '')
            # Its Rate button: the profile's rating (1 to 10), '0' not rated ('' no button).
            listitem.setProperty('silo.myrating', extra.get('rating') or '')
            # A toggle on an earlier page doesn't carry over to this one.
            xbmcgui.Window(12003).clearProperty('silo.watchlist.for')
            xbmcgui.Window(12003).clearProperty('silo.myrating.for')
            xbmcgui.Window(12003).clearProperty('silo.audio.for')
            xbmcgui.Window(12003).clearProperty('silo.subtitles.for')
        if kind == 'movie' and details.get('setid'):
            # Its box set (Silo's, as Kodi's movie set), for the page's row of the set's films.
            listitem.setProperty('silo.set_id', str(details['setid']))
            listitem.setProperty('silo.set_title', details.get('set') or '')
        # Its Details section: what Kodi knows of it, with the writers and countries
        # the page's lookup leaves out (one more call, for this page only).
        listitem.setProperties(pagefacts.properties(kind, dict(details, **more_details(kind, int(dbid)))))
        info_lists(listitem, home_cards.cast_entries(details.get('cast')), home_cards.video_entries(videos),
                   None if also is None else home_cards.also_in_entries(also))
        xbmcgui.Window(12003).clearProperty('silo.marked')
        from . import infotrail
        infotrail.shown(listitem, {'mode': 'info', 'type': kind, 'dbid': str(dbid)}, how, restore)
        xbmcgui.Dialog().info(listitem)


MORE_DETAILS = {'movie': ('VideoLibrary.GetMovieDetails', 'movieid', 'moviedetails', ['writer', 'country']),
                'episode': ('VideoLibrary.GetEpisodeDetails', 'episodeid', 'episodedetails', ['writer'])}


def more_details(kind, dbid):
    """A film's writers and countries, an episode's writers ({} if Kodi has none;
    Kodi keeps no country for a show)."""
    if kind not in MORE_DETAILS:
        return {}
    method, key, answer, fields = MORE_DETAILS[kind]
    try:
        return (kodi.jsonrpc(method, properties=fields, **{key: dbid}) or {}).get(answer) or {}
    except Exception as error:  # a page without them is still a page
        kodi.log_warning('Details for %s %s: %s' % (kind, dbid, error))
        return {}


def info_lists(listitem, cast, videos, also=None):
    """The info page's Cast & Crew, Trailers & More and Also In rows as
    files (a Silo-style skin lists silo.cast_file, silo.videos_file and
    silo.also_file), so they show with the page: listed by the plugin, each
    waited for its own Python. also None: not known, the skin asks the plugin."""
    folder = os.path.join(kodi.profile_dir(), 'info')
    try:
        os.makedirs(os.path.join(folder, home_cards.EMPTY), exist_ok=True)
        listitem.setProperty('silo.cast_file', home_cards.info_list_path(folder, 'cast', cast))
        listitem.setProperty('silo.videos_file', home_cards.info_list_path(folder, 'videos', videos))
        if also is not None:
            listitem.setProperty('silo.also_file', home_cards.info_list_path(folder, 'also', also))
        home_cards.prune_info_files(folder)
    except OSError as error:  # the skin lists them through the plugin instead
        kodi.log_error('Info page rows not written: %s' % error)


def box_set_info(set_id, how='fresh', restore=None):
    """A box set's page (Kodi's movie set, from Silo's box set): its name,
    overview and art, '8 films' and '2001 – 2011', and Silo's Play: the first
    film, in release order, that's part-watched (Resume) or unwatched, else
    the first."""
    details = (kodi.jsonrpc('VideoLibrary.GetMovieSetDetails', setid=set_id, properties=['title', 'plot', 'art'],
                            movies={'properties': ['title', 'year', 'playcount', 'resume', 'file'],
                                    'sort': {'method': 'year'}}) or {}).get('setdetails')
    if not details:
        return
    art = details.get('art') or {}
    listitem = xbmcgui.ListItem(details.get('title') or '', offscreen=True)
    listitem.setArt({kind: url for kind, url in art.items() if not kind.startswith('silo')})
    tag = listitem.getVideoInfoTag()
    tag.setDbId(set_id)
    tag.setMediaType('set')
    tag.setTitle(details.get('title') or '')
    tag.setPlot(details.get('plot') or '')
    movies = details.get('movies') or []
    started = [m for m in movies if (m.get('resume') or {}).get('position')]
    target = (started or [m for m in movies if not m.get('playcount')] or movies or [None])[0]
    listitem.setProperty('silo.set_id', str(set_id))  # the page's row of its films
    # From its films: Kodi gives text kept as art back as image://... addresses.
    years = [m['year'] for m in movies if m.get('year')]
    count, span = mapping.box_set_facts({'movie_count': len(movies), 'first_year': min(years) if years else None,
                                         'last_year': max(years) if years else None})
    listitem.setProperty('silo.boxset.count', count)
    listitem.setProperty('silo.boxset.years', span)
    if target:
        resume = target in started
        listitem.setProperty('silo.boxset.play', target.get('file') or '')
        listitem.setProperty('silo.boxset.resume', 'true' if resume else '')
        listitem.setProperty('silo.boxset.play_label', '%s %s' % (kodi.string(30195 if resume else 30194),
                                                                  target.get('title') or ''))
    info_lists(listitem, [], [])  # no cast or videos: no plugin runs for them
    for name in ('silo.marked', 'silo.watchlist.for', 'silo.myrating.for'):
        xbmcgui.Window(12003).clearProperty(name)
    from . import infotrail
    infotrail.shown(listitem, {'mode': 'info', 'type': 'set', 'dbid': str(set_id)}, how, restore)
    xbmcgui.Dialog().info(listitem)


def play_item(kind, dbid):
    """A skin's Play for a library title (Home's hero): a film or episode
    from where it was left, a show at its next episode (its first when all
    are watched)."""
    from . import shuffle
    if not dbid.isdigit():
        return
    if kind == 'tvshow':
        episodes = (kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=int(dbid),
                                 properties=['playcount', 'season', 'episode']) or {}).get('episodes') or []
        episode = shuffle.next_episode(episodes) or shuffle.next_episode(
            [dict(e, playcount=0) for e in episodes])
        if not episode:
            return kodi.notify(kodi.string(30211))
        chosen = {'episodeid': episode['episodeid']}
    elif kind in ('movie', 'episode'):
        chosen = {'%sid' % kind: int(dbid)}
    else:
        return
    xbmc.executebuiltin('Dialog.Close(all,true)')
    kodi.jsonrpc('Player.Open', item=chosen, options={'resume': True})


def shuffle_play(scope, item_id):
    """Shuffle (shuffle.py): play a random title from the scope a skin names."""
    from . import shuffle
    if scope == 'collection':
        # A Silo collection's titles come from the service. id: library:collection,
        # else the collection Skyline has open (the folder in silo.browse.list.collection).
        library, _, collection = (item_id or '').partition(':')
        if not item_id:
            opened = xbmc.getInfoLabel('Window(Home).Property(silo.browse.list.collection)')
            folder = dict(parse_qsl(opened.split('?', 1)[1])) if '?' in opened else {}
            library, collection = folder.get('library') or '', folder.get('collection') or ''
        answer = ask_service('command/widget', timeout=20, section='collection', library=library,
                             collection=collection)
        chosen = shuffle.from_titles(answer.get('items') or [])
    else:
        chosen = shuffle.choose(scope, item_id)
    if not chosen:
        return kodi.notify(kodi.string(30211))
    xbmc.executebuiltin('Dialog.Close(all,true)')
    kodi.jsonrpc('Player.Open', item=chosen, options={'resume': False})


def subtitles():
    """Search online, from a Silo-style skin's player: Silo's subtitle
    providers for the playing file; the chosen one is stored with it on Silo
    and playback goes on from the same moment with it showing."""
    dialog = xbmcgui.Dialog()
    busy = xbmcgui.DialogProgress()
    busy.create(kodi.string(30197), kodi.string(30198))
    answer = ask_service('command/subtitle_search', timeout=60)
    busy.close()
    if answer.get('error'):
        return dialog.notification(kodi.string(30197), answer['error'], xbmcgui.NOTIFICATION_WARNING)
    results = answer.get('results') or []
    if not results:
        return dialog.notification(kodi.string(30197), kodi.string(30199))
    items = []
    for result in results:
        item = xbmcgui.ListItem('%s  ·  %s' % (tracks.language(result.get('language')), result.get('release_name') or ''))
        details = [result.get('provider') or '', '%s downloads' % '{:,}'.format(result.get('downloads') or 0)]
        if result.get('hearing_impaired'):
            details.append(kodi.string(30200))
        item.setLabel2('  ·  '.join(d for d in details if d))
        items.append(item)
    chosen = dialog.select(kodi.string(30197), items, useDetails=True)
    if chosen < 0:
        return
    answer = ask_service('command/subtitle_get', timeout=60, result=json.dumps(results[chosen]))
    if answer.get('error'):
        dialog.notification(kodi.string(30197), answer['error'], xbmcgui.NOTIFICATION_WARNING)


# The Rate button's choices, as Silo's five stars with halves (Silo's 1 to
# 10): whole stars with Netflix's words, the halves between them.
RATINGS = ((10, 30185), (9, '★★★★½'), (8, 30186), (7, '★★★½'), (6, 30187), (5, '★★½'),
           (4, 30188), (3, '★½'), (2, 30189), (1, '½'))


def rate(content_id, current):
    """Rate a film or series, half a star to five (Silo's 1 to 10; its
    recommendations learn from it) or take the rating away, and tell the open
    info page (Window(movieinformation) silo.myrating.for/.now, as the
    Watchlist button's)."""
    choices = [(rating, kodi.string(label) if isinstance(label, int) else label) for rating, label in RATINGS]
    if current and current != '0':
        choices.append((0, kodi.string(30190)))
    labels = [('%s  ✓' % label) if str(rating) == current else label for rating, label in choices]
    picked = xbmcgui.Dialog().contextmenu(labels)
    if picked < 0:
        return
    rating = choices[picked][0]
    answer = ask_service('command/rate', timeout=10, id=content_id, rating=str(rating))
    if answer.get('error'):
        kodi.notify(answer['error'])
        return
    page = xbmcgui.Window(12003)
    page.setProperty('silo.myrating.now', answer.get('rating') or '0')
    page.setProperty('silo.myrating.for', content_id)


TRACK_HEADINGS = {'audio': 'Audio', 'subtitles': 'Subtitles'}


def next_episode_file(tvshowid):
    """The file of the episode a show's Play would start: the one part
    watched, else the first unwatched (specials last), else the first."""
    episodes = (kodi.jsonrpc('VideoLibrary.GetEpisodes', tvshowid=int(tvshowid),
                             properties=['file', 'playcount', 'resume', 'season'],
                             sort={'method': 'episode', 'order': 'ascending'}) or {}).get('episodes') or []
    episodes.sort(key=lambda e: (e.get('season') == 0, e.get('season') or 0))
    for wanted in (lambda e: (e.get('resume') or {}).get('position'),
                   lambda e: not e.get('playcount') and e.get('season'), lambda e: True):
        found = next((e for e in episodes if wanted(e)), None)
        if found:
            return found.get('file') or ''
    return ''


def choose_track(kind, content_id, kind_of_page, dbid):
    """An info page's Audio or Subtitles button: Silo's tracks of the file
    Play would start (a show's: its next episode's), the choice kept on Silo
    for the title or the whole series (trackchoice.py), and the open page's
    line told (Window(movieinformation) silo.<kind>.now for silo.<kind>.for)."""
    kind = kind if kind in TRACK_HEADINGS else 'audio'
    page_id = content_id
    if kind_of_page == 'tvshow' and str(dbid).isdigit():
        content_id = mapping.content_id_from_path(next_episode_file(dbid)) or ''
    if not content_id:
        kodi.notify('Silo has no file to play for this title.')
        return
    answer = ask_service('command/tracks', timeout=10, kind=kind, id=content_id)
    if answer.get('error'):
        kodi.notify(answer['error'])
        return
    options = answer.get('options') or []
    if len(options) <= 2:  # Auto and one track, or Auto and Off: as Silo's apps, nothing to choose
        kodi.notify('This title has no %s tracks to choose from.' % ('audio' if kind == 'audio' else 'subtitle'))
        return
    rows = []
    for option in options:
        row = xbmcgui.ListItem(option['label'] + ('  ✓' if option['id'] == answer.get('current') else ''),
                               option.get('detail') or '', offscreen=True)
        rows.append(row)
    heading = TRACK_HEADINGS[kind] + (' for every episode' if answer.get('series') else '')
    current = next((n for n, option in enumerate(options) if option['id'] == answer.get('current')), 0)
    picked = xbmcgui.Dialog().select(heading, rows, preselect=current, useDetails=True)
    if picked < 0 or options[picked]['id'] == answer.get('current'):
        return
    answer = ask_service('command/track_set', timeout=10, kind=kind, id=content_id, choice=options[picked]['id'])
    if answer.get('error'):
        kodi.notify(answer['error'])
        return
    page = xbmcgui.Window(12003)
    page.setProperty('silo.%s.now' % kind, answer.get('line') or '')
    page.setProperty('silo.%s.for' % kind, page_id)


def toggle_watchlist(content_id, add):
    """Add a film or series to the profile's watchlist, or take it off, and
    tell the open info page (Window(movieinformation) properties)."""
    answer = ask_service('command/watchlist', timeout=10, id=content_id, add='1' if add else '0')
    if answer.get('error'):
        kodi.notify(answer['error'])
        return
    page = xbmcgui.Window(12003)
    page.setProperty('silo.watchlist.now', answer.get('watchlist') or '')
    page.setProperty('silo.watchlist.for', content_id)  # the button shows it; no notice


def library_item(kind, kodi_id, shows=None, cached=None):
    """A Kodi library title as a ListItem for a skin. cached is the service's
    {'details', 'show'} for it, which saves the library lookups (about 60 ms a
    title on a SHIELD); without it they're made here."""
    if cached and cached.get('details'):
        details, show = cached['details'], cached.get('show')
    else:
        details, show = details_of(kind, kodi_id, shows)
    if not details:
        return None
    listitem = xbmcgui.ListItem(details.get('title') or '', offscreen=True)
    # What the Silo Skyline skin's hero shows about the title.
    listitem.setProperties(mapping.skyline_properties(kind, details, show))
    # Not the hero's extras: this item has them as silo.* properties.
    listitem.setArt({kind: url for kind, url in (details.get('art') or {}).items() if kind not in mapping.HERO_EXTRAS})
    tag = listitem.getVideoInfoTag()
    tag.setDbId(kodi_id)
    tag.setMediaType(kind)
    tag.setTitle(details.get('title') or '')
    tag.setPlot(details.get('plot') or '')
    if details.get('rating'):
        tag.setRating(float(details['rating']))
    # A show watched in full counts as played, as Kodi's own lists have it
    # (its details carry no play count), so skins draw its watched mark.
    playcount = home_cards.watched_mark(kind, details)
    if playcount:
        tag.setPlaycount(int(playcount))
    # Skins' info lines use these for shows too.
    if details.get('year'):
        tag.setYear(int(details['year']))
    if details.get('mpaa'):
        tag.setMpaa(details['mpaa'])
    if details.get('genre'):
        tag.setGenres(details['genre'])
    # The info page's cast list and credit line.
    if details.get('cast'):
        tag.setCast([xbmc.Actor(person.get('name') or '', person.get('role') or '', person.get('order') or 0,
                                person.get('thumbnail') or '') for person in details['cast'][:CAST_LIMIT]])
    if details.get('director'):
        tag.setDirectors(details['director'])
    if details.get('studio'):
        tag.setStudios(details['studio'])
    if kind == 'tvshow':
        listitem.setProperty('TotalEpisodes', str(details.get('episode') or 0))
        listitem.setProperty('WatchedEpisodes', str(details.get('watchedepisodes') or 0))
        # A skin's watched mark for a show: every episode watched.
        listitem.setProperty('UnWatchedEpisodes', str(max(0, (details.get('episode') or 0)
                                                          - (details.get('watchedepisodes') or 0))))
        return 'videodb://tvshows/titles/%d/' % kodi_id, listitem, True
    if details.get('runtime'):
        tag.setDuration(int(details['runtime']))
    resume = details.get('resume') or {}
    if resume.get('position'):
        tag.setResumePoint(float(resume['position']), float(resume.get('total') or 0))
    if kind == 'episode':
        tag.setTvShowTitle(details.get('showtitle') or '')
        tag.setSeason(int(details.get('season') or 0))
        tag.setEpisode(int(details.get('episode') or 0))
        tag.setFirstAired(details.get('firstaired') or '')
    listitem.setProperty('IsPlayable', 'true')
    return details['file'], listitem, False


def menu(base, handle):
    store = Store(kodi.profile_dir())
    entries = []
    # (label, mode, description, icon): a Silo-style skin draws the icon
    # (silo.menu.icon names one of its own) and the description under the label.
    if store.signed_in:
        who = store.get('profile_name') or store.get('username') or ''
        entries.append((kodi.string(30130) % (who, store.get('server_url')), 'profile', kodi.string(30158), 'profile'))
        entries.append((kodi.string(30137), 'widget', kodi.string(30150), 'play'))
        entries.append((kodi.string(30138), 'sections', kodi.string(30151), 'rows'))
        entries.append((kodi.string(30014), 'sync', kodi.string(30152), 'sync'))
        entries.append((kodi.string(30013), 'libraries', kodi.string(30153), 'libraries'))
        entries.append((kodi.string(30015), 'fullsync', kodi.string(30154), 'rewrite'))
        entries.append((kodi.string(30002), 'signout', kodi.string(30155), 'signout'))
        entries.append((kodi.string(30016), 'reset', kodi.string(30156), 'remove'))
    else:
        entries.append((kodi.string(30001), 'signin', kodi.string(30157), 'profile'))
    for label, mode, description, icon in entries:
        item = xbmcgui.ListItem(label, offscreen=True)
        item.setProperty('silo.menu.icon', icon)
        item.setProperty('silo.menu.description', description)
        item.getVideoInfoTag().setPlot(description)
        url = '%s?mode=%s' % (base, mode) if mode else ''
        xbmcplugin.addDirectoryItem(handle, url, item, isFolder=mode in ('widget', 'sections'))
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
