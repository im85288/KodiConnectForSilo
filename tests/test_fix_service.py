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


# ----- the layout's properties -----

class HomeWindow(object):
    """Window(10000), keeping each property set in order."""
    sets = []

    def __init__(self, *args):
        pass

    def setProperty(self, key, value):
        HomeWindow.sets.append((key, value))

    def getProperty(self, key):
        return ''

    def clearProperty(self, key):
        HomeWindow.sets.append((key, None))


def layout_applier(monkeypatch, token):
    HomeWindow.sets = []
    monkeypatch.setattr(service_module.xbmcgui, 'Window', HomeWindow)
    monkeypatch.setattr(kodi, 'get_property', lambda name: token[0] if name == 'library_updated' else '')
    asked = []

    def jsonrpc(method, **params):
        asked.append(params['directory'])
        return {'limits': {'total': 0 if 'inprogress' in params['directory'] else 3}}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    service = bare_service(viewed_pages={'home'}, loading_until={}, native_counts={})
    service.layout = {'silo.pages': 'home,movies',
                      'silo.home.1.title': 'Continue Watching',
                      'silo.home.1.landscape': 'videodb://movies/titles/?xsp=inprogress',
                      'silo.home.2.title': 'Recently Added',
                      'silo.home.2.poster': 'videodb://movies/titles/?xsp=recent',
                      'silo.home.3.poster': 'plugin://x/?mode=widget',
                      'silo.movies.1.poster': 'plugin://x/?mode=movies'}
    return service, asked


def test_a_layout_sets_only_the_values_that_changed(monkeypatch):
    # Every apply set all of the layout's ~1,000 values (each takes Kodi's GUI
    # lock): after every library change, sync and page's first view.
    token = ['7']
    service, asked = layout_applier(monkeypatch, token)
    service.apply_layout()
    first = dict(HomeWindow.sets)
    assert first['silo.home.2.poster'] == 'videodb://movies/titles/?xsp=recent&refresh=7'
    assert first['silo.home.1.landscape'] == '' and first['silo.movies.1.poster'] == ''
    assert first['silo.home.loading'] == '1'
    HomeWindow.sets = []
    service.apply_layout()  # nothing changed: only the page's loading flag
    assert HomeWindow.sets == [('silo.home.loading', '1')]
    HomeWindow.sets = []
    token[0] = '8'  # the library was written: the viewed page's row paths change
    service.apply_layout()
    assert sorted(HomeWindow.sets) == [('silo.home.2.poster', 'videodb://movies/titles/?xsp=recent&refresh=8'),
                                       ('silo.home.3.poster', 'plugin://x/?mode=widget&refresh=8'),
                                       ('silo.home.loading', '1')]
    HomeWindow.sets = []
    service.viewed_pages.add('movies')  # a page's first view: its rows only
    service.apply_layout('movies')
    assert HomeWindow.sets == [('silo.movies.1.poster', 'plugin://x/?mode=movies&refresh=8'),
                               ('silo.movies.loading', '1')]


def test_a_retitled_row_is_known_to_the_layout(monkeypatch):
    service, asked = layout_applier(monkeypatch, ['7'])
    service.apply_layout()
    service.show_layout({'silo.home.2.title': 'New on Silo'})  # the rows' publish (_publish_home_cards)
    service.layout['silo.home.2.title'] = 'Recently Added'  # the next sync's layout has Silo's title again
    HomeWindow.sets = []
    service.apply_layout()
    assert ('silo.home.2.title', 'Recently Added') in HomeWindow.sets


def test_kodi_rows_are_asked_once_per_library_change_and_not_kept_after(monkeypatch):
    # The answers were kept under (path, token) for ever: a few more after
    # every library change, for as long as Kodi ran.
    token = ['7']
    service, asked = layout_applier(monkeypatch, token)
    service.apply_layout()
    service.apply_layout()
    assert len(asked) == 2  # each path once
    for stamp in range(8, 20):
        token[0] = str(stamp)
        service.apply_layout()
    assert len(asked) == 2 * 13  # again after each change
    assert sorted(service.native_counts) == ['videodb://movies/titles/?xsp=inprogress',
                                             'videodb://movies/titles/?xsp=recent']


# ----- the relay's artwork refreshes -----

