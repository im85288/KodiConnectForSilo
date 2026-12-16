# -*- coding: utf-8 -*-
"""Menu or long OK on Skyline's list pages (Browse, Search, Collection, a
person's titles): context.list_menu."""
import pytest
import xbmc

from resources.lib.silokodi import context, options


@pytest.fixture
def page(monkeypatch):
    state = {'focused': '5301', 'items': 1, 'labels': {}, 'ran': [], 'silo': None, 'request': None}

    def label(name):
        if name == 'System.CurrentControlId':
            return state['focused']
        return state['labels'].get(name.split('.ListItem.')[-1], '')

    def visible(condition):
        if condition.endswith('.NumItems,0)'):
            return state['items'] > 0
        return False
    monkeypatch.setattr(xbmc, 'getInfoLabel', label)
    monkeypatch.setattr(xbmc, 'getCondVisibility', visible)
    monkeypatch.setattr(xbmc, 'executebuiltin', state['ran'].append)

    def open_silo(kind, dbid, watched, dismissable, playable=False, more=False):
        state['silo'] = (kind, dbid, watched, dismissable, playable, more)
        return True
    monkeypatch.setattr(options, 'open_silo', open_silo)
    monkeypatch.setattr(options, 'open_request', lambda card: state.update(request=card) or True)
    return state


def test_a_library_title_gets_silos_panel_with_kodis_menu_under_more(page):
    page['labels'].update({'DBType': 'tvshow', 'DBID': '268'})
    context.list_menu()
    assert page['silo'] == ('tvshow', '268', False, False, False, True)
    assert page['ran'] == []


def test_a_title_silo_hasnt_got_offers_request_and_details(page):
    page['labels'].update({'Property(silo.request.tmdb)': '123', 'Property(silo.request.type)': 'series',
                           'Label': 'Andor'})
    context.list_menu()
    assert page['request']['tmdb'] == '123' and page['request']['type'] == 'series'
    assert page['silo'] is None


def test_anything_else_gets_kodis_own_menu(page):
    page['labels'].update({'DBType': 'set', 'DBID': '4'})  # a box set
    context.list_menu()
    assert page['ran'] == ['Action(ContextMenu)'] and page['silo'] is None


def test_a_button_rather_than_a_list_gets_kodis_own_menu(page):
    page['items'] = 0
    context.list_menu()
    assert page['ran'] == ['Action(ContextMenu)']


def test_a_watched_film_says_so(page):
    page['labels'].update({'DBType': 'movie', 'DBID': '7'})
    import xbmc as kodi_gui
    shown = kodi_gui.getCondVisibility
    kodi_gui.getCondVisibility = lambda condition: True if 'PlayCount' in condition else shown(condition)
    try:
        context.list_menu()
    finally:
        kodi_gui.getCondVisibility = shown
    assert page['silo'][:3] == ('movie', '7', True)
