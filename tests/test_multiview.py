# -*- coding: utf-8 -*-
"""Skyline's Multiview page: the server's choice for the skin, the picture,
the sound following the focus, and a channel full screen (multiview.py)."""
import pytest

from resources.lib.silokodi import kodi, multiview

SERVER = 'http://iptv:8097'
PICTURE = SERVER + '/play/multiview.ts'
KODI = [{'channelid': 11, 'label': 'Sky Sports Main Event', 'icon': 'main.png'},
        {'channelid': 12, 'label': 'Sky Sports Premier League', 'icon': 'pl.png'},
        {'channelid': 41, 'label': 'Sky News', 'icon': 'news.png'}]
CHANNELS = [{'key': 'sky-sports-main-event', 'name': 'Sky Sports Main Event', 'number': 1, 'now': 'Brentford v Newcastle'},
            {'key': 'sky-sports-premier-league', 'name': 'Sky Sports Premier League', 'number': 2, 'now': 'Spurs v Leeds'},
            {'key': 'sky-news', 'name': 'Sky News', 'number': 41, 'now': 'Sky News Today'},
            {'key': 'team', 'name': 'Newcastle United', 'number': 50, 'now': ''}]


def status(chosen=('sky-sports-main-event', 'sky-sports-premier-league'), layout='side', audio=0):
    return {'tiles': 4, 'layout': layout, 'audio': audio, 'chosen': list(chosen), 'running': False,
            'viewers': 0, 'channels': CHANNELS}


@pytest.fixture
def mv(monkeypatch):
    props, played, opened, conditions, labels, calls = {}, [], [], {}, {}, []
    state = {'status': status()}
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: props.__setitem__(key, value))
    monkeypatch.setattr(kodi, 'clear_property', lambda key: props.pop(key, None))
    monkeypatch.setattr(kodi, 'log', lambda *a, **k: None)
    monkeypatch.setattr(kodi, 'log_warning', lambda *a, **k: None)
    monkeypatch.setattr(kodi, 'notify', lambda message, **k: calls.append(('notify', message)))
    monkeypatch.setattr(kodi, 'background', lambda name, target, *args: target(*args))
    monkeypatch.setattr(multiview, 'server_address', lambda: SERVER)

    class Item(object):
        def __init__(self, label='', label2='', offscreen=False):
            self.label, self.props, self.path = label, {}, None

        def setPath(self, path):
            self.path = path

        def setProperty(self, key, value):
            self.props[key] = value

        def setMimeType(self, kind):
            self.mime = kind

        def setContentLookup(self, look):
            self.lookup = look

        def setArt(self, art):
            self.art = art

        def getVideoInfoTag(self):
            return self

        def setTitle(self, title):
            self.title = title

    class Player(object):
        def play(self, address, item=None, windowed=False):
            played.append((address, windowed, item))

        def stop(self):
            played.append(('stop', False, None))
            labels.pop('Player.Filenameandpath', None)
            if 'stops_after' in labels:  # the player takes a few looks to let go
                conditions['Player.HasMedia'] = True

    def jsonrpc(method, **params):
        if method == 'PVR.GetChannels':
            return {'channels': KODI}
        if method == 'Player.Open':
            opened.append(params)
        return None

    class Reply(object):
        def __init__(self, body, code=200):
            self.body, self.status_code = body, code

        def json(self):
            return self.body

        def raise_for_status(self):
            pass

    def get(url, timeout=None):
        calls.append(('get', url[len(SERVER):]))
        return Reply(state['status'])

    def post(url, data=None, timeout=None):
        path = url[len(SERVER):]
        calls.append(('post', path, dict(data or {})))
        if path == '/multiview/set':
            if 'keys' in data:
                state['status'] = dict(state['status'], chosen=data['keys'].split(','))
            if 'layout' in data:
                state['status'] = dict(state['status'], layout=data['layout'])
            return Reply(state['status'])
        if path == '/multiview/release':
            return Reply({'in_use': 0, 'allowed': 4})
        return Reply(state['status'])

    monkeypatch.setattr(multiview.xbmcgui, 'ListItem', Item)
    monkeypatch.setattr(multiview.xbmc, 'Player', Player)
    monkeypatch.setattr(multiview.xbmc, 'getCondVisibility', lambda c: conditions.get(c, False))
    monkeypatch.setattr(multiview.xbmc, 'getInfoLabel', lambda label: labels.get(label, ''))
    monkeypatch.setattr(multiview.xbmc, 'executebuiltin', lambda *a: None)
    monkeypatch.setattr(multiview.requests, 'get', get)
    monkeypatch.setattr(multiview.requests, 'post', post)
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    view = multiview.Multiview(monitor=None)
    view.props, view.played, view.channel_opens, view.conditions, view.labels, view.calls, view.state = (
        props, played, opened, conditions, labels, calls, state)
    return view


