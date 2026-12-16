# -*- coding: utf-8 -*-
"""Info on Skyline's Home, Movies, Series and list pages: Silo's info page
(context.focused_title, plugin mode=listinfo)."""
import pytest
import xbmc

from resources.lib.silokodi import plugin


@pytest.fixture
def page(monkeypatch):
    state = {'focused': '5301', 'items': 1, 'labels': {}, 'ran': [], 'opened': None}

    def label(name):
        if name == 'System.CurrentControlId':
            return state['focused']
        return state['labels'].get(name.split('.ListItem.')[-1], '')

    def visible(condition):
        if condition == 'Window.IsVisible(movieinformation)':
            return state.get('info_page', False)
        return condition.endswith('.NumItems,0)') and state['items'] > 0
    monkeypatch.setattr(xbmc, 'getInfoLabel', label)
    monkeypatch.setattr(xbmc, 'getCondVisibility', visible)
    monkeypatch.setattr(xbmc, 'executebuiltin', state['ran'].append)
    monkeypatch.setattr(plugin, 'info', lambda kind, dbid: state.update(opened=('info', kind, dbid)))
    monkeypatch.setattr(plugin, 'request_info', lambda base, kind, tmdb: state.update(opened=('request', kind, tmdb)))
    return state


def run(page):
    plugin.run(['plugin://plugin.video.kodiconnectforsilo/', '-1', '?mode=listinfo'])
    return page['opened']


def test_a_library_title_in_a_list_opens_silos_page(page):
    page['labels'].update({'DBType': 'movie', 'DBID': '14'})
    assert run(page) == ('info', 'movie', '14') and page['ran'] == []


def test_a_card_skyline_publishes_uses_its_own_type_and_id(page):
    page['labels'].update({'Property(home.type)': 'tvshow', 'Property(home.dbid)': '268', 'DBType': 'video'})
    assert run(page) == ('info', 'tvshow', '268')


def test_a_box_set_opens_its_page(page):
    page['labels'].update({'DBType': 'set', 'DBID': '1'})
    assert run(page) == ('info', 'set', '1')


def test_a_title_silo_hasnt_got_opens_its_request_page(page):
    page['labels'].update({'Property(home.request.tmdb)': '123', 'Property(home.request.type)': 'tv'})
    assert run(page) == ('request', 'tv', '123')


def test_anything_else_keeps_kodis_info(page):
    page['labels'].update({'DBType': 'channel', 'DBID': '5'})
    assert run(page) is None and page['ran'] == ['Action(Info)']
    page['ran'][:] = []
    page['items'] = 0  # a button
    assert run(page) is None and page['ran'] == ['Action(Info)']


def test_over_an_info_page_it_does_what_ok_does(page):
    """A person's titles sit over an info page: OK closes both and notes the trail."""
    page['labels'].update({'DBType': 'movie', 'DBID': '14'})
    page['info_page'] = True
    assert run(page) is None and page['ran'] == ['Action(Select)']


def test_tv_cards_and_the_more_requests_card_keep_kodis_info(page):
    page['labels'].update({'Property(home.type)': 'movie', 'Property(home.dbid)': '14',
                           'Property(home.tv.play)': 'plugin://plugin.video.kodiconnectforsilo/?mode=iplayer&x=1'})
    assert run(page) is None and page['ran'] == ['Action(Info)']
    page['ran'][:] = []
    page['labels'] = {'Property(home.request.more)': '1'}
    assert run(page) is None and page['ran'] == ['Action(Info)']
