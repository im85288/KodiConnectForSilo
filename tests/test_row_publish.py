# -*- coding: utf-8 -*-
"""Publishing Home's and Requests' rows: Discover's rows are kept a while, and
publishes are spaced out."""
import time

from resources.lib.silokodi import service as service_module
from resources.lib.silokodi.service import Service, discover_row


def test_only_discovers_rows_are_kept():
    assert discover_row('requests', 'trending')
    assert discover_row('requests', 'brands:studios')
    assert not discover_row('requests', 'mine:active')
    assert not discover_row('requests', 'search:dune')
    assert not discover_row('requests', 'similar:movie:438631')
    assert not discover_row('home', 'continue_watching')


def soon(published, due=0):
    service = Service.__new__(Service)
    service.home_cards_due, service.cards_published = due, published
    service.home_cards_soon()
    return service.home_cards_due


def test_a_publish_waits_the_gap_after_the_last():
    now = time.time()
    assert soon(now) >= now + service_module.CARDS_GAP - 0.1


def test_a_publish_long_after_the_last_is_in_two_seconds():
    now = time.time()
    assert now + 1.9 <= soon(now - 600) <= now + 2.1


def test_a_due_publish_is_left_as_it_is():
    assert soon(time.time(), due=123) == 123
