# -*- coding: utf-8 -*-
"""The review's fixes to the TV page's rows, Live TV's banner, the theme tune
and playback (December 2026)."""
import datetime
import time

from resources.lib.silokodi import banner, kodi, tvrows


def utc(hour, minute=0):
    return datetime.datetime(2026, 12, 19, hour, minute, tzinfo=datetime.timezone.utc)


def epoch(hour, minute=0):
    return int(utc(hour, minute).timestamp())


class Home(object):
    """Home's window properties: what set_property wrote, get_property reads."""

    def __init__(self, monkeypatch, values=None):
        self.values = dict(values or {})
        self.writes = []
        monkeypatch.setattr(kodi, 'get_property', lambda key: self.values.get(key, ''))
        monkeypatch.setattr(kodi, 'set_property', self.set)

    def set(self, key, value):
        self.writes.append(key)
        self.values[key] = value


# ----- reminders: the channel's id whole, and one match's not another's -----

def test_a_banner_reminder_keeps_its_channels_id_whole(monkeypatch, tmp_path):
    path = str(tmp_path / 'reminders.json')
    monkeypatch.setattr(tvrows, 'reminders_path', lambda: path)
    Home(monkeypatch, {'banner.when': 'future', 'banner.start': '2000', 'banner.channelid': '123',
                       'banner.title': 'Fulham v Newcastle'})
    assert banner.play() is False
    assert tvrows.load_reminders(path) == {'2000': {'title': 'Fulham v Newcastle', 'ids': ['123']}}


def test_a_reminder_saved_with_its_id_as_a_string_plays_that_channel(monkeypatch, tmp_path):
    path = str(tmp_path / 'reminders.json')
    tvrows.save_reminders({'2000': {'title': 'Match', 'ids': '123'}}, path)  # as the banner saved them
    assert tvrows.due_reminders(2000, path) == [{'title': 'Match', 'ids': ['123'], 'start': '2000'}]
    opened = []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: opened.append((method, params)))
    tvrows.watch('123')
    assert opened == [('Player.Open', {'item': {'channelid': 123}})]  # not a choice of channels 1, 2 and 3


def test_reminders_for_two_matches_near_in_time_are_two(tmp_path):
    path = str(tmp_path / 'reminders.json')
    assert tvrows.toggle_reminder(str(epoch(15)), ['1'], 'Arsenal v Spurs', path) is True
    assert tvrows.toggle_reminder(str(epoch(15, 30)), ['2'], 'Fulham v Newcastle', path) is True
    assert set(tvrows.load_reminders(path)) == {str(epoch(15)), str(epoch(15, 30))}
    assert tvrows.toggle_reminder(str(epoch(15, 30)), ['2'], 'Fulham v Newcastle', path) is False  # only it goes
    assert set(tvrows.load_reminders(path)) == {str(epoch(15))}


def test_two_matches_at_one_kick_off_each_keep_their_reminder(tmp_path):
    path = str(tmp_path / 'reminders.json')
    start = epoch(20)
    assert tvrows.toggle_reminder(str(start), ['5'], 'Real Madrid v Liverpool', path)
    assert tvrows.toggle_reminder(str(start), ['6'], 'Bayern Munich v Arsenal', path)
    reminders = tvrows.load_reminders(path)
    assert sorted(reminders) == [str(start), str(start + 1)]  # the next free second
    assert reminders[str(start + 1)]['title'] == 'Bayern Munich v Arsenal'
    assert tvrows.toggle_reminder(str(start), ['6'], 'Bayern Munich v Arsenal', path) is False
    assert [r['title'] for r in tvrows.due_reminders(start, path)] == ['Real Madrid v Liverpool']


def test_only_the_same_matchs_cards_say_a_reminder_is_set():
    reminded = {str(epoch(15)): {'title': 'Arsenal v Spurs', 'ids': ['1']}}
    assert tvrows.reminded_near(epoch(15), reminded, ['1'], 'Arsenal v Spurs')
    assert tvrows.reminded_near(epoch(14, 45), reminded, ['7'], 'Live: Arsenal v Spurs')  # its other channel
    assert not tvrows.reminded_near(epoch(15, 30), reminded, ['2'], 'Fulham v Newcastle')  # another match near it
    assert not tvrows.reminded_near(epoch(14), reminded, ['3'], 'Six Nations: England v Wales')
    assert not tvrows.reminded_near(epoch(17), reminded, ['1'], 'Arsenal v Spurs')  # too far apart
    assert tvrows.reminded_near(epoch(15, 30), set(reminded))  # given only their times: near is enough, as before


