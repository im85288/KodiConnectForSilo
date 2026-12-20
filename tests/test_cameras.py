# -*- coding: utf-8 -*-
"""The Cameras page's grid and the doorbell panel's put-back (cameras.py)."""
import pytest

from resources.lib.silokodi import cameras, kodi

GRID = 'http://cams:8098/grid.ts'
FRONT = {'id': 'front-door', 'name': 'Front Door', 'kind': 'doorbell', 'live': 'rtsp://door'}
GARAGE = {'id': 'garage', 'name': 'Garage', 'kind': 'camera', 'live': 'rtsp://garage'}


@pytest.fixture
def cams(monkeypatch):
    props, played, opened, conditions = {}, [], [], {}
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: props.__setitem__(key, value))
    monkeypatch.setattr(kodi, 'clear_property', lambda key: props.pop(key, None))
    monkeypatch.setattr(kodi, 'log', lambda *a, **k: None)
    monkeypatch.setattr(kodi, 'string', lambda number: 'Cameras')
    monkeypatch.setattr(kodi, 'setting', lambda key: 'http://cams:8098' if key == 'cameras_server' else '')

    class Player(object):
        def play(self, address, item=None, windowed=False):
            played.append((address, windowed))

        def stop(self):
            played.append(('stop', False))

    def jsonrpc(method, **params):
        if method == 'Player.Open':
            opened.append(params)
        return None
    monkeypatch.setattr(cameras.xbmc, 'Player', Player)
    monkeypatch.setattr(cameras.xbmc, 'getCondVisibility', lambda c: conditions.get(c, False))
    monkeypatch.setattr(cameras.xbmc, 'executebuiltin', lambda *a: None)
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)

    class Timer(object):  # put-back runs at once
        def __init__(self, delay, function, args=(), kwargs=None):
            self.call = lambda: function(*args, **(kwargs or {}))

        def start(self):
            self.call()
    monkeypatch.setattr(cameras.threading, 'Timer', Timer)

    class Tag(object):
        def setTitle(self, title):
            pass

    class ListItem(object):
        def __init__(self, label='', offscreen=False):
            pass

        def setPath(self, path):
            pass

        def getVideoInfoTag(self):
            return Tag()
    monkeypatch.setattr(cameras.xbmcgui, 'ListItem', ListItem)
    c = cameras.Cameras(monitor=None)
    c.cameras, c.listed_from, c.listed_at = [FRONT, GARAGE], 'http://cams:8098', 1e12
    c.props, c.played, c.opened, c.conditions = props, played, opened, conditions
    return c


def test_age_text_reads_as_the_home_app():
    assert [cameras.age_text(s) for s in (None, 0, 1.5, 42, 180, 7300)] == ['', 'now', 'now', '42s', '3m', '2h']


def test_reopen_item_resumes_a_film_and_retunes_a_channel():
    assert cameras.reopen_item({'movieid': 7, 'file': 'x', 'time': 3725}) == (
        {'movieid': 7}, {'resume': {'hours': 1, 'minutes': 2, 'seconds': 5, 'milliseconds': 0}})
    assert cameras.reopen_item({'channelid': 31, 'file': '', 'time': 900}) == ({'channelid': 31}, {})
    assert cameras.reopen_item({'file': 'http://x/a.ts', 'time': 2}) == ({'file': 'http://x/a.ts'}, {})


def test_grid_plays_windowed_and_goes_live_on_its_picture(cams):
    cams.keep_grid()
    assert cams.played == [(GRID, True)]
    assert not cams.props.get('cam.grid_live')
    cams.av_started(GRID)
    assert cams.props['cam.grid_live'] == '1'
    cams.keep_grid()  # playing: not again
    assert len(cams.played) == 1


def test_grid_left_alone_full_screen_or_with_something_else_playing(cams):
    cams.conditions['Window.IsActive(fullscreenvideo)'] = True
    cams.keep_grid()
    cams.conditions.clear()
    cams.conditions['Player.HasMedia'] = True
    cams.keep_grid()
    assert cams.played == []


