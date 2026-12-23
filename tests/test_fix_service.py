# -*- coding: utf-8 -*-
"""The service's main loop and worker doing only what's needed: one publish
of the cards per layout, the TV page's rows and the guide's restart row only
while they show, state kept from growing, and a worker that survives an error."""
import queue
import sqlite3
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


def test_the_worker_stops_quietly_when_the_stop_cuts_a_task_short(monkeypatch):
    # An add-on update stopped the service mid-sync: 2 s later its database
    # was closed under the sync, which logged "Task sync crashed", then a
    # traceback as the failed-sync count read the closed database too.
    errors, lines, failed, stopping = [], [], [], []
    monkeypatch.setattr(kodi, 'log_error', errors.append)
    monkeypatch.setattr(kodi, 'log_warning', errors.append)
    monkeypatch.setattr(kodi, 'log', lines.append)
    service = bare_service(monitor=type('Monitor', (), {'abortRequested': lambda self: bool(stopping)})())
    service.syncer = type('Syncer', (), {'art_changed': set(), 'changed': False})()

    def do(task):
        stopping.append(True)
        raise sqlite3.ProgrammingError('Cannot operate on a closed database.')
    service.do, service.sync_failed = do, lambda task, error: failed.append(task)
    service.enqueue('sync')
    service.enqueue('recheck')
    service.work()  # returns: Kodi is stopping
    assert service.tasks.qsize() == 1  # the next task is left
    assert errors == [] and failed == []  # not a crash, nor a failed sync
    assert lines == ['Task sync ended by the service stopping: Cannot operate on a closed database.']


def test_a_failure_while_kodi_runs_on_is_still_a_failed_sync(monkeypatch):
    errors, failed = [], []
    monkeypatch.setattr(kodi, 'log_error', errors.append)
    monkeypatch.setattr(kodi, 'log', lambda message: None)
    service = bare_service(monitor=type('Monitor', (), {'abortRequested': lambda self: False})())
    service.syncer = type('Syncer', (), {'art_changed': set(), 'changed': False})()

    def do(task):
        if task == 'sync':
            raise ValueError('bad answer')
        service.tasks.put((2, 10 ** 7, None))  # then stop
    service.do, service.sync_failed = do, lambda task, error: failed.append((task, str(error)))
    service.enqueue('sync')
    service.enqueue('recheck')
    service.work()
    assert errors == ['Task sync crashed: bad answer'] and failed == [('sync', 'bad answer')]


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


# ----- Live TV's screens -----

class Clock(object):
    """service.py's time: time() as set."""

    def __init__(self, now=1000000.0):
        self.now = now

    def time(self):
        return self.now


def live_tv_service(monkeypatch, **screen):
    """A service on its own clock with Kodi's screen as given (tv: the TV page
    shows, live: Live TV plays, guide: the guide is open), whose background
    jobs run at once."""
    from resources.lib.silokodi import tvrows
    screen = dict({'tv': False, 'live': False, 'guide': False, 'playing': False}, **screen)
    props = {}
    clock = Clock()
    monkeypatch.setattr(service_module, 'time', clock)
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: props.__setitem__(key, value))
    monkeypatch.setattr(kodi, 'background', lambda name, target, *args: target(*args))
    conditions = {tvrows.TV_PAGE_SHOWN: 'tv', 'VideoPlayer.Content(LiveTV)': 'live',
                  'Window.IsActive(tvguide)': 'guide'}
    monkeypatch.setattr(service_module.xbmc, 'getCondVisibility',
                        lambda condition: condition == 'PVR.HasTVChannels' or screen.get(conditions.get(condition)))
    built = []

    def publish_tv_cards():
        built.append(clock.now)
        service.tv_publishing = False
    service = bare_service(playing=lambda: screen['playing'] or screen['live'])
    service.publish_tv_cards = publish_tv_cards
    service.publish_playlist_facts = lambda: setattr(service, 'playlist_reading', False)
    return service, screen, props, clock, built


def seconds(service, clock, count, start=1):
    for tick in range(start, start + count):
        clock.now += 1
        service.tick_tv_rows(tick)


