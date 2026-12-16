"""Times as Kodi's region shows them, and time left worded one way."""
import time

import xbmc

from resources.lib.silokodi import kodi, mapping, skinoptions


def test_clock_follows_kodis_region(monkeypatch):
    moment = time.struct_time((2026, 12, 16, 21, 5, 0, 2, 350, 0))
    morning = time.struct_time((2026, 12, 16, 9, 5, 0, 2, 350, 0))
    monkeypatch.setattr(xbmc, 'getRegion', lambda what: '%H:%M:%S', raising=False)
    assert kodi.clock(moment) == '21:05' and kodi.clock(morning) == '09:05'
    # A 12-hour region: Kodi's own clock has no leading zero.
    monkeypatch.setattr(xbmc, 'getRegion', lambda what: '%I:%M:%S %p', raising=False)
    assert kodi.clock(moment) == '9:05 PM' and kodi.clock(morning) == '9:05 AM'
    # A datetime too (the TV page's cards).
    import datetime
    assert kodi.clock(datetime.datetime(2026, 12, 16, 12, 30)) == '12:30 PM'


def test_clock_without_a_region(monkeypatch):
    monkeypatch.delattr(xbmc, 'getRegion', raising=False)
    assert kodi.clock(time.struct_time((2026, 12, 16, 21, 5, 0, 2, 350, 0))) == '21:05'


def test_time_left_one_way():
    assert mapping.seconds_left(35 * 60) == '35 min left'
    assert mapping.seconds_left(150 * 60) == '2 h 30 min left'
    assert mapping.seconds_left(120 * 60) == '2 h left'
    assert mapping.seconds_left(20) == '1 min left'
    assert mapping.seconds_left(0) == '' and mapping.seconds_left(None) == ''
    resume = {'position': 600, 'total': 600 + 65 * 60}
    assert mapping.time_left(resume) == '1 h 5 min left'
    assert mapping.time_left(resume, short=True) == '1h 5m'  # a Resume button's


def test_rating_order_puts_hidden_sources_last(monkeypatch):
    hidden = {'Skin.HasSetting(SkylineHideImdb)'}
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda condition: condition in hidden)
    assert skinoptions.rating_order() == ('themoviedb', 'rottentomatoes', 'imdb')
    hidden.clear()
    assert skinoptions.rating_order() == mapping.RATING_ORDER
