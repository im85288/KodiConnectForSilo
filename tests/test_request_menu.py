# -*- coding: utf-8 -*-
"""Menu or long OK on a title not in the library (Home's Requests rows, the
Requests browse page, a request's info page): Request and Details in the
side panel; and that info page's cast, by TMDB id."""
import json

import pytest
import xbmc
import xbmcgui
import xbmcplugin

from resources.lib.silokodi import context, kodi, options, plugin


@pytest.fixture
def card(monkeypatch):
    labels = {'ListItem.Property(home.request.tmdb)': '414906', 'ListItem.Property(home.request.type)': 'movie',
              'ListItem.Property(home.card.title)': 'Clayface', 'ListItem.Property(home.card.sub)': 'MOVIE · 2026',
              'ListItem.Property(home.plot)': 'A plot.', 'ListItem.Property(home.art.fanart)': 'http://pic'}
    ran, props = [], {}
    monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: labels.get(label, ''))
    monkeypatch.setattr(xbmc, 'executebuiltin', ran.append)
    monkeypatch.setattr(kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(kodi, 'string', lambda number: str(number))
    monkeypatch.setattr(options, 'home_tint', lambda: '')
    return {'labels': labels, 'ran': ran, 'props': props}


def keys(props):
    return [props['opt.%d.key' % n] for n in range(1, options.SLOTS + 1) if props['opt.%d.key' % n]]


def test_a_request_card_opens_request_and_details(card):
    context.home_menu(True)
    assert keys(card['props']) == ['request', 'request_details']
    assert card['props']['opt.title'] == 'Clayface' and card['props']['opt.style'] == 'home'
    assert card['props']['opt.picture'] == 'http://pic'  # Requests rows carry only a backdrop
    assert json.loads(card['props']['opt.target'])['tmdb'] == '414906'
    assert card['ran'] == ['ActivateWindow(1181)']


def test_one_in_silo_or_already_asked_for_only_has_details(card):
    card['labels']['ListItem.Property(home.request.library)'] = '1'
    context.home_menu(True)
    assert keys(card['props']) == ['request_details']
    card['labels'].pop('ListItem.Property(home.request.library)')
    card['labels']['ListItem.Property(home.request.state)'] = 'Queued'
    context.home_menu(True)
    assert keys(card['props']) == ['request_details']
    card['labels'].pop('ListItem.Property(home.request.state)')
    card['labels']['ListItem.Property(silo.request.requestable)'] = 'false'
    context.home_menu(True)
    assert keys(card['props']) == ['request_details']


def test_the_choices_run_the_plugins_request_and_info_page(card):
    context.home_menu(True)
    del card['ran'][:]
    options.run(1)
    options.run(2)
    assert card['ran'][1::2] == [
        'RunPlugin(plugin://plugin.video.kodiconnectforsilo/?mode=request&type=movie&tmdb=414906)',
        'RunPlugin(plugin://plugin.video.kodiconnectforsilo/?mode=request_info&type=movie&tmdb=414906)']


def test_the_request_info_page_gets_the_panel_too(card):
    for key in list(card['labels']):
        card['labels'][key.replace('home.request.', 'silo.request.')] = card['labels'].pop(key)
    card['labels']['ListItem.Label'] = 'Clayface'
    context.info_menu()
    assert keys(card['props']) == ['request', 'request_details'] and card['props']['opt.title'] == 'Clayface'


def test_a_library_card_is_not_a_request(card):
    card['labels']['ListItem.DBID'] = '12'
    assert context.request_menu() is False


def test_a_request_titles_cast_comes_from_silo_by_tmdb(monkeypatch):
    added = []
    monkeypatch.setattr(plugin, 'ask_service', lambda command, **kw: {
        'cast': [{'name': 'Tom Rhys Harries', 'role': 'Matt Hagen', 'thumbnail': 'http://face'}]}
        if (command, kw.get('type'), kw.get('tmdb')) == ('command/request_detail', 'movie', '414906') else {})
    class ListItem(object):
        def __init__(self, label, label2, offscreen=False):
            self.names = (label, label2)

        def setArt(self, art):
            self.art = art

        def setProperty(self, key, value):
            self.props = dict(getattr(self, 'props', {}), **{key: value})
    monkeypatch.setattr(xbmcgui, 'ListItem', ListItem)
    monkeypatch.setattr(xbmcplugin, 'addDirectoryItem', lambda handle, url, item, isFolder: added.append(item))
    monkeypatch.setattr(xbmcplugin, 'endOfDirectory', lambda *args, **kwargs: None)
    # Kodi's info page gives a title it was handed (not the library's) type movie, id 0.
    plugin.cast('plugin://x/', 1, 'movie', '0', 'movie', '414906')
    assert [(item.names, item.art['thumb']) for item in added] == [(('Tom Rhys Harries', 'Matt Hagen'), 'http://face')]
    # The properties a Silo-style skin's card reads, as the info page's file has them.
    assert added[0].props == {'silo.role': 'Matt Hagen', 'silo.thumb': 'http://face'}