def test_the_tv_pages_rows_are_built_only_while_it_shows(monkeypatch):
    # Built every 5 minutes all day, films included: each time the guide read
    # and the iPlayer add-on run, for rows only the TV page shows.
    service, screen, props, clock, built = live_tv_service(monkeypatch)
    seconds(service, clock, 1000)
    assert built == []  # Home, the guide, a film: none
    screen['tv'] = True  # the TV page opens: its rows at once
    seconds(service, clock, 1)
    assert len(built) == 1
    seconds(service, clock, service_module.TV_REFRESH - 1)
    assert len(built) == 1
    seconds(service, clock, 1)
    assert len(built) == 2  # each TV_REFRESH while it shows
    screen['tv'] = False
    seconds(service, clock, 30)
    screen['tv'] = True  # back within TV_OPEN_FRESH: they're fresh enough
    seconds(service, clock, 1)
    assert len(built) == 2
    screen['tv'] = False
    seconds(service, clock, service_module.TV_OPEN_FRESH)
    screen['tv'] = True
    seconds(service, clock, 1)
    assert len(built) == 3


def test_the_tv_pages_rows_wait_while_a_film_plays_but_not_live_tv(monkeypatch):
    service, screen, props, clock, built = live_tv_service(monkeypatch, tv=True, playing=True)
    seconds(service, clock, 1)
    assert len(built) == 1  # the page opened: built once
    seconds(service, clock, 3 * service_module.TV_REFRESH)
    assert len(built) == 1  # a film plays behind it: not again
    screen.update(playing=False, live=True)  # the page's preview: Live TV
    seconds(service, clock, 1)
    assert len(built) == 2
    seconds(service, clock, service_module.TV_REFRESH)
    assert len(built) == 3


def test_a_refresh_asked_for_is_built_page_or_not_and_waits_for_one_in_progress(monkeypatch):
    service, screen, props, clock, built = live_tv_service(monkeypatch)
    props['tv.refresh'] = '1'  # a reminder set, a channel watched, playback stopped
    seconds(service, clock, 1)
    assert len(built) == 1 and props['tv.refresh'] == ''
    service.publish_tv_cards = lambda: built.append(clock.now)  # this one doesn't end yet
    props['tv.refresh'] = '1'
    seconds(service, clock, 1)
    assert len(built) == 2 and service.tv_publishing
    props['tv.refresh'] = '1'  # asked again while it runs: kept, not lost
    seconds(service, clock, 5)
    assert len(built) == 2 and props['tv.refresh'] == '1'
    service.tv_publishing = False
    seconds(service, clock, 1)
    assert len(built) == 3 and props['tv.refresh'] == ''


def test_the_playlists_facts_are_read_alone_every_quarter_hour(monkeypatch):
    service, screen, props, clock, built = live_tv_service(monkeypatch)
    read = []
    service.publish_playlist_facts = lambda: (read.append(clock.now), setattr(service, 'playlist_reading', False),
                                              setattr(service, 'playlist_read_at', clock.now))
    seconds(service, clock, 10)
    assert len(read) == 1  # 5 s after starting, as the rows were
    seconds(service, clock, service_module.PLAYLIST_EVERY - 10, start=11)
    assert len(read) == 1
    seconds(service, clock, 60, start=service_module.PLAYLIST_EVERY + 1)
    assert len(read) == 2
    screen['playing'] = True  # a film: not needed now
    seconds(service, clock, 2 * service_module.PLAYLIST_EVERY, start=2000)
    assert len(read) == 2
    screen['playing'] = False
    seconds(service, clock, 60, start=5000)
    assert len(read) == 3
    screen['tv'] = True  # the TV page's rows read the playlist too
    seconds(service, clock, 1, start=6000)
    assert len(built) == 1
    seconds(service, clock, service_module.PLAYLIST_EVERY - 60, start=6001)
    assert len(read) == 3


def test_the_playlists_facts_give_the_uhd_channels_and_every_group(monkeypatch):
    from resources.lib.silokodi import tvrows
    service, screen, props, clock, built = live_tv_service(monkeypatch)
    del service.publish_playlist_facts  # the real one
    playlist = ('#EXTM3U\n'
                '#EXTINF:-1 tvg-id="ssme" group-title="Sky Sports" realtime="false",Sky Sports Main Event\n'
                'http://playlist.example:8097/play/ssme.ts\n'
                '#EXTINF:-1 tvg-id="news" group-title="News" tvpage="no",Sky News\n'
                'http://playlist.example:8097/play/news.ts\n')
    monkeypatch.setattr(tvrows, 'sources', lambda folder: ('http://playlist.example:8097/live.m3u', None))
    monkeypatch.setattr(tvrows, 'read', lambda location: playlist.encode('utf-8'))
    monkeypatch.setattr(kodi, 'addon_data_dir', lambda: '/addon_data')
    flags = []
    service.publish_sport_flag = lambda: flags.append(dict(tvrows.GROUPS))
    monkeypatch.setattr(tvrows, 'GROUPS', {'Old channel': 'Gone'})
    service.playlist_reading = True
    service.publish_playlist_facts()
    assert props['tv.uhd'] == '|Sky Sports Main Event|'
    assert flags == [{'Sky Sports Main Event': 'Sky Sports', 'Sky News': 'News'}]
    assert not service.playlist_reading and service.playlist_read_at == clock.now
    monkeypatch.setattr(tvrows, 'read', lambda location: b'')  # the playlist server down
    service.publish_playlist_facts()
    assert props['tv.uhd'] == '|Sky Sports Main Event|' and len(flags) == 1  # kept