def test_a_fixture_reminder_marks_its_guide_card_and_no_other():
    reminded = {str(epoch(15)): {'title': 'Newcastle United v Chelsea', 'ids': []}}  # set before the guide had it
    channels = {'Main Event': {'channelid': 9, 'label': 'Main Event', 'icon': 'me.png'}}
    match = {'title': 'Newcastle v Chelsea', 'channels': ['Main Event'], 'start': utc(14, 30), 'stop': utc(17)}
    assert tvrows.guide_match_card(match, channels, utc(12), reminded)['card.sub'].endswith('reminder set')
    other = dict(match, title='Fulham v Brentford', start=utc(15, 30), stop=utc(17, 30))
    assert 'reminder' not in tvrows.guide_match_card(other, channels, utc(12), reminded)['card.sub']


def test_the_banner_hint_knows_a_fixtures_reminder_on_its_channels_programme(monkeypatch, tmp_path):
    path = str(tmp_path / 'reminders.json')
    monkeypatch.setattr(tvrows, 'reminders_path', lambda: path)
    tvrows.toggle_reminder(str(epoch(15)), [], 'Newcastle United v Chelsea', path)
    monkeypatch.setattr(banner, '_broadcasts', {})
    guide = [('Football Show', (14, 0), (14, 30)), ('Premier League: Newcastle v Chelsea', (14, 30), (16, 0)),
             ('Fulham v Brentford', (16, 0), (18, 0))]

    def jsonrpc(method, **params):
        if method == 'PVR.GetChannels':
            return {'channels': [{'channelid': 9, 'label': 'Test Kodi', 'icon': '', 'hasarchive': False}]}
        if method == 'PVR.GetBroadcasts':
            return {'broadcasts': [{'title': title, 'starttime': utc(*s).strftime('%Y-%m-%d %H:%M:%S'),
                                    'endtime': utc(*e).strftime('%Y-%m-%d %H:%M:%S')} for title, s, e in guide]}
        return None
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    home = Home(monkeypatch)
    banner.step(1, now=epoch(14, 10))
    assert home.values['banner.title'] == 'Premier League: Newcastle v Chelsea'
    assert home.values['banner.hint'] == 'Reminder set  ·  OK to remove'
    assert 'banner.number' not in home.values and 'banner.fromstart' not in home.values  # Skyline reads neither
    banner.step(1, now=epoch(14, 10))  # another match, near in time
    assert home.values['banner.title'] == 'Fulham v Brentford' and home.values['banner.hint'] == 'OK  Remind me'


# ----- guide times without strptime (Kodi's embedded Python can lose it) -----

def strptime_guide_time(value):
    """guide_time as it was, with strptime."""
    try:
        moment = datetime.datetime.strptime(value[:14], '%Y%m%d%H%M%S')
        offset = value[14:].strip() or '+0000'
        sign = -1 if offset.startswith('-') else 1
        delta = datetime.timedelta(hours=int(offset[1:3]), minutes=int(offset[3:5]))
        return moment.replace(tzinfo=datetime.timezone(sign * delta))
    except (ValueError, IndexError, TypeError):
        return None


def test_guide_times_are_read_by_hand_as_strptime_read_them():
    import random
    rng = random.Random(7)
    values = ['20261107150000 +0000', '20261107150000 +0100', '20261231233000 -0500', '20261107150000',
              '20260230120000 +0000', '20261107250000 +0000', '2026110715000 +0000', '202611071500 +0000',
              '20261107150000 +01', '', 'nonsense', None]
    for _ in range(500):
        moment = datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=rng.randrange(366 * 86400))
        values.append(moment.strftime('%Y%m%d%H%M%S') + rng.choice(('', ' +0000', ' +0100', ' -0330')))
    for value in values:
        assert tvrows.guide_time(value) == strptime_guide_time(value), value


