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


# ----- the worker -----

def test_the_worker_goes_on_after_a_failing_handler_or_refresh(monkeypatch):
    # A failure in the handlers or the art and library refresh after a task
    # ended the worker's thread: every later task waited, unseen, until Kodi
    # restarted.
    logged = []
    monkeypatch.setattr(kodi, 'log_error', logged.append)
    monkeypatch.setattr(kodi, 'log', lambda message: None)
    service = bare_service(monitor=type('Monitor', (), {'abortRequested': lambda self: False})())
    service.syncer = type('Syncer', (), {'art_changed': set(), 'changed': False})()
    ran = []

    def forget_textures(urls):
        service.tasks.put((2, 10 ** 7, None))  # then stop
        return 1 / 0
    monkeypatch.setattr(kodi, 'forget_textures', forget_textures)

    def do(task):
        ran.append(task)
        if task == 'progress':
            raise ValueError('bad answer')
        if task == 'recheck':  # the last: its new pictures are dropped from Kodi's cache
            service.syncer.art_changed = {'http://127.0.0.1/art/a/poster'}

    def sync_failed(task, error):
        raise IOError('database locked')
    service.do, service.sync_failed = do, sync_failed
    for task in ('progress', 'homecards', 'recheck'):
        service.enqueue(task)
    service.work()
    assert sorted(ran) == ['homecards', 'progress', 'recheck']  # all three ran
    assert len([line for line in logged if line.startswith('Worker:')]) == 2
    assert any('database locked' in line for line in logged)
    assert any('ZeroDivisionError' in line for line in logged)


def test_the_worker_stops_after_a_failure_once_kodi_is_stopping(monkeypatch):
    monkeypatch.setattr(kodi, 'log_error', lambda message: None)
    stopping = []
    service = bare_service(monitor=type('Monitor', (), {'abortRequested': lambda self: bool(stopping)})())
    service.syncer = type('Syncer', (), {'art_changed': set(), 'changed': False})()

    def do(task):
        stopping.append(True)
        raise ValueError('bad answer')

    def sync_failed(task, error):
        raise IOError('database locked')
    service.do, service.sync_failed = do, sync_failed
    service.enqueue('progress')
    service.enqueue('recheck')
    service.work()  # returns: Kodi is stopping
    assert service.tasks.qsize() == 1


def test_forgetting_textures_takes_a_copy_of_a_set_still_growing(monkeypatch):
    # The rows' publish (series_art) adds to the set the worker passes here.
    urls = {'http://127.0.0.1/art/a/poster', 'http://127.0.0.1/art/b/poster'}

    def jsonrpc(method, **params):
        urls.add('http://127.0.0.1/art/%d/fanart' % len(urls))
        return {'textures': [{'textureid': 1}]} if method == 'Textures.GetTextures' else None
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    assert kodi.forget_textures(urls) == 2