def test_shapes_and_order():
    assert multiview.shape('side', 2) == 'side2'
    assert multiview.shape('spotlight', 4) == 'spot4'
    assert multiview.shape('side', 1) == ''
    # Channels already chosen keep their tiles; new ones come after.
    assert multiview.ordered(['a', 'b', 'c'], ['d', 'c', 'a']) == ['a', 'c', 'd']
    # Spotlight: the focused tile's channel is the big one.
    assert multiview.spotlit(['a', 'b', 'c'], 3) == ['c', 'a', 'b']
    assert multiview.spotlit(['a', 'b'], 0) == ['a', 'b']


def test_tiles_take_kodi_channels_by_name():
    tiles = multiview.tiles_of(status(('sky-news', 'team')), KODI)
    assert [(t['name'], t['channelid'], t['logo'], t['now']) for t in tiles] == [
        ('Sky News', 41, 'news.png', 'Sky News Today'), ('Newcastle United', None, '', '')]


def test_last_names_for_the_recents_card():
    assert multiview.last_names(status(('sky-news', 'team', 'gone'))) == 'Sky News|Newcastle United'
    assert multiview.last_names({}) == ''


def test_server_is_the_playlists(tmp_path, monkeypatch):
    folder = tmp_path / 'pvr.iptvsimple'
    folder.mkdir()
    (folder / 'instance-settings-31.xml').write_text(
        '<settings><setting id="m3uPathType">1</setting>'
        '<setting id="m3uUrl">http://playlist.example:8097/live.m3u</setting></settings>')
    monkeypatch.setattr(kodi, 'addon_data_dir', lambda: str(tmp_path))
    assert multiview.server_address() == 'http://playlist.example:8097'


def test_page_publishes_and_plays_the_picture_windowed(mv):
    mv.opened()
    assert mv.props['mv.count'] == '2' and mv.props['mv.shape'] == 'side2'
    assert mv.props['mv.1.name'] == 'Sky Sports Main Event' and mv.props['mv.2.name'] == 'Sky Sports Premier League'
    assert mv.props['mv.sound'] == '1'
    address, windowed, item = mv.played[-1]
    assert (address, windowed) == (PICTURE, True)
    # As the playlist's channels: timeshift through ffmpegdirect (Kodi's own player stalled on a change).
    assert item.props == {'inputstream': 'inputstream.ffmpegdirect',
                          'inputstream.ffmpegdirect.is_realtime_stream': 'false',
                          'inputstream.ffmpegdirect.stream_mode': 'timeshift'}
    mv.av_started(PICTURE)
    assert mv.props['mv.live'] == '1' and 'mv.note' not in mv.props


def test_nothing_chosen_opens_the_channel_list(mv, monkeypatch):
    mv.state['status'] = status(chosen=())
    asked = []

    def ask(items, keys, picked, most):
        asked.append(([i.label for i in items], keys, picked, most))
        return ['sky-news', 'sky-sports-main-event']
    monkeypatch.setattr(multiview, 'ask_channels', ask)
    mv.opened()
    names, keys, picked, most = asked[0]
    assert names == ['Sky Sports Main Event', 'Sky Sports Premier League', 'Sky News', 'Newcastle United']
    assert picked == [] and most == 4
    # In the guide's order, whatever order they were ticked in.
    assert ('post', '/multiview/set', {'keys': 'sky-sports-main-event,sky-news'}) in mv.calls
    assert mv.props['mv.shape'] == 'side2'


def test_a_tick_past_the_most_is_refused():
    assert multiview.toggled(['a', 'b'], 'c', 3) == (['a', 'b', 'c'], '')
    assert multiview.toggled(['a', 'b', 'c'], 'd', 3) == (['a', 'b', 'c'], 'Up to 3 channels: untick one first')
    assert multiview.toggled(['a', 'b', 'c'], 'b', 3) == (['a', 'c'], '')
    assert multiview.counted(['a', 'b'], 4) == '2 of 4 chosen'


