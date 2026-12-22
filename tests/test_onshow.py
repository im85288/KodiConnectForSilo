# -*- coding: utf-8 -*-
"""The screensaver waits while a page meant to be left on show is (onshow.py)."""
import pytest

from resources.lib.silokodi import cameras, onshow


@pytest.fixture
def kodi_says(monkeypatch):
    """What Kodi is asked to do, and what it answers (on: a page shows, a key was pressed lately)."""
    import xbmc
    state = {'on': False, 'asked': []}
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda c: c == onshow.ON_SHOW and state['on'])
    monkeypatch.setattr(xbmc, 'executebuiltin', state['asked'].append)
    return state


def test_held_once_while_the_page_shows_and_let_go_after(kodi_says):
    page = onshow.OnShow()
    page.tick()
    kodi_says['asked'].clear()  # the first look lets go of what an ended service left
    kodi_says['on'] = True
    page.tick()
    page.tick()
    assert kodi_says['asked'] == ['InhibitScreensaver(true)']
    kodi_says['on'] = False
    page.tick()
    page.tick()
    assert kodi_says['asked'] == ['InhibitScreensaver(true)', 'InhibitScreensaver(false)']


def test_a_hold_left_by_a_service_that_ended_is_let_go(kodi_says):
    onshow.OnShow().tick()
    assert kodi_says['asked'] == ['InhibitScreensaver(false)']


def test_the_service_ending_lets_go_only_of_its_own_hold(kodi_says):
    page = onshow.OnShow()
    page.release()
    assert kodi_says['asked'] == []
    kodi_says['on'] = True
    page.tick()
    page.release()
    page.release()
    assert kodi_says['asked'] == ['InhibitScreensaver(true)', 'InhibitScreensaver(false)']


def test_both_pages_and_the_limit_are_asked_about():
    assert onshow.ON_SHOW == '[Window.IsVisible(1178) | Window.IsVisible(1185)] + !System.IdleTime(3600)'


def test_the_cameras_page_stays_as_long():
    assert cameras.PAGE_IDLE == onshow.HOLD
