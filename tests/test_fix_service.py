# -*- coding: utf-8 -*-
"""The service's main loop and worker doing only what's needed: one publish
of the cards per layout, the TV page's rows and the guide's restart row only
while they show, state kept from growing, and a worker that survives an error."""
import queue
import threading
import time

from resources.lib.silokodi import kodi
from resources.lib.silokodi import service as service_module


def bare_service(**attrs):
    service = service_module.Service.__new__(service_module.Service)
    service.tasks = queue.PriorityQueue()
    service.task_number = iter(range(10 ** 6))
    service.queued, service.queued_lock = set(), threading.Lock()
    service.__dict__.update(attrs)
    return service


class Recorder(object):
    """A stand-in for anything: each call is kept as (name, args)."""

    def __init__(self, **answers):
        self.calls = []
        self.answers = answers

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args))
            return self.answers.get(name)
        return call


# ----- the layout's cards: one publish -----

def layout_service(monkeypatch):
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    published = []
    service = bare_service(
        store=type('Store', (), {'signed_in': True})(), playing=lambda: False,
        client=Recorder(get={'sections': []}), syncer=Recorder(libraries=[]), db=Recorder(),
        home_cards_due=0, cards_published=0, deferred=[], progress_dialog=None)
    service.request_rows = lambda: None
    service.apply_layout = lambda page=None: None
    service.publish_avatar = lambda: None
    service.publish_home_cards = lambda: published.append(time.time())
    return service, published


def test_the_layout_task_publishes_its_cards_once(monkeypatch):
    # The layout's own publish, then another one queued by the main loop 8 s
    # later: every row asked of Silo twice after each start or profile switch.
    service, published = layout_service(monkeypatch)
    service.do('layout')
    assert len(published) == 1
    assert service.home_cards_due == 0  # nothing left for the main loop to queue


def test_a_sync_publishes_the_cards_once_it_is_done(monkeypatch):
    service, published = layout_service(monkeypatch)
    layouts = []
    service.publish_layout_safely = lambda: layouts.append(service.home_cards_due)
    service.db = Recorder(meta=True)
    service.publish_library_facts = lambda: None
    monkeypatch.setattr(kodi, 'setting_bool', lambda key: False)
    service.run_sync()
    assert layouts == [0, 0]  # before and after the sync: neither asks for the cards
    assert service.home_cards_due  # the sync's own ask, once
    assert published == []  # the worker publishes them when the main loop queues it