class FakeItem(object):
    def __init__(self):
        self.ticked = False

    def select(self, ticked):
        self.ticked = ticked


def picker_on(position, items, picked, most=2):
    picker = multiview.Picker()
    picker.setup(items, ['a', 'b', 'c'], picked, most)
    props, closed = {}, []

    class Listing(object):
        def getSelectedPosition(self):
            return position[0]

        def getSelectedItem(self):
            return items[position[0]]
    picker.setProperty = lambda key, value: props.__setitem__(key, value)
    picker.getControl = lambda control_id: Listing()
    picker.close = lambda: closed.append(True)
    return picker, props, closed


def test_the_channel_list_ticks_up_to_the_most_and_says_why_not_more():
    items = [FakeItem(), FakeItem(), FakeItem()]
    position = [2]
    picker, props, closed = picker_on(position, items, ['a', 'b'])
    picker.onClick(multiview.PICK_LIST)
    assert picker.picked == ['a', 'b'] and not items[2].ticked
    assert props == {'count': '2 of 2 chosen', 'note': 'Up to 2 channels: untick one first'}
    position[0] = 0
    picker.onClick(multiview.PICK_LIST)  # untick a, then c fits
    position[0] = 2
    picker.onClick(multiview.PICK_LIST)
    assert picker.picked == ['b', 'c'] and items[2].ticked and not items[0].ticked and props['note'] == ''
    picker.onClick(multiview.PICK_DONE)
    assert picker.answer == ['b', 'c'] and closed


def test_done_needs_two():
    picker, props, closed = picker_on([0], [FakeItem(), FakeItem(), FakeItem()], ['a'])
    picker.onClick(multiview.PICK_DONE)
    assert picker.answer is None and not closed and props['note'] == 'Choose at least 2 channels'


def test_without_skylines_list_kodis_own_asks_again_until_it_fits(mv, monkeypatch):
    answers = [[0, 1, 2], [2, 0]]

    class Dialog(object):
        def multiselect(self, heading, items, preselect=None, useDetails=False):
            return answers.pop(0)

    def no_file(*args):
        raise RuntimeError('XML File for Window is missing')
    monkeypatch.setattr(multiview, 'Picker', no_file)
    monkeypatch.setattr(multiview.xbmcgui, 'Dialog', Dialog)
    monkeypatch.setattr(multiview.kodi, 'addon', lambda: type('A', (), {'getAddonInfo': lambda self, k: '/addon'})())
    assert multiview.ask_channels(['x', 'y', 'z'], ['a', 'b', 'c'], [], 2) == ['c', 'a']
    assert ('notify', 'Choose 2 to 2 channels') in mv.calls


def test_sound_follows_the_focus_onto_a_tile(mv):
    mv.opened()
    focus = 'Window(Home).Property(silo.mv.focus)'
    mv.labels[focus] = '1'  # already heard: nothing sent
    mv.follow_focus()
    mv.labels[focus] = '2'
    mv.follow_focus()
    mv.follow_focus()  # once a change
    assert [c for c in mv.calls if c[1] == '/multiview/audio'] == [('post', '/multiview/audio', {'n': '1'})]
    assert mv.props['mv.sound'] == '2'
    mv.labels[focus] = ''  # on the buttons: the sound stays
    mv.follow_focus()
    mv.labels[focus] = '1'
    mv.follow_focus()
    assert [c[2] for c in mv.calls if c[1] == '/multiview/audio'] == [{'n': '1'}, {'n': '0'}]


def test_spotlight_puts_the_focused_channel_big(mv):
    mv.opened()
    mv.labels['Window(Home).Property(silo.mv.last)'] = '2'
    mv.set_layout('spotlight')
    assert ('post', '/multiview/set', {'keys': 'sky-sports-premier-league,sky-sports-main-event',
                                       'layout': 'spotlight'}) in mv.calls
    assert mv.props['mv.shape'] == 'spot2' and mv.props['mv.1.name'] == 'Sky Sports Premier League'


def test_ok_on_a_tile_lets_the_connections_go_then_plays_the_channel(mv):
    mv.opened()
    mv.av_started(PICTURE)
    mv.labels['Player.Filenameandpath'] = PICTURE
    mv.full(2)
    paths = [c[1] for c in mv.calls if c[0] == 'post']
    assert paths == ['/multiview/release']
    assert mv.played[-1][0] == 'stop' and mv.channel_opens == [{'item': {'channelid': 12}}]
    # The picture's own stop, while it waited for the server, wasn't the channel's.
    assert mv.ours['kind'] == 'channel'