def test_grid_that_fails_is_tried_a_few_times_not_at_once(cams, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(cameras.time, 'time', lambda: clock[0])
    for _ in range(cameras.GRID_TRIES):
        cams.keep_grid()
        cams.stopped(failed=True)
        cams.keep_grid()  # straight after: waits
        clock[0] += cameras.GRID_RETRY
    tries = len(cams.played)
    clock[0] += 60
    cams.keep_grid()
    assert tries == cameras.GRID_TRIES and len(cams.played) == tries


def test_a_tile_s_camera_is_not_replaced_by_the_grid_as_it_starts(cams, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(cameras.time, 'time', lambda: clock[0])
    cams.keep_grid()
    cams.av_started(GRID)
    cams.play('garage')  # OK on its tile: the page shows until Kodi goes full screen
    clock[0] += 1
    cams.keep_grid()
    assert cams.played[-1] == ('rtsp://garage', False)
    clock[0] += cameras.STOP_GRACE  # it never started: the grid again
    cams.keep_grid()
    assert cams.played[-1] == (GRID, True) and cams.ours['kind'] == 'grid'


def test_kodis_own_back_from_a_camera_brings_the_grid_back(cams):
    cams.keep_grid()
    cams.av_started(GRID)
    cams.play('garage')
    cams.av_started('rtsp://garage')
    cams.ours['shown'] = True  # it went full screen (watch); Back left it playing behind the page
    cams.conditions['Player.HasMedia'] = True
    cams.keep_grid()
    assert cams.played[-1] == (GRID, True) and cams.ours['kind'] == 'grid'


def test_a_grid_playing_without_its_page_is_stopped(cams, monkeypatch):
    playing = ['']
    monkeypatch.setattr(cameras.xbmc, 'getInfoLabel', lambda label: playing[0])
    cams.keep_grid()  # started on the page, which then went (Back as it connected)
    del cams.played[:]
    cams.stray_grid()
    playing[0] = 'rtsp://garage'  # a camera from the panel: not the grid
    cams.stray_grid()
    assert cams.played == []
    playing[0] = GRID
    cams.stray_grid()
    assert cams.played == [('stop', False)]


def test_the_stop_of_what_a_camera_replaced_is_not_its_own(cams):
    cams.play('garage')
    assert cams.played[-1] == ('rtsp://garage', False) and cams.ours['id'] == 'garage'
    cams.stopped()  # the grid it replaced stopping
    assert cams.ours and cams.ours['id'] == 'garage'
    cams.av_started('rtsp://garage')
    cams.stopped()  # Back: its own
    assert cams.ours is None


def test_doorbell_from_the_panel_puts_back_what_was_playing(cams, monkeypatch):
    monkeypatch.setattr(cams, 'playing_now', lambda: {'file': 'f', 'episodeid': 12, 'time': 600, 'label': 'Ep'})
    cams.door = FRONT
    cams.play('front-door', from_panel=True)
    cams.av_started('rtsp://door')
    cams.stopped()
    assert cams.opened == [{'item': {'episodeid': 12},
                            'options': {'resume': {'hours': 0, 'minutes': 10, 'seconds': 0, 'milliseconds': 0}}}]


def test_something_else_started_over_a_camera_drops_the_put_back(cams, monkeypatch):
    monkeypatch.setattr(cams, 'playing_now', lambda: {'file': 'f', 'movieid': 3, 'time': 60, 'label': 'Film'})
    cams.door = FRONT
    cams.play('front-door', from_panel=True)
    cams.av_started('rtsp://door')
    cams.av_started('plugin://other')  # the user chose something else
    cams.stopped()
    assert cams.opened == [] and cams.ours is None


def test_a_camera_that_is_gone_says_so(cams, monkeypatch):
    notes = []
    monkeypatch.setattr(kodi, 'notify', lambda text, heading='': notes.append(text))
    monkeypatch.setattr(cams, 'refresh_list', lambda force=False: cams.cameras)
    cams.play('shed')
    assert cams.played == [] and notes == ['Cameras']


def test_stills_fetched_at_once_share_a_new_folder(cams, monkeypatch, tmp_path):
    import threading

    class Reply(object):
        headers, content = {'X-Still-Age': '2'}, b'jpeg'
    monkeypatch.setattr(cams, 'get', lambda *a, **k: Reply())
    cams.folder = str(tmp_path / 'silocam')
    results = []
    threads = [threading.Thread(target=lambda c=c: results.append(cams.fetch_still(c))) for c in (FRONT, GARAGE) * 4]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 8 and all(path for path, age in results)


def test_recents_card_takes_the_kept_stills_once(cams, monkeypatch, tmp_path):
    import requests
    asked = []

    class Reply(object):
        headers, content = {'X-Still-Age': '600'}, b'jpeg'

    def get(path, timeout=10, **params):
        asked.append((path, params))
        if path != '/still/front-door.jpg':
            raise requests.HTTPError('503: only in the grid')
        return Reply()
    monkeypatch.setattr(cams, 'get', get)
    cams.folder = str(tmp_path / 'silocam')
    assert cams.kept_stills()
    assert asked == [('/still/front-door.jpg', {'cached': 1}), ('/still/garage.jpg', {'cached': 1})]
    assert cams.props['cam.1.image'].endswith('front-door-1.jpg') and 'cam.2.image' not in cams.props
    assert 'cam.1.age' not in cams.props
    assert not cams.kept_stills() and len(asked) == 2  # one on disk: not asked again


def test_a_last_runs_stills_go_as_the_add_on_starts(tmp_path):
    folder = tmp_path / 'silocam'
    assert cameras.clear_stills(str(folder)) == 0  # no folder yet
    folder.mkdir()
    for name in ('front-door-1.jpg', 'garage-7.jpg', 'rear-3.jpg', 'notes.txt'):
        (folder / name).write_bytes(b'x')
    assert cameras.clear_stills(str(folder)) == 3
    assert [p.name for p in folder.iterdir()] == ['notes.txt']


def test_the_strip_under_the_grid(monkeypatch):
    import time
    monkeypatch.setattr(kodi, 'clock', lambda moment: time.strftime('%H:%M', time.localtime(moment)))
    now = time.mktime((2026, 12, 18, 15, 20, 0, 0, 0, -1))  # a Friday
    recent = {'ring': {'kind': 'ring', 'name': 'Front Door', 'at': now - 2 * 3600},
              'sighting': {'kind': 'person', 'name': 'Rear', 'at': now - 86400},
              'motion': {'kind': 'motion', 'name': 'Garage', 'at': now - 3 * 86400}}
    assert cameras.recent_texts(recent, now) == {'ring': 'Doorbell rang 13:20',
                                                 'sighting': 'Person · Rear · yesterday 15:20',
                                                 'motion': ''}  # older than two days
    recent['ring']['at'] = now - 2 * 86400
    assert cameras.recent_texts(recent, now)['ring'] == 'Doorbell rang Wed 15:20'
    assert cameras.recent_texts({'ring': None}, now) == {'ring': '', 'sighting': '', 'motion': ''}
    assert cameras.recent_texts(None, now)['sighting'] == ''
