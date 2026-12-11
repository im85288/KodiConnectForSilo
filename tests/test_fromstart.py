from resources.lib.silokodi import fromstart, serviceclient

SHOWS = [{'start': 1000, 'end': 2000, 'title': 'Match', 'broadcastid': 7},
         {'start': 2000, 'end': 3000, 'title': 'Next', 'broadcastid': 8}]


def test_the_programme_on_now_or_by_its_start():
    assert fromstart.programme(SHOWS, now=1500)['title'] == 'Match'
    assert fromstart.programme(SHOWS, start=2030, now=1500)['title'] == 'Next'
    assert fromstart.programme(SHOWS, start=5000, now=1500) is None


def setup(monkeypatch, archive, bbc, episode):
    played, notices = [], []
    channel = {'channelid': 1, 'label': 'BBC One' if bbc else 'Sky Sports Main Event', 'hasarchive': archive}
    monkeypatch.setattr(fromstart.banner, 'shown_channel', lambda name: channel)
    monkeypatch.setattr(fromstart.banner, 'broadcasts', lambda ch, now=None: SHOWS)
    monkeypatch.setattr(fromstart.kodi, 'jsonrpc', lambda method, **params: played.append(('catchup', params)))
    monkeypatch.setattr(fromstart.kodi, 'notify', lambda text: notices.append(text))
    from resources.lib.silokodi import iplayer
    monkeypatch.setattr(iplayer, 'installed', lambda: True)
    monkeypatch.setattr(iplayer, 'find_episode', lambda name, start: episode)
    monkeypatch.setattr(iplayer, 'play', lambda path: played.append(('iplayer', path)))
    return channel, played, notices


def test_a_bbc_programme_plays_from_iplayer_first(monkeypatch):
    _, played, _ = setup(monkeypatch, archive=True, bbc=True, episode=('m001', 'Match', '', ''))
    assert fromstart.play('BBC One', now=1500) and played[0][0] == 'iplayer' and 'm001' in played[0][1]


def test_not_on_iplayer_the_providers_catch_up(monkeypatch):
    _, played, _ = setup(monkeypatch, archive=True, bbc=True, episode=None)
    assert fromstart.play('BBC One', now=1500) and played == [('catchup', {'item': {'broadcastid': 7}})]


def test_other_channels_from_catch_up_or_not_at_all(monkeypatch):
    _, played, _ = setup(monkeypatch, archive=True, bbc=False, episode=None)
    assert fromstart.play('Sky Sports Main Event', now=1500) and played[0][0] == 'catchup'
    _, played, notices = setup(monkeypatch, archive=False, bbc=False, episode=None)
    assert not fromstart.play('Sky Sports Main Event', now=1500) and not played and notices


def test_a_programme_not_started_isnt_played(monkeypatch):
    _, played, notices = setup(monkeypatch, archive=True, bbc=False, episode=None)
    assert not fromstart.play('Sky Sports Main Event', start=2000, now=1500) and not played and notices


def test_menu_on_a_channel_card_opens_the_options_panel(monkeypatch):
    from resources.lib.silokodi import context, options
    opened = []
    monkeypatch.setattr(context.kodi, 'jsonrpc', lambda method, **params: {
        'channeldetails': {'channelid': 3, 'label': 'BBC Two'}})
    monkeypatch.setattr(options, 'open_for', lambda name, start=None, recent='', now=None: opened.append((name, recent)))
    assert context.tv_card_menu('3', recent='3') and opened == [('BBC Two', '3')]


def test_the_options_for_a_programme_likeliest_first():
    from resources.lib.silokodi.options import actions
    assert actions('now', True, True, False, False, False) == ['from_start', 'live']
    assert actions('now', False, False, False, False, True) == ['live', 'remove_recent']
    assert actions('past', True, True, True, False, False) == ['iplayer', 'catchup']
    assert actions('past', False, False, False, False, False) == []
    assert actions('future', True, True, True, False, False) == ['remind']
    assert actions('future', True, True, True, True, True) == ['unremind', 'remove_recent']


def test_an_iplayer_cards_options():
    from resources.lib.silokodi.options import iplayer_actions
    assert iplayer_actions(True, False, True, 'b006wnfw') == ['resume', 'watched', 'remove_iplayer', 'episodes']
    assert iplayer_actions(False, True, False, '') == ['play', 'unwatched']


def test_mark_as_watched_sets_kodis_play_count(monkeypatch):
    from resources.lib.silokodi import options
    asked = []
    monkeypatch.setattr(options.kodi, 'jsonrpc', lambda method, **params: asked.append((method, params)))
    monkeypatch.setattr(options.kodi, 'set_property', lambda key, value: None)
    options.run_iplayer('watched', {'kind': 'iplayer', 'path': 'plugin://plugin.video.iplayerwww/?url=x&mode=202'})
    assert asked == [('Files.SetFileDetails', {'file': 'plugin://plugin.video.iplayerwww/?url=x&mode=202',
                                               'media': 'video', 'playcount': 1})]


def test_a_silo_cards_options_in_its_menus_order():
    from resources.lib.silokodi.options import silo_actions
    assert silo_actions(True, False, False, False) == ['dismiss', 'watchlist_add', 'rate', 'silo_watched',
                                                       'not_interested']
    assert silo_actions(False, True, True, True) == ['watchlist_remove', 'rate', 'silo_unwatched', 'interested']


def test_an_info_page_episode_has_play_first_and_more_options_last(monkeypatch):
    from resources.lib.silokodi import options
    props = {}
    monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(options.kodi, 'string', lambda n: {30278: 'Resume from %s'}.get(n, str(n)))
    monkeypatch.setattr(options.kodi, 'jsonrpc', lambda method, **params: {
        'episodedetails': {'resume': {'position': 2185}, 'title': 'Pilot', 'showtitle': 'Yellowjackets',
                           'season': 1, 'episode': 1, 'art': {}}})
    monkeypatch.setattr(serviceclient, 'ask_service', lambda path, **query: {'content_id': 'series-1', 'watchlist': False,
                                                                             'not_interested': False})
    import xbmc
    monkeypatch.setattr(xbmc, 'executebuiltin', lambda command: None, raising=False)
    assert options.open_silo('episode', '42', False, False, playable=True)
    keys = [props['opt.%d.key' % n] for n in range(1, 7)]
    assert keys == ['play_resume', 'play_start', 'watchlist_add', 'rate', 'silo_watched', 'more']
    assert props['opt.1.label'] == 'Resume from 00:36:25'
