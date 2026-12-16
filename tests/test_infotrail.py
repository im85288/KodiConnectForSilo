# -*- coding: utf-8 -*-
"""Back along the info pages a title was picked on (infotrail)."""
import json

from resources.lib.silokodi import infotrail, kodi

A = {'mode': 'info', 'type': 'tvshow', 'dbid': '268'}
B = {'mode': 'info', 'type': 'tvshow', 'dbid': '300'}


def test_the_skins_note_of_where_a_title_was_picked():
    assert infotrail.picked('tok|63|4') == {'token': 'tok', 'control': '63', 'item': 3}
    assert infotrail.picked('tok|309|') == {'token': 'tok', 'control': '309', 'item': None}  # a button
    assert infotrail.picked('tok|person|1') == {'token': 'tok', 'control': 'person', 'item': 0}
    assert infotrail.picked('') is None and infotrail.picked('|63|1') is None and infotrail.picked('tok|x|1') is None


def test_a_title_picked_on_the_page_shown_adds_that_page():
    came_from = {'token': 't1', 'control': '63', 'item': 3}
    trail = infotrail.next_trail([], {'open': A, 'token': 't1'}, came_from, 'fresh')
    assert trail == [{'open': A, 'control': '63', 'item': 3}]


def test_a_note_from_another_page_or_none_starts_afresh():
    old = [{'open': A, 'control': '63', 'item': 0}]
    stale = {'token': 'old', 'control': '63', 'item': 0}
    assert infotrail.next_trail(old, {'open': B, 'token': 't2'}, stale, 'fresh') == []
    assert infotrail.next_trail(old, {'open': B, 'token': 't2'}, None, 'fresh') == []


def test_the_same_page_again_and_back_keep_the_trail():
    old = [{'open': A, 'control': '63', 'item': 0}]
    assert infotrail.next_trail(old, {'open': B, 'token': 't2'}, None, 'keep') == old
    assert infotrail.next_trail(old, {'open': B, 'token': 't2'}, None, 'back') == old


def test_the_trail_keeps_the_last_ten_pages():
    trail = [{'open': {'mode': 'info', 'type': 'movie', 'dbid': str(n)}, 'control': '63', 'item': 0}
             for n in range(infotrail.MAX_TRAIL)]
    longer = infotrail.next_trail(trail, {'open': A, 'token': 't'}, {'token': 't', 'control': '66', 'item': 1}, 'fresh')
    assert len(longer) == infotrail.MAX_TRAIL and longer[-1]['open'] == A and longer[0]['open']['dbid'] == '1'


def test_back_takes_the_last_page_off_with_what_to_focus(monkeypatch):
    props = {'info_trail': json.dumps([{'open': A, 'control': '63', 'item': 2},
                                       {'open': B, 'control': 'person', 'item': 5, 'person': {'id': 'p1'}}])}
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(kodi, 'set_property', props.__setitem__)
    assert infotrail.back() == (B, {'control': 'person', 'item': 5, 'person': {'id': 'p1'}})
    assert infotrail.back() == (A, {'control': '63', 'item': 2})
    assert infotrail.back() is None


def test_the_plugins_focus_parameter():
    from resources.lib.silokodi.plugin import focus_param
    assert focus_param('71|3') == {'control': '71', 'item': 2}
    assert focus_param('351|') == {'control': '351', 'item': None}
    assert focus_param('') is None and focus_param(None) is None and focus_param('x|1') is None


def test_a_page_reopened_along_the_trail_asks_the_service_for_its_card(monkeypatch):
    """The page's token goes as page: ask_service sends its own key as token."""
    from resources.lib.silokodi import commands, serviceclient
    props, asked, ran = {}, [], []
    home = {'silo.trail.from': ''}

    class Home(object):
        def __init__(self, window_id):
            pass

        def getProperty(self, key):
            return home.get(key, '')

        def clearProperty(self, key):
            home.pop(key, None)

    class Item(object):
        def setProperty(self, key, value):
            props['item.' + key] = value
    monkeypatch.setattr(infotrail.xbmcgui, 'Window', Home)
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(serviceclient, 'ask_service', lambda path, timeout=75, **query: asked.append((path, query)))
    infotrail.shown(Item(), A, how='back', restore={'control': '63', 'item': 2})
    path, query = asked[0]
    assert path == 'command/info_restore' and 'token' not in query
    assert query['page'] == props['item.silo.page_token'] and json.loads(query['restore']) == {'control': '63', 'item': 2}
    monkeypatch.setattr(kodi, 'background', lambda name, target, *args: ran.append(args))
    commands.info_restore(None, dict(query, token='relay-key'))
    assert ran == [(query['page'], {'control': '63', 'item': 2})]