def test_back_from_the_channel_plays_the_picture_again(mv):
    mv.opened()
    mv.full(1)
    mv.av_started('pvr://channels/tv/1.pvr')
    mv.conditions['Window.IsActive(fullscreenvideo)'] = True
    mv.ours['shown'] = True
    mv.conditions['Window.IsActive(fullscreenvideo)'] = False
    mv.stopped()  # Back (Skyline's stops live TV)
    played = len(mv.played)
    mv.keep_picture()
    assert mv.played[played][0] == PICTURE and mv.ours['kind'] == 'picture'


def test_leaving_the_page_stops_the_picture_and_frees_the_connections(mv):
    mv.opened()
    mv.labels['Player.Filenameandpath'] = PICTURE
    mv.stray_picture()
    assert mv.played[-1][0] == 'stop' and mv.ours is None
    assert ('post', '/multiview/release', {}) in mv.calls


def test_something_else_started_over_the_page_is_left_alone(mv):
    mv.opened()
    mv.av_started('pvr://channels/tv/41.pvr')
    mv.ours['at'] -= 60  # well after the picture should have started
    mv.av_started('pvr://channels/tv/41.pvr')
    assert mv.ours is None
    mv.conditions['Player.HasMedia'] = True
    played = len(mv.played)
    mv.keep_picture()
    assert len(mv.played) == played


def test_no_server_says_so(mv, monkeypatch):
    monkeypatch.setattr(multiview, 'server_address', lambda: '')
    mv.opened()
    assert mv.props['mv.note'] == 'Multiview needs Live TV from the IPTV playlist server'
    assert mv.props.get('mv.count', '') == '' and not mv.played


def test_tile_controls_match_the_skins():
    assert multiview.tile_control('side2', 1) == 6201
    assert multiview.tile_control('side4', 4) == 6212
    assert multiview.tile_control('spot3', 2) == 6218
    assert multiview.tile_control('spot2', 3) is None and multiview.tile_control('', 1) is None


def test_page_opened_before_its_layout_was_known_starts_on_a_tile(mv, monkeypatch):
    focused = []
    monkeypatch.setattr(multiview.xbmc, 'executebuiltin', lambda action: focused.append(action))
    mv.conditions['Control.HasFocus(6241)'] = True
    mv.labels['Window(Home).Property(silo.mv.last)'] = '2'
    mv.opened()
    assert focused == ['SetFocus(6202)']


def test_the_server_releases_only_once_the_player_has_let_the_picture_go(mv):
    mv.opened()
    mv.av_started(PICTURE)
    mv.labels['Player.Filenameandpath'] = PICTURE
    mv.labels['stops_after'] = '3'
    looks = []

    class Monitor(object):
        def waitForAbort(self, seconds):
            looks.append(seconds)
            if len(looks) == 3:
                mv.conditions['Player.HasMedia'] = False
            assert ('post', '/multiview/release', {}) not in mv.calls
            return False

    mv.monitor = Monitor()
    mv.full(1)
    assert len(looks) == 3
    assert ('post', '/multiview/release', {}) in mv.calls and mv.channel_opens == [{'item': {'channelid': 11}}]


def test_the_note_lasts_as_long_as_the_server_takes():
    side, spot = ('side', ['a', 'b']), ('spotlight', ['a', 'b'])
    assert multiview.change_wait(spot, spot) == 0                     # only the sound: at once
    assert multiview.change_wait(side, ('side', ['b', 'a'])) == 0     # side's order: switched at once
    assert multiview.change_wait(spot, ('spotlight', ['b', 'a'])) == 2  # another big tile: starts again
    assert multiview.change_wait(side, spot) == 2                     # a layout: the picture starts again
    assert multiview.change_wait(spot, ('spotlight', ['a', 'c'])) == 6  # a channel opens first


def test_ok_on_a_small_spotlight_tile_makes_it_the_big_one(mv):
    mv.state['status'] = dict(mv.state['status'], layout='spotlight')
    mv.opened()
    mv.full(2)
    assert ('post', '/multiview/set', {'keys': 'sky-sports-premier-league,sky-sports-main-event',
                                       'layout': 'spotlight', 'audio': '0'}) in mv.calls
    assert mv.channel_opens == [] and not mv.swapping