def test_an_items_art_lock_goes_once_its_refreshes_are_done():
    # One lock per item ever refreshed was kept for as long as Kodi ran.
    service = bare_service(art_locks={}, art_locks_lock=threading.Lock())
    inside, release, ran = threading.Event(), threading.Event(), []

    def slow_refresh(content_id):
        ran.append(content_id)
        inside.set()
        release.wait(2)
    service._refresh_art = slow_refresh
    threads = [threading.Thread(target=service.refresh_art, args=('series-1',)) for _ in range(3)]
    for thread in threads:
        thread.start()
    assert inside.wait(2)
    time.sleep(0.05)  # the other two wait for the first's refresh
    assert service.art_locks['series-1'][1] == 3
    release.set()
    for thread in threads:
        thread.join(2)
    assert ran == ['series-1'] * 3 and service.art_locks == {}

    def broken(content_id):
        raise ValueError('Silo down')
    service._refresh_art = broken
    try:
        service.refresh_art('series-2')
    except ValueError:
        pass
    assert service.art_locks == {}  # gone after a failure too


def test_art_attempts_older_than_the_retry_wait_are_dropped(monkeypatch):
    service = bare_service(art_attempts={}, art_turned_away=set(), art_retry={},
                           home_cards_due=0, cards_published=0)
    clock = [100000.0]
    monkeypatch.setattr(service_module.time, 'time', lambda: clock[0])
    for n in range(50):
        service._refresh_art('row:episode-%d' % n)  # a row card's picture: no Silo call
    assert len(service.art_attempts) == 50
    clock[0] += service_module.ART_RETRY / 2
    service._refresh_art('row:episode-50')
    assert len(service.art_attempts) == 51  # all still within the hour
    clock[0] += service_module.ART_RETRY / 2 + 1
    service._refresh_art('row:episode-0')  # retried: a fresh hour
    assert sorted(service.art_attempts) == ['row:episode-0', 'row:episode-50']


# ----- saving the published cards -----

def cards_service(monkeypatch, folder):
    HomeWindow.sets = []
    monkeypatch.setattr(service_module.xbmcgui, 'Window', HomeWindow)
    monkeypatch.setattr(kodi, 'log', lambda message: None)
    saved = []
    service = bare_service(
        db=type('Db', (), {'set_meta': lambda self, key, value: saved.append((key, dict(value)))})(),
        home_cards={}, cards_lock=threading.Lock(), discover_rows={}, kept_rows={}, cards_published=0,
        priority_cards=False, row_titles={}, layout={'silo.home.1.title': 'Continue Watching'},
        page_sources={'home': [('row1', None)], 'requests': [], 'movies': [], 'series': []})
    service.row_cards = [{'type': 'movie', 'label': 'Heat'}]
    service.page_cards = lambda page, row_id, library_id, keep=False, reused=None: list(service.row_cards)
    service.row_folder = lambda create=True: str(folder)
    return service, saved


def test_the_cards_are_saved_only_when_they_changed(monkeypatch, tmp_path):
    # About a megabyte written to the database on every publish, most of
    # which changed nothing.
    service, saved = cards_service(monkeypatch, tmp_path)
    service.publish_home_cards()
    assert len(saved) == 1 and saved[0][1]['silo.home.1.1.label'] == 'Heat'
    service.publish_home_cards()
    assert len(saved) == 1  # nothing changed
    service.row_cards = [{'type': 'movie', 'label': 'Ronin'}]
    service.publish_home_cards()
    assert len(saved) == 2 and saved[1][1]['silo.home.1.1.label'] == 'Ronin'


def test_the_tv_pages_new_rows_are_saved_with_the_next_publish(monkeypatch, tmp_path):
    service, saved = cards_service(monkeypatch, tmp_path)
    service.publish_home_cards()
    with service.cards_lock:  # as publish_tv_cards leaves it
        service.home_cards['silo.tv.1.1.label'] = 'Sky Sports News'
        service.cards_unsaved = True
    service.publish_home_cards()
    assert len(saved) == 2 and saved[1][1]['silo.tv.1.1.label'] == 'Sky Sports News'
    service.publish_home_cards()
    assert len(saved) == 2


def test_a_tv_publish_that_changed_something_marks_the_cards_unsaved(monkeypatch, tmp_path):
    from resources.lib.silokodi import iplayer, tvrows
    service, saved = cards_service(monkeypatch, tmp_path)
    on_now = [{'label': 'Sky Sports News'}]
    monkeypatch.setattr(tvrows, 'load_reminders', lambda: {})
    monkeypatch.setattr(tvrows, 'gather', lambda teams, reminded: {tvrows.ROWS[0][0]: list(on_now)})
    monkeypatch.setattr(tvrows, 'fill_reminders', lambda cards: None)
    monkeypatch.setattr(tvrows, 'saved_titles', lambda: {})
    monkeypatch.setattr(iplayer, 'rows', lambda teams, mentions: {})
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    monkeypatch.setattr(kodi, 'log_warning', lambda message: warned(message))
    service.publish_sport_flag = lambda: None
    service.publish_tv_cards()
    assert service.cards_unsaved
    service.cards_unsaved = False
    service.publish_tv_cards()  # the same rows
    assert not service.cards_unsaved


def warned(message):
    raise AssertionError(message)
