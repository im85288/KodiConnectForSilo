# -*- coding: utf-8 -*-
"""Context menu items, and Skyline's keys on Home and its list pages (Back,
Play, Menu, Info: zz_skyline_home.xml), which default.py runs before it
loads the plugin (run_key)."""
import xbmc
import xbmcgui

from . import kodi


def ask_service(path, timeout=75, **query):
    """serviceclient's, loaded when first asked: most keys never ask the
    service, and it brings urllib.request."""
    from .serviceclient import ask_service as ask
    return ask(path, timeout=timeout, **query)


def dismiss(listitem):
    """The context menu's item on a plugin row's card (a library item)."""
    tag = listitem.getVideoInfoTag()
    if _dismiss(tag.getMediaType(), str(tag.getDbId())):
        xbmc.executebuiltin('Container.Refresh')


def home_menu():
    """Home's context menu key. A card of Home's published rows is the
    skin's, not a library item, so Kodi has no menu for it: a library
    title's gets Silo's card menu; anything else Kodi's."""
    recent = xbmc.getInfoLabel('ListItem.Property(home.tv.recent)')
    play = xbmc.getInfoLabel('ListItem.Property(home.tv.play)')
    if play:  # only the TV page's cards have one: the rest don't load tvrows
        from .tvrows import card_channel
        channel_id = card_channel(play)
        if channel_id is not None and tv_card_menu(channel_id, recent):
            return
    if recent.isdigit():  # the TV page's Recent channels: leave one out, as the OK screen's row can
        if xbmcgui.Dialog().contextmenu([kodi.string(30168)]) == 0:
            from .channels import forget as forget_channel
            forget_channel(recent)
            kodi.set_property('tv.refresh', '1')  # the service rebuilds the TV page's rows
        return
    if play.startswith('plugin://plugin.video.kodiconnectforsilo/?mode=iplayer&'):
        # A TV page iPlayer card: the options panel (options.py), as Live TV's.
        from . import options
        options.open_iplayer_card({field: xbmc.getInfoLabel('ListItem.Property(home.%s)' % field) for field in (
            'card.title', 'card.sub', 'plot', 'art.landscape', 'tv.play', 'tv.iplayer', 'left', 'playcount')})
        return
    if request_menu():
        return
    remove = xbmc.getInfoLabel('ListItem.Property(home.recents.remove)')
    if remove and xbmc.getInfoLabel('ListItem.Property(home.type)') == 'tv':
        # Recents' catch-up, kept highlights and places (its Silo titles get their card menu).
        if xbmcgui.Dialog().contextmenu([kodi.string(30318)]) == 0:
            xbmc.executebuiltin('RunPlugin(%s)' % remove)
        return
    kind = xbmc.getInfoLabel('ListItem.Property(home.type)')
    dbid = xbmc.getInfoLabel('ListItem.Property(home.dbid)')
    playcount = xbmc.getInfoLabel('ListItem.Property(home.playcount)')
    if not kind:
        # A card of a row the add-on lists (Trending This Week, Popular on
        # Netflix...) is a library item: its own type and id.
        kind, dbid = xbmc.getInfoLabel('ListItem.DBType'), xbmc.getInfoLabel('ListItem.DBID')
        playcount = xbmc.getInfoLabel('ListItem.PlayCount')
    if kind not in ('movie', 'tvshow', 'episode') or not dbid.isdigit() or int(dbid) <= 0:
        xbmc.executebuiltin('Action(ContextMenu)')
        return
    card_menu(kind, dbid, playcount not in ('', '0'),
              bool(xbmc.getInfoLabel('ListItem.Property(home.dismiss)') or
                   xbmc.getInfoLabel('ListItem.Property(silo.dismiss)')))