def test_kodis_broadcast_times_are_read_without_strptime(monkeypatch):
    def strptime_failing(*args):
        raise TypeError("'NoneType' object is not callable")  # as Kodi's Python can after a first use
    monkeypatch.setattr(tvrows.datetime, 'datetime', type('Lost', (datetime.datetime,), {
        'strptime': staticmethod(strptime_failing)}))
    on = {'starttime': '2026-11-26 19:30:00', 'endtime': '2026-11-26 21:15:00'}
    assert tvrows.broadcast_stop(on) == utc(21, 15).replace(year=2026, month=11, day=26)
    assert tvrows.broadcast_stop({'endtime': ''}) is None and tvrows.broadcast_stop({}) is None
    assert tvrows.times(on) == '%s – %s' % (time.strftime('%H:%M', time.localtime(1795721400)),
                                            time.strftime('%H:%M', time.localtime(1795727700)))
    assert tvrows.guide_time('20261126211500 +0000') == utc(21, 15).replace(year=2026, month=11, day=26)


# ----- the theme tune: quieter while it plays, and not the viewer's playback -----

class Mixer(object):
    level = 80

    def get(self):
        return self.level

    def set(self, value):
        self.level = value


class KodiPlayer(object):
    """xbmc.Player as the theme sees it: play() only asks, Kodi starts it a moment later."""
    file = ''

    def play(self, path, item, windowed):
        self.asked = path

    def isPlaying(self):
        return bool(self.file)

    isPlayingAudio = isPlaying

    def getPlayingFile(self):
        return self.file

    def stop(self):
        self.file = ''


def theme_and_player(monkeypatch, tmp_path):
    from resources.lib.silokodi import service as service_module, theme
    monkeypatch.setattr(theme.xbmc, 'getCondVisibility', lambda condition: True)  # the show's page is open
    tune = theme.ThemePlayer(lambda: True, str(tmp_path), volume=lambda: 50, mixer=Mixer())
    tune.player = KodiPlayer()
    path = str(tmp_path / 'silo-series-tvdb-1.mp3')
    monkeypatch.setattr(tune, 'fetch', lambda show_id, download: path)
    monkeypatch.setattr(tune, 'wait_for_rail', lambda show, rail: True)
    player = service_module.Player.__new__(service_module.Player)
    player.service = type('Service', (), {'theme': tune, 'tv_rows_due': 0})()
    return tune, player, path, service_module


def test_the_theme_tune_stays_quieter_once_kodi_starts_it(monkeypatch, tmp_path):
    tune, player, path, service_module = theme_and_player(monkeypatch, tmp_path)
    home = Home(monkeypatch)
    tune._start('series-tvdb-1', None)
    assert tune.mixer.level == 40 and tune.owns(path) and not tune.owns('/films/Heat (1995).mkv')
    tune.tick()
    assert tune.mixer.level == 40  # asked, not started yet: still quieter
    tune.player.file = path  # Kodi starts it, and tells the service's player too
    monkeypatch.setattr(service_module.xbmc, 'getInfoLabel', lambda label: path)
    player.onPlayBackStarted()
    tune.tick()
    assert tune.mixer.level == 40 and tune.heard
    tune.player.file = ''  # the tune ends
    player._ended()
    assert 'stopped_at' not in home.values and player.service.tv_rows_due == 0  # not the viewer's playback
    tune.tick()
    assert tune.mixer.level == 80  # ended: Kodi's volume back


def test_a_film_over_the_theme_tune_gets_kodis_volume_back(monkeypatch, tmp_path):
    tune, player, path, service_module = theme_and_player(monkeypatch, tmp_path)
    tune._start('series-tvdb-1', None)
    monkeypatch.setattr(service_module.xbmc, 'getInfoLabel', lambda label: '/films/Heat (1995).mkv')
    player.onPlayBackStarted()
    assert tune.mixer.level == 80 and not player.theme_playing


def test_a_theme_tune_kodi_never_starts_gives_the_volume_back(monkeypatch, tmp_path):
    from resources.lib.silokodi import theme
    tune, player, path, service_module = theme_and_player(monkeypatch, tmp_path)
    tune._start('series-tvdb-1', None)
    tune.asked_at -= theme.START_WAIT + 1
    tune.tick()
    assert tune.mixer.level == 80