def test_a_second_ok_before_the_swap_is_done_swaps_nothing(mv):
    mv.state['status'] = dict(mv.state['status'], layout='spotlight')
    mv.opened()
    mv.swapping = True  # the first OK's swap on its way
    mv.full(2)
    assert not [c for c in mv.calls if c[1] == '/multiview/set'] and mv.channel_opens == []


def test_a_small_spotlight_tile_focused_is_heard_and_stays_small(mv):
    mv.state['status'] = dict(mv.state['status'], layout='spotlight')
    mv.opened()
    mv.labels['Window(Home).Property(silo.mv.focus)'] = '2'
    for _ in range(3):
        mv.follow_focus()
    assert [c for c in mv.calls if c[1] == '/multiview/audio'] == [('post', '/multiview/audio', {'n': '1'})]
    assert not [c for c in mv.calls if c[1] == '/multiview/set']


def test_the_tile_menus_full_screen_plays_a_small_spotlight_tile(mv, monkeypatch):
    mv.state['status'] = dict(mv.state['status'], layout='spotlight')
    mv.opened()
    mv.labels['Window(Home).Property(silo.mv.focus)'] = '2'

    class Dialog(object):
        def select(self, heading, items, useDetails=False, preselect=-1):
            return [i.label for i in items].index('Full screen')

    monkeypatch.setattr(multiview.xbmcgui, 'Dialog', Dialog)
    mv.menu()
    assert mv.channel_opens == [{'item': {'channelid': 12}}]
    assert not [c for c in mv.calls if c[1] == '/multiview/set']


def test_ok_on_the_big_spotlight_tile_plays_it_full_screen(mv):
    mv.state['status'] = dict(mv.state['status'], layout='spotlight')
    mv.opened()
    mv.full(1)
    assert mv.channel_opens == [{'item': {'channelid': 11}}]


def test_only_the_playlist_servers_own_playlist_is_asked(tmp_path, monkeypatch):
    folder = tmp_path / 'pvr.iptvsimple'
    folder.mkdir()
    (folder / 'instance-settings-31.xml').write_text(
        '<settings><setting id="m3uPathType">1</setting>'
        '<setting id="m3uUrl">http://provider.example:8080/get.php?username=u&amp;type=m3u_plus</setting></settings>')
    monkeypatch.setattr(kodi, 'addon_data_dir', lambda: str(tmp_path))
    assert multiview.server_address() == ''


def test_the_button_shows_only_when_the_server_has_multiview(mv, monkeypatch):
    mv.check()
    assert mv.props['mv.on'] == '1'
    mv.state['status'] = {'error': 'not available'}  # an older server: no Multiview
    mv.check()
    assert 'mv.on' not in mv.props
    monkeypatch.setattr(multiview, 'server_address', lambda: '')
    mv.props['mv.on'] = '1'
    mv.check()
    assert 'mv.on' not in mv.props


def test_live_now_puts_your_teams_match_first_then_by_kick_off():
    channels = [
        {'key': 'a', 'number': 2, 'now': 'Live: Spurs v Leeds', 'live': True, 'started': 200},
        {'key': 'b', 'number': 1, 'now': 'Live Brentford v Newcastle', 'live': True, 'started': 300},
        {'key': 'c', 'number': 3, 'now': 'Live Darts', 'live': True, 'started': 100},
        {'key': 'd', 'number': 4, 'now': 'Spurs v Leeds', 'live': True, 'started': 200},  # the same match twice
        {'key': 'e', 'number': 5, 'now': 'Arsenal v Chelsea', 'live': False, 'started': 50},  # a replay
        {'key': 'f', 'number': 6, 'now': 'Villa v Wolves', 'live': True, 'started': 150}]
    picks, yours = multiview.live_now(channels, ['Newcastle'], 3)
    assert [c['key'] for c in picks] == ['b', 'f', 'a'] and yours
    picks, yours = multiview.live_now(channels, [], 4)
    assert [c['key'] for c in picks] == ['f', 'a', 'b', 'c'] and not yours


def test_a_tile_swaps_its_channel_and_trades_places_with_one_on_another():
    assert multiview.swapped(['a', 'b', 'c'], 2, 'd') == ['a', 'd', 'c']
    assert multiview.swapped(['a', 'b', 'c'], 1, 'c') == ['c', 'b', 'a']