def request_menu(item='ListItem.%s'):
    """A card of a title not in the library (Home's Requests rows, the
    Requests browse page, a request's info page): Request and Details in the
    side panel. Whether it was one."""
    def prop(name):
        return (xbmc.getInfoLabel(item % ('Property(home.request.%s)' % name)) or
                xbmc.getInfoLabel(item % ('Property(silo.request.%s)' % name)))
    tmdb = prop('tmdb')
    if not tmdb.isdigit() or xbmc.getInfoLabel(item % 'DBID') not in ('', '0', '-1'):
        return False
    from . import options

    def label(name):
        return xbmc.getInfoLabel(item % name)
    return options.open_request({
        'type': prop('type'), 'tmdb': tmdb, 'library': prop('library'),
        # A title Silo can still request shows no state; a queued, pending
        # or declined one does (rows.py's request.state).
        'requestable': prop('requestable') != 'false' and not xbmc.getInfoLabel(item % 'Property(home.request.state)'),
        'title': label('Property(home.card.title)') or label('Label'),
        'sub': label('Property(home.card.sub)') or label('Property(silo.request.caption)'),
        'plot': label('Property(home.plot)') or label('Plot'),
        'picture': (label('Property(home.art.landscape)') or label('Property(home.art.fanart)') or
                    label('Art(fanart)') or label('Art(landscape)'))})


def info_menu():
    """Menu or long OK on Skyline's info page (Kodi's video information window):
    on a film, episode or series card, the side panel (play, Silo's lists, More
    options: Kodi's own menu); anywhere else, Kodi's own menu. The focused
    card of a row (the season's episodes) comes first: ListItem is the item
    the page was opened for, not the card in focus."""
    item = 'ListItem.%s'
    focused = xbmc.getInfoLabel('System.CurrentControlId')
    if focused.isdigit() and xbmc.getInfoLabel('Container(%s).ListItem.DBID' % focused):
        item = 'Container(%s).ListItem.%%s' % focused
    kind = xbmc.getInfoLabel(item % 'DBType')
    dbid = xbmc.getInfoLabel(item % 'DBID')
    # A series too (More Like This, the person's titles): Silo's lists, no Play.
    if kind not in LIBRARY_TYPES or not dbid.isdigit() or int(dbid) <= 0:
        if not request_menu(item):
            xbmc.executebuiltin('Action(ContextMenu)')
        return
    from . import options
    if not options.open_silo(kind, dbid, xbmc.getCondVisibility('Integer.IsGreater(%s,0)' % (item % 'PlayCount')),
                             False, playable=True):
        xbmc.executebuiltin('Action(ContextMenu)')


def tv_card_menu(channel_id, recent=''):
    """Menu (or long OK) on a TV page card of a channel or a live match: the
    options panel (options.py), as Menu in Live TV: Start over,
    Watch live and, on a Recent channels card, Remove. False when the
    channel isn't known (the card's other menu, if any, instead)."""
    details = (kodi.jsonrpc('PVR.GetChannelDetails', channelid=int(channel_id)) or {}).get('channeldetails') or {}
    if not details.get('label'):
        return False
    from . import options
    options.open_for(details['label'], recent=recent)
    return True


HERO_BUTTONS = (4801, 4802)  # Skyline's hero Play and More info (Home, Movies, Series)
LIBRARY_TYPES = ('movie', 'tvshow', 'episode')


def home_title():
    """The library title Skyline's Home, Movies or Series has focused, as
    (type, dbid): the focused card of a row, or the hero's (whose buttons act
    on the card of the row last focused); else (None, None). A card Skyline
    publishes carries home.type and home.dbid; one of Kodi's own lists, its
    DBType and DBID. A title Silo can request has neither."""
    row = xbmc.getInfoLabel('Window(Home).Property(silo.row)')
    if not row.isdigit():
        return None, None
    on_row = xbmc.getCondVisibility('Control.HasFocus(%s)' % row)
    if not on_row and not any(xbmc.getCondVisibility('Control.HasFocus(%d)' % b) for b in HERO_BUTTONS):
        return None, None
    item = 'Container(%s).ListItem.%%s' % row
    if xbmc.getInfoLabel(item % 'Property(home.request.tmdb)'):
        return None, None
    kind, dbid = xbmc.getInfoLabel(item % 'Property(home.type)'), xbmc.getInfoLabel(item % 'Property(home.dbid)')
    if not kind:
        kind, dbid = xbmc.getInfoLabel(item % 'DBType'), xbmc.getInfoLabel(item % 'DBID')
    if kind in LIBRARY_TYPES and dbid.isdigit() and int(dbid) > 0:
        return kind, dbid
    return None, None