def test_a_reminder_without_channels_has_the_rows_built_before_kick_off(monkeypatch):
    # Its channels come from the TV page's rows (tvrows.fill_reminders), which
    # were built all day; now only for their page, which may not open first.
    from resources.lib.silokodi import tvrows
    service, screen, props, clock, built = live_tv_service(monkeypatch)
    kick_off = int(clock.now) + 3600
    reminders = {str(kick_off): {'title': 'Newcastle v Arsenal', 'ids': []}}
    monkeypatch.setattr(tvrows, 'due_reminders', lambda now: [])
    monkeypatch.setattr(tvrows, 'load_reminders', lambda: reminders)
    service.remind_tv()
    assert not props.get('tv.refresh')  # an hour off
    clock.now = kick_off - service_module.REMINDER_CHANNELS_AHEAD + 60
    service.remind_tv()
    assert props['tv.refresh'] == '1'
    props['tv.refresh'] = ''
    service.tv_rows_at = clock.now  # built
    clock.now += 60
    service.remind_tv()
    assert not props['tv.refresh']  # not again within TV_REFRESH
    reminders[str(kick_off)]['ids'] = ['7']  # the build gave it its channels
    clock.now += service_module.TV_REFRESH
    service.remind_tv()
    assert not props['tv.refresh']


def ticking(monkeypatch, **screen):
    """live_tv_service's, whose main loop's second (tick) runs only Live TV's
    parts (signed out), with run(seconds) to run it."""
    service, screen, props, clock, built = live_tv_service(monkeypatch, **screen)
    service.publish_tv_title = lambda: None
    service.tv_watching, service.tv_rows_due = ('', False), 0
    service.tv_follower = type('Follower', (), {'tick': lambda self, now: None})()
    service.tick_tv_rows = lambda ticks: None
    service.store = type('Store', (), {'signed_in': False, 'changed_on_disk': lambda self: False})()
    for name in ('sync_keymap', 'sync_rating_order', 'remind_tv', 'publish_signed_in', 'stop_listener'):
        setattr(service, name, lambda: None)
    service.catchup = type('Catchup', (), {'check': lambda self, playing: None})()

    def run(count):
        for _ in range(count):
            clock.now += 1
            service.tick(int(clock.now))
    return service, screen, clock, run


def restart_row(service, clock, cards=True):
    """When the service builds the guide's restart row; each build finds cards, or none."""
    published = []

    def publish():
        published.append(clock.now)
        service.restart_shown = {'restart.1.title': 'Match of the Day' if cards else ''}
        service.restart_publishing = False
    service.publish_restart_cards = publish
    return published


def test_the_guides_restart_row_is_ready_before_the_guide_first_opens(monkeypatch):
    # Built only while the guide was open, it had no cards as the guide first
    # opened after a start, and Kodi can't focus an empty list: the guide
    # opened on its channels instead, that once.
    service, screen, clock, run = ticking(monkeypatch)
    published = restart_row(service, clock)
    run(1)
    assert len(published) == 1  # at once, the guide closed
    run(service_module.RESTART_AHEAD - 1)
    assert len(published) == 1
    run(1)
    assert len(published) == 2  # then now and again, as programmes end
    screen['playing'] = True
    run(service_module.RESTART_AHEAD * 2)
    assert len(published) == 2  # not during a film...
    screen['playing'] = False
    run(1)
    assert len(published) == 3  # ...but as it ends


