# -*- coding: utf-8 -*-
"""Cards' new pictures loaded before the cards change (rows.pictures_to_preload)."""
from resources.lib.silokodi import rows


def test_only_changed_pictures_home_first_in_row_order():
    old = {'silo.home.1.1.art.landscape': 'old-1', 'silo.home.1.2.art.landscape': 'same',
           'silo.home.1.1.label': 'Dead Ringer'}
    new = {'silo.requests.1.1.art.poster': 'request', 'silo.home.2.1.art.poster': 'row-2',
           'silo.home.1.10.art.landscape': 'tenth', 'silo.home.1.2.art.landscape': 'same',
           'silo.home.1.1.art.landscape': 'new-1', 'silo.home.1.1.art.fanart': 'hero only',
           'silo.home.1.1.label': 'Next episode', 'silo.home.1.3.art.still': ''}
    assert rows.pictures_to_preload(old, new) == ['new-1', 'tenth', 'row-2', 'request']


def test_a_picture_shared_by_cards_is_loaded_once_and_the_count_is_capped():
    new = {'silo.home.1.%d.art.landscape' % n: 'pic-%d' % (n % 3) for n in range(1, 7)}
    assert rows.pictures_to_preload({}, new) == ['pic-1', 'pic-2', 'pic-0']
    many = {'silo.home.1.%d.art.poster' % n: 'p%d' % n for n in range(1, 21)}
    assert rows.pictures_to_preload({}, many) == ['p%d' % n for n in range(1, rows.PRELOAD + 1)]


def test_nothing_changed_nothing_to_load():
    same = {'silo.home.1.1.art.landscape': 'a', 'silo.home.1.1.label': 'x'}
    assert rows.pictures_to_preload(same, dict(same)) == []