def focused_title():
    """The title under the focus for Info (listinfo) on Skyline's Home, Movies,
    Series and list pages: ('request', type, tmdb) for a title Silo hasn't got,
    ('info', type, dbid) for a library title or box set, else None (a button,
    a channel, a match...). A card Skyline publishes carries home.type and
    home.dbid; one of Kodi's own lists, its DBType and DBID."""
    focused = xbmc.getInfoLabel('System.CurrentControlId')
    if not focused.isdigit() or not xbmc.getCondVisibility('Integer.IsGreater(Container(%s).NumItems,0)' % focused):
        return None
    item = 'Container(%s).ListItem.%%s' % focused

    def label(name):
        return xbmc.getInfoLabel(item % name)
    if label('Property(home.tv.play)') or label('Property(home.request.more)'):
        return None  # the TV page's cards and Requests' "more" card: OK doesn't open a page either
    tmdb = label('Property(home.request.tmdb)') or label('Property(silo.request.tmdb)')
    if tmdb.isdigit() and label('DBID') in ('', '0', '-1'):
        return 'request', label('Property(home.request.type)') or label('Property(silo.request.type)') or 'movie', tmdb
    kind, dbid = label('Property(home.type)'), label('Property(home.dbid)')
    if not kind:
        kind, dbid = label('DBType'), label('DBID')
    if kind in LIBRARY_TYPES + ('set',) and dbid.isdigit() and int(dbid) > 0:
        return 'info', kind, dbid
    return None


def list_info(base):
    """Info on Skyline's Home, Movies, Series and list pages (zz_skyline_home.xml):
    Silo's info page, as OK opens it; Kodi's own Info opens its bare dialog
    for the lists filled from a path. Anything but a title: Kodi's Info."""
    found = focused_title()
    if not found:
        xbmc.executebuiltin('Action(Info)')
        return
    if xbmc.getCondVisibility('Window.IsVisible(movieinformation)'):
        # Over an info page (a person's titles): Kodi can't open a second one, so
        # OK's own way, which closes both pages and notes the trail for Back.
        xbmc.executebuiltin('Action(Select)')
        return
    from . import plugin
    what, kind, ident = found
    if what == 'request':
        plugin.request_info(base, kind, ident)
    else:
        plugin.info(kind, ident)


def home_play():
    """Skyline's Play/Pause key on Home, Movies and Series (zz_skyline_home.xml):
    a library title's card plays as the hero's Play plays it (a film from where
    it was left, a show at its next episode), so any row can play without the
    hero; anywhere else the key does what it always does."""
    kind, dbid = home_title()
    if not kind:
        xbmc.executebuiltin('Action(PlayPause)')
        return
    from .plugin import play_item
    play_item(kind, dbid)


# Skyline's TV page: its tab, and the condition it's showing with its preview
# playing (build_home.py's TV_TAB and TV_PREVIEWING).
TV_TAB = 9006
TV_PREVIEWING = ('VideoPlayer.Content(LiveTV) + Window.IsActive(home) + '
                 'String.IsEqual(Window(Home).Property(silo.page),tv)')
BAR = 9000  # Skyline's menu bar


def home_back():
    """Back on Home (zz_skyline_home.xml). Kodi's Home goes full screen on Back
    whenever something plays, before the focused control's own Back: on
    Skyline's TV page, whose preview always plays, Back from its rows and
    buttons goes to the TV tab, as on the other pages; from the bar, full
    screen as before. Anywhere else, Back as usual."""
    if xbmc.getCondVisibility(TV_PREVIEWING) and not xbmc.getCondVisibility('ControlGroup(%d).HasFocus()' % BAR):
        xbmc.executebuiltin('SetFocus(%d)' % TV_TAB)
        return
    xbmc.executebuiltin('Action(Back)')