def test_a_restart_row_without_cards_is_tried_again_soon_a_few_times(monkeypatch):
    # Kodi may still be reading its channels and guide; with catch-up offline there never are any.
    service, screen, clock, run = ticking(monkeypatch)
    published = restart_row(service, clock, cards=False)
    channels = service_module.xbmc.getCondVisibility
    monkeypatch.setattr(service_module.xbmc, 'getCondVisibility', lambda condition: condition != 'PVR.HasTVChannels'
                        and channels(condition))
    run(30)
    assert published == []  # Live TV not there yet: not a try
    monkeypatch.setattr(service_module.xbmc, 'getCondVisibility', channels)
    run(1 + service_module.RESTART_EVERY * (service_module.RESTART_TRIES - 1))
    assert len(published) == service_module.RESTART_TRIES
    run(service_module.RESTART_AHEAD - 1)
    assert len(published) == service_module.RESTART_TRIES
    run(1)
    assert len(published) == service_module.RESTART_TRIES + 1


def test_the_guides_restart_row_is_built_off_the_main_loop_each_minute_while_the_guide_is_open(monkeypatch):
    # Built on the main loop each minute, guide open or not: Kodi's callbacks
    # (a stop, a start) waited for what's on each catch-up channel.
    service, screen, clock, run = ticking(monkeypatch)
    published = restart_row(service, clock)
    run(1)
    run(300)
    assert len(published) == 1  # the guide closed
    del published[:]
    screen['guide'] = True
    run(1)
    assert len(published) == 1  # as it opens
    run(service_module.RESTART_EVERY - 1)
    assert len(published) == 1
    run(1)
    assert len(published) == 2  # each minute while it's open
    screen['guide'] = False
    run(30)
    screen['guide'] = True
    run(1)
    assert len(published) == 2  # reopened within the minute: still fresh
    service.restart_publishing = True  # one still running: never two at once
    run(service_module.RESTART_EVERY)
    assert len(published) == 2


def test_the_restart_row_sets_only_what_changed_without_reading_it_back(monkeypatch):
    from resources.lib.silokodi import plugin
    service, screen, props, clock, built = live_tv_service(monkeypatch)
    cards = [{'title': 'Match of the Day', 'channelid': '7'}]
    monkeypatch.setattr(plugin, 'restart_cards', lambda: list(cards))
    sets = []
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: sets.append((key, value)))
    monkeypatch.setattr(kodi, 'get_property', lambda key: fail_with('read back %s' % key))
    service.restart_publishing = True
    service.publish_restart_cards()
    assert len(sets) == plugin.RESTART_CARDS * len(plugin.RESTART_FIELDS)  # all, the first time
    assert ('restart.1.title', 'Match of the Day') in sets and not service.restart_publishing
    del sets[:]
    service.publish_restart_cards()
    assert sets == []
    cards[0]['title'] = 'Football Focus'
    service.publish_restart_cards()
    assert sets == [('restart.1.title', 'Football Focus')]
    monkeypatch.setattr(plugin, 'restart_cards', lambda: 1 / 0)
    monkeypatch.setattr(kodi, 'log_warning', lambda message: sets.append(message))
    service.restart_publishing = True
    service.publish_restart_cards()
    assert not service.restart_publishing  # free for the next minute's


def fail_with(message):
    raise AssertionError(message)


def test_a_channel_gone_full_screen_is_noted_once_not_every_other_second(monkeypatch):
    # The previews file read (and, while it listed any, Kodi asked which
    # channel plays) every 2 s of full-screen Live TV, for hours.
    service, screen, clock, run = ticking(monkeypatch)
    noted, answers = [], []
    service.note_tv_watched = lambda: (noted.append(service.tv_watching), answers.pop(0) if answers else True)[1]

    def watching(channel, full_screen):  # as tv_watch_changed leaves it, in publish_tv_title
        service.publish_tv_title = lambda: setattr(service, 'tv_watching', (channel, full_screen))
    run(10)
    assert noted == []
    watching('Sky Sports News', False)  # the TV page's preview
    run(10)
    assert noted == []
    watching('Sky Sports News', True)  # Watch: full screen
    run(600)
    assert noted == [('Sky Sports News', True)]  # once
    watching('Sky Sports News', False)  # back to the TV page, then full screen again
    run(5)
    watching('Sky Sports News', True)
    run(5)
    watching('TNT Sports 1', True)  # zapped
    run(5)
    assert noted == [('Sky Sports News', True)] * 2 + [('TNT Sports 1', True)]
    del noted[:]
    answers.extend([False, False])  # Kodi doesn't say yet which channel plays
    watching('Sky Sports 1', True)
    run(30)
    assert len(noted) == 3  # asked again each second until it does
    del noted[:]
    answers.extend([False] * 100)  # never: given up after TV_NOTE_TRIES
    watching('Sky Sports 2', True)
    run(60)
    assert len(noted) == service_module.TV_NOTE_TRIES