def live_status():
    live = [dict(c, live=bool(c['now']), started=n) for n, c in enumerate(CHANNELS)]
    live[2]['live'] = False
    return dict(status(), channels=live)


def test_live_now_ticks_the_matches_in_the_channel_list(mv, monkeypatch):
    from resources.lib.silokodi import sportshub, tvrows
    mv.state['status'] = live_status()
    monkeypatch.setattr(sportshub, 'load_team', lambda path: 'Newcastle')
    monkeypatch.setattr(tvrows, 'team_names', lambda value: [])
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    monkeypatch.setattr(kodi, 'profile_dir', lambda: '/tmp')
    asked = []
    monkeypatch.setattr(multiview, 'ask_channels',
                        lambda items, keys, picked, most: asked.append(picked) or list(picked))
    mv.live_now()
    assert asked == [['sky-sports-main-event', 'sky-sports-premier-league']]
    assert ('post', '/multiview/set', {'keys': 'sky-sports-main-event,sky-sports-premier-league',
                                       'layout': 'spotlight'}) in mv.calls


def test_live_now_with_one_match_keeps_the_channels(mv, monkeypatch):
    from resources.lib.silokodi import sportshub, tvrows
    one = live_status()
    one['channels'][1]['live'] = False
    mv.state['status'] = one
    monkeypatch.setattr(sportshub, 'load_team', lambda path: '')
    monkeypatch.setattr(tvrows, 'team_names', lambda value: [])
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    monkeypatch.setattr(kodi, 'profile_dir', lambda: '/tmp')
    mv.live_now()
    assert ('notify', 'Only 1 live match now') in mv.calls
    assert not [c for c in mv.calls if c[0] == 'post']


def test_tile_menu_changes_only_that_tile_and_the_sound_stays(mv, monkeypatch):
    mv.state['status'] = status(chosen=('sky-sports-main-event', 'sky-sports-premier-league', 'team'), audio=0)
    mv.opened()
    mv.labels['Window(Home).Property(silo.mv.focus)'] = '2'
    shown = []

    class Dialog(object):
        def select(self, heading, items, useDetails=False, preselect=-1):
            shown.append((heading, [i.label for i in items], preselect))
            return [i.label for i in items].index('Sky News')

    monkeypatch.setattr(multiview.xbmcgui, 'Dialog', Dialog)
    mv.menu()
    heading, labels, preselect = shown[0]
    assert heading == 'Sky Sports Premier League' and labels[:2] == ['Full screen', 'Remove this channel']
    assert labels[preselect] == 'Sky Sports Premier League'
    assert ('post', '/multiview/set', {'keys': 'sky-sports-main-event,sky-news,team', 'audio': '0'}) in mv.calls


def test_tile_menu_has_no_remove_with_two(mv, monkeypatch):
    mv.opened()
    mv.labels['Window(Home).Property(silo.mv.focus)'] = '1'
    shown = []

    class Dialog(object):
        def select(self, heading, items, useDetails=False, preselect=-1):
            shown.append([i.label for i in items])
            return -1

    monkeypatch.setattr(multiview.xbmcgui, 'Dialog', Dialog)
    mv.menu()
    assert 'Remove this channel' not in shown[0] and shown[0][0] == 'Full screen'


def test_a_tile_whose_feed_is_down_says_reconnecting(mv):
    mv.opened()
    mv.state['status'] = dict(mv.state['status'], down=['sky-sports-premier-league'])
    mv.poll()
    assert mv.props.get('mv.2.down') == '1' and 'mv.1.down' not in mv.props
    mv.state['status'] = dict(mv.state['status'], down=[])
    mv.poll()
    assert 'mv.2.down' not in mv.props


def test_no_answer_asks_again_soon(mv, monkeypatch):
    clock = [5000.0]
    monkeypatch.setattr(multiview.time, 'time', lambda: clock[0])

    def down(url, timeout=None):
        raise multiview.requests.ConnectionError('refused')

    monkeypatch.setattr(multiview.requests, 'get', down)
    mv.check()
    assert 'mv.on' not in mv.props
    assert clock[0] - mv.checked == multiview.CHECK_EVERY - multiview.CHECK_AGAIN


# ----- Multiview from what's on: the Live TV overlay's button, the options panel's item -----