def list_menu():
    """Menu or long OK on Skyline's own list pages (zz_skyline_home.xml):
    Browse, Search, Collection and a person's titles. A library title gets
    Silo's side panel, as on Home, with Kodi's own menu under More options
    (they are Kodi's list items, so they have one); a title Silo hasn't got,
    Request and Details in the panel (request_menu); anything else (a box
    set, a button, a letter), Kodi's own menu."""
    focused = xbmc.getInfoLabel('System.CurrentControlId')
    if not focused.isdigit() or not xbmc.getCondVisibility('Integer.IsGreater(Container(%s).NumItems,0)' % focused):
        xbmc.executebuiltin('Action(ContextMenu)')
        return
    item = 'Container(%s).ListItem.%%s' % focused
    if request_menu(item):
        return
    kind, dbid = xbmc.getInfoLabel(item % 'DBType'), xbmc.getInfoLabel(item % 'DBID')
    if kind not in LIBRARY_TYPES or not dbid.isdigit() or int(dbid) <= 0:
        xbmc.executebuiltin('Action(ContextMenu)')
        return
    from . import options
    watched = xbmc.getCondVisibility('Integer.IsGreater(%s,0)' % (item % 'PlayCount'))
    if not options.open_silo(kind, dbid, watched, bool(xbmc.getInfoLabel(item % 'Property(silo.dismiss)')), more=True):
        xbmc.executebuiltin('Action(ContextMenu)')


def library_menu(listitem):
    """Kodi's context menu's "Silo" on a library title (Browse, a page's rails)."""
    tag = listitem.getVideoInfoTag()
    card_menu(tag.getMediaType(), str(tag.getDbId()), tag.getPlayCount() > 0,
              bool(listitem.getProperty('silo.dismiss')))


def card_menu(kind, dbid, watched, dismissable):
    """Netflix's card menu, with Silo's lists, as Live TV's side panel
    (options.open_silo): Remove from Continue Watching (a card there), the
    watchlist, a rating, watched or not, and Not interested (Silo's
    recommendations then leave the title out). An episode's card acts on its
    show, but for Mark watched."""
    from . import options
    options.open_silo(kind, dbid, watched, dismissable)


def _not_interested(content_id, marked):
    answer = ask_service('command/not_interested', timeout=20, id=content_id, on='1' if marked else '0')
    if answer.get('error'):
        kodi.notify(answer['error'])
    else:
        kodi.notify(kodi.string(30209 if marked else 30294))


def _dismiss(kind, dbid):
    answer = ask_service('command/dismiss', timeout=20, type=kind, dbid=dbid)
    if answer.get('error'):
        kodi.notify(kodi.string(30181) % answer['error'])
        return False
    return True


# Skyline's keys by their plugin mode (zz_skyline_home.xml), but Info
# (listinfo, which needs the plugin's address). They come with every press
# of Back, Play, Menu and Info on Home and the list pages, mostly to do what
# the key does anyway, so default.py runs them before loading the plugin: in
# a fresh Python its imports took 20 of a key's 28 ms on a Mac, more on a TV box.
KEYS = {'homeback': home_back, 'homeplay': home_play, 'homemenu': home_menu, 'infomenu': info_menu,
        'listmenu': list_menu}


def key_mode(argv):
    """The mode a plugin call names first (?mode=...), as Skyline's keys call,
    read without parsing the rest."""
    query = argv[2] if len(argv) > 2 else ''
    return query[len('?mode='):].split('&', 1)[0] if query.startswith('?mode=') else ''


def run_key(mode, base):
    """Run Skyline's key for this plugin mode; whether mode was one."""
    if mode == 'listinfo':
        list_info(base)
    elif mode in KEYS:
        KEYS[mode]()
    else:
        return False
    return True