def test_noting_a_watched_channel_says_whether_its_settled(monkeypatch):
    from resources.lib.silokodi import channels, tvrows
    full_screen = [True]
    monkeypatch.setattr(service_module.xbmc, 'getCondVisibility', lambda condition: full_screen[0])
    previews, playing = {'7': {'at': 1}}, [None]
    monkeypatch.setattr(channels, 'load_previews', lambda: previews)
    monkeypatch.setattr(channels, 'note_watched', lambda channel: previews.pop(str(channel)))
    monkeypatch.setattr(tvrows, 'playing_channel', lambda: playing[0])
    service = bare_service()
    assert service.note_tv_watched() is False  # Kodi doesn't say which yet
    playing[0] = 7
    assert service.note_tv_watched() is True and previews == {}
    assert service.note_tv_watched() is True  # nothing previewed
    full_screen[0] = False
    previews['9'] = {'at': 2}
    assert service.note_tv_watched() is True and previews  # left full screen: nothing to note


def test_the_guide_logo_looks_ten_times_a_second_only_while_the_guide_is_open(monkeypatch):
    # Ten looks a second all day, each taking Kodi's GUI lock.
    waits, open_states = [], [False, False, True, True, True, False, False]

    class Monitor(object):
        def waitForAbort(self, seconds):
            waits.append(seconds)
            return len(waits) > len(open_states)
    service = bare_service(monitor=Monitor())
    service.publish_guide_logo = lambda: open_states[len(waits) - 1]
    service.watch_guide_logo()
    idle, every = service_module.GUIDE_LOGO_IDLE, service_module.GUIDE_LOGO_EVERY
    assert waits == [idle, idle, idle, every, every, every, idle, idle]


def test_the_guide_logo_says_whether_the_guide_is_open(monkeypatch):
    from resources.lib.silokodi import tvrows
    guide, props = [False], {}
    monkeypatch.setattr(service_module.xbmc, 'getCondVisibility', lambda condition: guide[0])
    monkeypatch.setattr(service_module.xbmc, 'getInfoLabel', lambda label: 'Sky Sports News')
    monkeypatch.setattr(tvrows, 'channel_logo', lambda name: '/logos/%s.png' % name)
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: props.__setitem__(key, value))
    service = bare_service()
    assert service.publish_guide_logo() is False and props == {}
    guide[0] = True
    assert service.publish_guide_logo() is True
    assert props == {'guide.logo': '/logos/Sky Sports News.png', 'guide.logo_for': 'Sky Sports News'}
    guide[0] = False
    assert service.publish_guide_logo() is False and props == {'guide.logo': '', 'guide.logo_for': ''}


# ----- Silo's events -----

def test_the_playing_titles_own_state_changes_wait_for_it_to_stop():
    # Silo sends user_state.changed with each progress report: each asked
    # Silo for the title and wrote its resume point to Kodi's database
    # every 10 s of a film.
    service = bare_service(store=type('Store', (), {'get': lambda self, key: 'profile-1'})(),
                           personal_events=type('Events', (), {'add': lambda self, event: None})())
    session = type('Session', (), {'content_id': 'movie-1'})()
    service.playback = type('Playback', (), {'active': session})()
    for content_id in ('movie-1', 'movie-1', 'episode-9'):
        service.on_event('user_state', 'user_state.changed', {'profile_id': 'profile-1', 'content_id': content_id})
    assert [service.tasks.get()[2] for _ in range(service.tasks.qsize())] == [('state', 'episode-9')]
    service.playback.active = None  # stopped: Silo's change after the stop goes through
    service.on_event('user_state', 'user_state.changed', {'profile_id': 'profile-1', 'content_id': 'movie-1'})
    assert service.tasks.get()[2] == ('state', 'movie-1')


# ----- the relay's media, and what the log keeps -----