# ----- a Live TV channel change: Kodi's channels read once -----

def guide_time(hours):
    """Kodi's guide time (UTC) hours from the start of this hour. The guide here was
    fixed times once (2026-12-19 14:00-17:00), and the test failed from 16:00 that day,
    when the next programme had begun."""
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(int(time.time()) // 3600 * 3600 + hours * 3600))


def live_tv(monkeypatch):
    """A service watching Live TV, with Kodi's JSON-RPC counted: each channel's
    programme on now began an hour before this hour, its next begins the next hour."""
    from resources.lib.silokodi import service as service_module
    from tests.test_service import bare_service
    asked = []
    found = [{'channelid': n, 'channelnumber': n, 'label': 'Channel %d' % n, 'icon': '%d.png' % n,
              'hasarchive': n == 2, 'hidden': False,
              'broadcastnow': {'title': 'Now %d' % n, 'thumbnail': 'now%d.jpg' % n, 'genre': ['Live'],
                               'starttime': guide_time(-1), 'endtime': guide_time(1)},
              'broadcastnext': {'title': 'Next %d' % n, 'starttime': guide_time(1)}} for n in range(1, 6)]

    def jsonrpc(method, **params):
        asked.append(method)
        if method == 'Player.GetActivePlayers':
            return [{'playerid': 1}]
        if method == 'Player.GetItem':
            return {'item': {'type': 'channel', 'id': 2}}
        if method == 'PVR.GetChannels':
            return {'channels': [dict(c) for c in found]}
        if method == 'PVR.GetBroadcasts':
            return {'broadcasts': [{'title': 'Next %d' % params['channelid'], 'starttime': guide_time(1),
                                    'endtime': guide_time(2)}]}
        return None
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    monkeypatch.setattr(banner, '_broadcasts', {})
    monkeypatch.setattr(tvrows, '_now_cache', {'at': 0, 'by_name': {}})
    labels = {'VideoPlayer.Title': 'Now 2', 'VideoPlayer.ChannelName': 'Channel 2'}
    monkeypatch.setattr(service_module.xbmc, 'getCondVisibility', lambda condition: 'LiveTV' in condition)
    monkeypatch.setattr(service_module.xbmc, 'getInfoLabel', lambda label: labels.get(label, ''))
    return bare_service(), asked, labels, Home(monkeypatch)


def test_a_channel_change_reads_kodis_channels_once(monkeypatch):
    service, asked, labels, home = live_tv(monkeypatch)
    service.publish_tv_title()
    assert asked.count('PVR.GetChannels') == 1 and asked.count('Player.GetItem') == 1 and len(asked) == 4  # was 14
    values = home.values
    assert values['tv.playing_id'] == '2' and values['tv.playing_archive'] == '1'
    assert values['tv.banner_picture'] == 'now2.jpg' and values['tv.banner_live'] == '1'
    assert values['tv.next1.title'] == 'Next 2' and values['tv.chprev.name'] == 'Channel 1'
    assert values['tv.chnext.name'] == 'Channel 3' and values['mini.1.name'] == 'Channel 2'
    assert not any(key in values for key in ('tv.fromstart', 'tv.playing_tint'))  # Skyline reads neither
    del asked[:]
    labels.update({'VideoPlayer.Title': 'Now 3', 'VideoPlayer.ChannelName': 'Channel 3'})  # Up: browsing
    service.publish_tv_title()
    assert asked.count('PVR.GetChannels') == 1 and len(asked) == 4
    assert values['tv.banner_picture'] == 'now3.jpg' and values['tv.chnext.name'] == 'Channel 4'


def test_the_overlays_refresh_reads_the_channels_once_and_writes_only_changes(monkeypatch):
    service, asked, labels, home = live_tv(monkeypatch)
    service.publish_tv_title()
    del asked[:]
    del home.writes[:]
    service.publish_neighbours('Channel 2')  # the 30-second refresh
    assert sorted(asked) == ['PVR.GetChannels', 'Player.GetActivePlayers', 'Player.GetItem']
    assert home.writes == []  # nothing changed


# ----- custom rows: a failed listing, and rows no longer asked for -----

def test_a_custom_row_keeps_its_items_when_kodi_cannot_list_it(monkeypatch, tmp_path):
    from resources.lib.silokodi import customrows
    import json
    answers, asked = [{'files': [{'label': 'A film', 'file': 'nfs://nas/share/a.mkv', 'filetype': 'file'}]}], []
    rows = customrows.CustomRows(list_directory=lambda path: asked.append(path) or answers.pop(0),
                                 saved=str(tmp_path / 'rows.json'))
    monkeypatch.setattr(rows, 'paths', lambda: ['nfs://nas/share/'])
    rows.refresh(now=1)
    saved = (tmp_path / 'rows.json').read_text()
    answers.append(None)  # the NAS asleep: Kodi's JSON-RPC error
    rows.kept['nfs://nas/share/'] = (0, rows.kept['nfs://nas/share/'][1])  # REFRESH old
    rows.refresh()
    assert len(asked) == 2 and [i['label'] for i in rows.items('nfs://nas/share/')] == ['A film']
    assert (tmp_path / 'rows.json').read_text() == saved  # not saved empty
    rows.refresh()  # the next minute: not tried again until REFRESH
    assert len(asked) == 2 and json.loads(saved)['nfs://nas/share/'][1][0]['label'] == 'A film'


def test_a_row_no_longer_asked_for_is_forgotten_and_menu_rows_stay(monkeypatch, tmp_path):
    from resources.lib.silokodi import customrows
    saved = str(tmp_path / 'rows.json')
    listing = {'files': [{'label': 'A', 'file': 'f', 'filetype': 'file'}]}
    rows = customrows.CustomRows(list_directory=lambda path: listing, saved=saved)
    monkeypatch.setattr(customrows, 'widget_paths', lambda text: ['plugin://menu/'])
    monkeypatch.setattr(customrows.kodi, 'addon_data_dir', lambda: str(tmp_path))
    (tmp_path / 'script.skinshortcuts').mkdir()
    (tmp_path / 'script.skinshortcuts' / 'skin.silo.skyline.properties').write_text('[]')
    for path in ('plugin://menu/', 'plugin://asked/?day=1', 'plugin://asked/?day=2'):
        rows.items(path)
    now = rows.asked['plugin://asked/?day=2']
    rows.asked['plugin://asked/?day=1'] -= customrows.FORGET  # asked for a day ago, not since
    rows.asked['plugin://menu/'] -= customrows.FORGET
    assert rows.paths(now) == ['plugin://menu/', 'plugin://asked/?day=2']
    assert sorted(rows.kept) == ['plugin://asked/?day=2', 'plugin://menu/']
    again = customrows.CustomRows(list_directory=lambda path: 1 / 0, saved=saved)  # Kodi restarted
    assert again.asked['plugin://asked/?day=2'] == now  # its ask kept with it
    (tmp_path / 'script.skinshortcuts' / 'skin.silo.skyline.properties').unlink()  # being written
    assert again.paths(now + customrows.FORGET) == ['plugin://menu/', 'plugin://asked/?day=2']
    (tmp_path / 'script.skinshortcuts' / 'skin.silo.skyline.properties').write_text('[]')
    assert again.paths(now + customrows.FORGET) == ['plugin://menu/']


# ----- the TV page's rows: only what Skyline reads -----

def test_the_tv_pages_cards_are_written_with_the_fields_skyline_reads():
    from resources.lib.silokodi import rows
    card = {'type': 'channel', 'label': 'Sky Sports Main Event', 'card.title': 'Newcastle v Chelsea',
            'tv.play': 'pvr://channels/tv/1.pvr', 'dbid': '', 'rating.imdb': '', 'badge1': ''}
    props = rows.row_properties(1, [card], 'tv', tvrows.CARDS, tvrows.CARD_FIELDS)
    assert len(props) == tvrows.CARDS * len(tvrows.CARD_FIELDS) + 1
    assert props['silo.tv.1.1.card.title'] == 'Newcastle v Chelsea' and props['silo.tv.1.cards'] == '1'
    assert 'silo.tv.1.1.dbid' not in props and 'silo.tv.1.1.rating.imdb' not in props
    assert set(tvrows.CARD_FIELDS) <= set(rows.FIELDS)
    # The sports screens read the iPlayer highlights row back (sportshub.highlights).
    assert {'card.title', 'card.sub', 'art.landscape', 'tv.play', 'percent'} <= set(tvrows.CARD_FIELDS)


def test_a_requests_status_is_its_dot_and_phrase():
    from resources.lib.silokodi import rows
    assert rows.request_status({'label': 'Requested', 'long': 'Waiting for approval', 'tint': 'FFF59E0B',
                                'done': 1, 'step': 2}) == {'status.tint': 'FFF59E0B',
                                                           'hero.detail': 'Waiting for approval'}
    assert not any(field.startswith('status.seg') for field in rows.FIELDS)  # no skin draws the track


# ----- a stop Silo doesn't answer -----

def test_a_stop_that_times_out_is_tried_once_and_left_to_the_ledger(tmp_path, monkeypatch):
    import json
    import requests
    from resources.lib.silokodi import playback
    from resources.lib.silokodi.store import Store
    from tests.test_api_playback import CAPABILITY, Response, manager, plan
    from silo_fakes import movie
    slept = []
    monkeypatch.setattr(playback.time, 'sleep', slept.append)
    store = Store(str(tmp_path))  # as test_api_playback's
    store.update(server_url='https://silo.test', access_token='old', refresh_token='r1',
                 access_expires_at=time.time() + 3600, profile_id='p1')
    mgr, client = manager(store, [
        ('GET', '/api/v2/catalog/items/movie-1', Response(200, movie())),
        ('GET', '/api/v2/playback/capabilities', Response(200, CAPABILITY)),
        ('POST', '/api/v2/playback/start', Response(201, plan()))])
    plain, deletes = client.session.request, []

    def request(method, url, **kwargs):
        if method == 'DELETE':
            deletes.append(kwargs.get('timeout'))
            raise requests.ReadTimeout('Silo did not answer')
        return plain(method, url, **kwargs)
    client.session.request = request
    mgr.ledger = str(tmp_path / 'open_sessions.json')
    mgr.start('movie-1')
    mgr.on_started()
    mgr.on_stopped(10)  # logged, never raised
    assert len(deletes) == 1 and slept == []  # was three tries, 93 s on the service's main loop
    assert json.load(open(mgr.ledger)) == [['inst-1', 's1']]  # the next start ends it


def test_the_banner_keeps_only_programmes_read_within_five_minutes(monkeypatch):
    read = []
    monkeypatch.setattr(banner, '_broadcasts', {})
    monkeypatch.setattr(banner.channels, 'channel_broadcasts', lambda channel: read.append(channel['channelid']) or [])
    for n in range(1, 41):  # browsing forty channels, a minute apart
        banner.broadcasts({'channelid': n}, now=1000 + 60 * n)
    assert sorted(banner._broadcasts) == [36, 37, 38, 39, 40]
    banner.broadcasts({'channelid': 40}, now=1000 + 60 * 41)
    assert read.count(40) == 1  # still kept


# ----- small things: Kodi's volume, the viewer's subtitle colour -----

def test_kodis_volume_is_asked_through_kodi_jsonrpc(monkeypatch):
    from resources.lib.silokodi import theme
    asked = []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: asked.append((method, params)) or {'volume': 64})
    volume = theme.KodiVolume()
    assert volume.get() == 64
    volume.set(32.4)
    assert asked == [('Application.GetProperties', {'properties': ['volume']}),
                     ('Application.SetVolume', {'volume': 32})]


def test_the_viewers_subtitle_colour_is_written_whole_or_not_at_all(monkeypatch, tmp_path):
    import json
    from resources.lib.silokodi import fileio, subtitlebrightness
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))
    assert subtitlebrightness._save('FFFFFFFF')
    saved = tmp_path / subtitlebrightness.SAVED
    assert json.loads(saved.read_text()) == {'colour': 'FFFFFFFF'}

    def power_cut(path, value, mode=None):
        raise OSError('No space left on device')
    monkeypatch.setattr(fileio, 'write_json', power_cut)
    assert not subtitlebrightness._save('FF808080')
    assert subtitlebrightness._saved() == 'FFFFFFFF'  # the old file stands