def starting(monkeypatch, answer):
    """The channel list answering answer(ticked) (None: Back), and the builtins run."""
    asked, ran = [], []
    monkeypatch.setattr(multiview, 'ask_channels',
                        lambda items, keys, picked, most: asked.append(list(picked)) or answer(list(picked)))
    monkeypatch.setattr(multiview.xbmc, 'executebuiltin', ran.append)
    return asked, ran


def test_multiview_from_the_channel_playing_puts_it_big_and_heard(mv, monkeypatch):
    mv.labels['VideoPlayer.ChannelName'] = 'Sky News'
    asked, ran = starting(monkeypatch, lambda ticked: ticked + ['sky-sports-main-event'])
    mv.start_from()
    assert asked == [['sky-news']]
    # The channel first: Spotlight's big tile, with its sound; the rest in the guide's order.
    assert ('post', '/multiview/set', {'keys': 'sky-news,sky-sports-main-event', 'layout': 'spotlight',
                                       'audio': '0'}) in mv.calls
    # The page focuses the tile focused last: the big one, so the sound stays put.
    assert ran == ['SetProperty(silo.mv.last,1,home)', 'ActivateWindow(1179)']
    assert mv.props['mv.shape'] == 'spot2'
    mv.opened()  # the page: its picture takes the channel's place
    assert mv.played[-1][:2] == (PICTURE, True)


def test_watch_in_multiview_starts_from_the_programmes_channel(mv, monkeypatch):
    mv.labels['VideoPlayer.ChannelName'] = 'Sky News'  # another channel plays
    asked, _ = starting(monkeypatch, lambda ticked: ['sky-news'] + ticked)
    mv.start_from('Sky Sports Premier League')
    assert asked == [['sky-sports-premier-league']]
    assert ('post', '/multiview/set', {'keys': 'sky-sports-premier-league,sky-news', 'layout': 'spotlight',
                                       'audio': '0'}) in mv.calls


def test_back_in_the_channel_list_leaves_what_plays(mv, monkeypatch):
    mv.labels['VideoPlayer.ChannelName'] = 'Sky News'
    asked, ran = starting(monkeypatch, lambda ticked: None)
    mv.start_from()
    assert asked == [['sky-news']] and ran == [] and mv.played == []
    assert not [c for c in mv.calls if c[0] == 'post']


def test_the_same_choice_opens_the_page_with_nothing_sent(mv, monkeypatch):
    mv.state['status'] = status(chosen=('sky-news', 'sky-sports-main-event'), layout='spotlight')
    _, ran = starting(monkeypatch, lambda ticked: ['sky-sports-main-event', 'sky-news'])
    mv.start_from('Sky News')
    assert not [c for c in mv.calls if c[0] == 'post'] and ran[-1] == 'ActivateWindow(1179)'


def test_a_channel_multiview_hasnt_or_no_server_says_so(mv, monkeypatch):
    asked, ran = starting(monkeypatch, lambda ticked: ticked)
    mv.start_from('BBC One')
    assert ('notify', "BBC One isn't one of Multiview's channels") in mv.calls

    def down(url, timeout=None):
        raise multiview.requests.ConnectionError('refused')
    monkeypatch.setattr(multiview.requests, 'get', down)
    mv.start_from('Sky News')
    assert ('notify', 'No answer from the playlist server') in mv.calls
    assert asked == [] and ran == []


def test_a_tile_full_screen_hides_the_overlays_multiview_button(mv):
    mv.opened()
    mv.full(1)
    assert mv.props['mv.full'] == '1'
    mv.av_started('pvr://channels/tv/1.pvr')
    mv.stopped()  # Back to the page
    assert 'mv.full' not in mv.props
    mv.props['mv.full'] = '1'  # left by a service that stopped with a tile full screen
    multiview.Multiview(monitor=None)
    assert 'mv.full' not in mv.props


def test_the_overlay_and_the_panel_start_it_through_the_service(monkeypatch):
    from types import SimpleNamespace
    from resources.lib.silokodi import commands
    started = []
    service = SimpleNamespace(multiview=SimpleNamespace(start_from=started.append))
    monkeypatch.setattr(kodi, 'background', lambda name, target, *args: target(*args))
    commands.multiview(service, {'action': 'start'})  # the overlay: the channel playing
    commands.multiview(service, {'action': 'start', 'channel': 'Sky News'})
    assert started == ['', 'Sky News']