def test_media_passes_only_silos_media_routes_for_a_session_of_ours():
    # The session's id anywhere in the path let any of Silo's routes through
    # the relay, asked with this device's sign-in.
    service = bare_service(playback=type('Playback', (), {'session_ids': lambda self: ['sess-1']})())
    for path in ('/api/v2/stream/sess-1', '/api/v2/stream/sess-1/subtitles/0.srt',
                 '/api/v2/stream/sess-1/subtitles/2/fonts', '/api/v2/playback/transcode/sess-1/master.m3u8',
                 '/api/v2/playback/transcode/sess-1/segment/3.ts'):
        assert service.media_allowed(path), path
    for path in ('/api/v2/stream/other', '/api/v2/stream/sess-10', '/api/v2/stream/xsess-1',
                 '/api/v2/users/sess-1', '/api/v2/admin/sess-1/stream', '/api/v2/stream/', '/stream/sess-1',
                 '/api/v2/library/sess-1/items', '/api/v2/playback/sess-1/progress', ''):
        assert not service.media_allowed(path), path


def test_errors_from_asking_over_the_network_are_logged_by_their_kind():
    import requests
    from urllib3.exceptions import ProtocolError
    from resources.lib.silokodi.api import ApiError
    signed = requests.HTTPError('403 Client Error: Forbidden for url: https://silo.test/avatar.png?sig=secret')
    assert service_module.described(signed) == 'HTTPError'
    assert service_module.described(requests.ConnectionError('http://provider.test/get.php?password=x')) == \
        'ConnectionError'
    assert service_module.described(ProtocolError('Connection broken')) == 'ProtocolError'
    assert service_module.described(ApiError(404, 'not_found', 'No such title')) == 'HTTP 404 not_found: No such title'
    assert service_module.described(ValueError('bad layout')) == 'bad layout'


def test_a_signed_avatar_link_stays_out_of_the_log(monkeypatch):
    import requests
    logged = []
    monkeypatch.setattr(kodi, 'log_warning', logged.append)
    service = bare_service()
    service.publish_layout = lambda: None

    def publish_avatar():
        raise requests.HTTPError('403 Client Error: Forbidden for url: https://silo.test/avatar.png?sig=secret')
    service.publish_avatar = publish_avatar
    service.publish_layout_safely()
    assert logged == ["Could not read the profile's avatar: HTTPError"]


# ----- the TV page's rows -----

def tv_cards_service(monkeypatch, tmp_path, reminders):
    from resources.lib.silokodi import iplayer, tvrows
    service, saved = cards_service(monkeypatch, tmp_path)
    asked = []

    def gather(teams, reminded):
        asked.append(reminded)
        return {tvrows.ROWS[0][0]: [{'label': 'Sky Sports News'}]}
    monkeypatch.setattr(tvrows, 'load_reminders', lambda: dict(reminders))
    monkeypatch.setattr(tvrows, 'gather', gather)
    monkeypatch.setattr(tvrows, 'fill_reminders', lambda cards: None)
    monkeypatch.setattr(tvrows, 'saved_titles', lambda: {})
    monkeypatch.setattr(iplayer, 'rows', lambda teams, mentions: {})
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    monkeypatch.setattr(kodi, 'log_warning', lambda message: fail_with(message))
    service.publish_sport_flag = lambda: None
    return service, asked


def test_the_tv_rows_get_the_reminders_themselves_not_only_their_times(monkeypatch, tmp_path):
    # tvrows.reminded_near matches a reminder by its channels and teams when
    # given the reminders (start -> reminder); a set of starts matched by time.
    reminders = {'1765000000': {'title': 'Newcastle v Arsenal', 'ids': ['7']}}
    service, asked = tv_cards_service(monkeypatch, tmp_path, reminders)
    service.publish_tv_cards()
    assert asked == [reminders]


def test_tv_values_a_build_no_longer_has_are_dropped_and_cleared(monkeypatch, tmp_path):
    # The TV page publishing fewer fields (tvrows.CARD_FIELDS): the old ones
    # stayed in home_cards, were copied forward by every Home publish and set
    # again at every start (about 5,400 of them).
    from resources.lib.silokodi import tvrows
    service, asked = tv_cards_service(monkeypatch, tmp_path, {})
    field_gone, row_gone = 'silo.tv.1.1.retired_field', 'silo.tv.%d.1.label' % (len(tvrows.ROWS) + 1)
    service.home_cards = {field_gone: 'old', row_gone: 'a row gone', 'silo.home.1.1.label': 'Heat'}
    service.publish_tv_cards()
    assert field_gone not in service.home_cards and row_gone not in service.home_cards
    assert (field_gone, None) in HomeWindow.sets and (row_gone, None) in HomeWindow.sets
    assert service.home_cards['silo.home.1.1.label'] == 'Heat'  # Home's rows aren't the TV page's to drop
    assert service.home_cards['silo.tv.1.1.label'] == 'Sky Sports News' and service.cards_unsaved
