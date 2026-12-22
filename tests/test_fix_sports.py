# -*- coding: utf-8 -*-
"""The review's fixes to the Sports page, the match centre, iPlayer, Multiview,
the Cameras page and the Home page."""
import pytest

from resources.lib.silokodi import cameras, house, iplayer, kodi, sportshub

TV_CHANNELS = sportshub.tv_channels  # the real one: the hub fixture stands in for it

GRID = 'http://cams:8098/grid.ts'


@pytest.fixture
def settings_read(monkeypatch):
    """The settings read, in order (each one loads the add-on's settings again)."""
    read = []

    def setting(key):
        read.append(key)
        return 'http://cams:8098' if key == 'cameras_server' else ''
    monkeypatch.setattr(kodi, 'setting', setting)
    return read


# ----- nothing read four or more times a second -----

def test_the_cameras_watch_reads_nothing_while_no_grid_of_ours_plays(settings_read, monkeypatch):
    labels = []
    monkeypatch.setattr(cameras.xbmc, 'getInfoLabel', lambda label: labels.append(label) or GRID)
    stops = []
    monkeypatch.setattr(cameras.xbmc, 'Player', lambda: type('P', (), {'stop': lambda self: stops.append(1)})())
    monkeypatch.setattr(kodi, 'log', lambda *a, **k: None)
    cams = cameras.Cameras(monitor=None)
    for _ in range(8):  # two seconds of the page closed
        cams.stray_grid()
    assert settings_read == [] and labels == [] and stops == []
    cams.ours = {'kind': 'camera', 'id': 'garage', 'file': 'rtsp://garage', 'at': 0, 'started': True}
    cams.stray_grid()  # a camera from the panel: not the grid
    assert labels == [] and stops == []
    cams.ours = {'kind': 'grid', 'id': '', 'file': GRID, 'at': 0, 'started': True}
    cams.stray_grid()
    assert settings_read == [] and stops == [1]


def test_the_home_page_reads_its_settings_only_when_an_ask_is_due(settings_read, monkeypatch):
    asks = []
    monkeypatch.setattr(house.kodi, 'background', lambda name, target, *a: asks.append(name))
    import xbmc
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda condition: False, raising=False)
    home = house.House()
    home.tick(now=1000.0)
    assert asks == ['house'] and len(settings_read) == 2  # house_server, then the camera server
    home.asking = False
    for second in range(1, house.IDLE):
        home.tick(now=1000.0 + second)
    assert asks == ['house'] and len(settings_read) == 2
    home.tick(now=1000.0 + house.IDLE)
    assert asks == ['house', 'house'] and len(settings_read) == 4


def test_the_home_page_without_a_server_looks_again_every_active_seconds(monkeypatch):
    read = []
    monkeypatch.setattr(kodi, 'setting', lambda key: read.append(key) or '')
    monkeypatch.setattr(house.kodi, 'background', lambda *a: pytest.fail('asked without a server'))
    import xbmc
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda condition: False, raising=False)
    home = house.House()
    for second in range(house.ACTIVE * 2):
        home.tick(now=1000.0 + second)
    assert len(read) == 2 * 2  # at 1000 and at 1000 + ACTIVE, two settings each time


# ----- the doorbell panel's stills and rings -----

FRONT = {'id': 'front-door', 'name': 'Front Door', 'kind': 'doorbell', 'live': 'rtsp://door'}


class Monitor(object):
    """Kodi's monitor for a thread's loop: looks rounds of it, each wait moving the clock on."""

    def __init__(self, looks, clock):
        self.looks, self.clock = looks, clock

    def abortRequested(self):
        return self.looks <= 0

    def waitForAbort(self, seconds):
        self.looks -= 1
        self.clock[0] += seconds
        return self.looks <= 0


def test_the_panel_fetches_one_still_at_a_time(monkeypatch):
    import threading
    import time
    clock = [1000.0]
    monkeypatch.setattr(cameras.time, 'time', lambda: clock[0])
    monkeypatch.setattr(cameras.xbmc, 'getCondVisibility',
                        lambda condition: condition == 'Window.IsVisible(%d)' % cameras.PANEL)
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    started, release = [], threading.Event()

    def slow(prefix, camera, cached=False, with_age=True):  # the server holding a first still
        started.append(prefix)
        release.wait(5)
    cams = cameras.Cameras(monitor=Monitor(12, clock))  # three seconds of looks
    monkeypatch.setattr(cams, 'show_still', slow)
    cams.door = FRONT
    cams.watch()
    assert started == ['cam.door']  # not one every half second
    release.set()
    until = time.monotonic() + 2
    while cams.door_fetching and time.monotonic() < until:
        time.sleep(0.01)
    assert not cams.door_fetching
    cams.monitor = Monitor(1, clock)
    cams.watch()
    assert started == ['cam.door', 'cam.door']  # the next once it's in


def test_stills_fetched_at_once_keep_only_the_newest(monkeypatch, tmp_path):
    import os
    import threading

    class Reply(object):
        headers, content = {'X-Still-Age': '1'}, b'jpeg'
    cams = cameras.Cameras(monitor=None)
    monkeypatch.setattr(cams, 'get', lambda *a, **k: Reply())
    cams.folder = str(tmp_path / 'silocam')
    results = []
    threads = [threading.Thread(target=lambda: results.append(cams.fetch_still(FRONT))) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    paths = [path for path, age in results]
    assert len(set(paths)) == 12  # never two with one name
    assert sorted(os.listdir(cams.folder)) == sorted(os.path.basename(p) for p in cams.kept['front-door'])
    assert len(cams.kept['front-door']) == cameras.KEPT


def test_rings_go_on_after_an_answer_that_isnt_expected(monkeypatch):
    import requests
    clock = [1000.0]
    monkeypatch.setattr(cameras.time, 'time', lambda: clock[0])
    monkeypatch.setattr(kodi, 'setting', lambda key: 'http://cams:8098' if key == 'cameras_server' else '')
    warnings, rings = [], []
    monkeypatch.setattr(kodi, 'log_warning', lambda text: warnings.append(text))
    monkeypatch.setattr(kodi, 'log_debug', lambda text: None)
    monitor = Monitor(10, clock)
    cams = cameras.Cameras(monitor=monitor)
    monkeypatch.setattr(cams, 'refresh_list', lambda force=False: [])
    monkeypatch.setattr(cams, 'ring', lambda event: rings.append(event['camera']))
    answers = [[],  # a list, not the server's object: AttributeError
               {'last': 4}, {'events': [{'kind': 'ring', 'camera': 'front-door', 'at': clock[0]}], 'last': 5}]

    class Reply(object):
        def __init__(self, answer):
            self.answer = answer

        def json(self):
            return self.answer

    def get(path, timeout=10, **params):
        if not answers:
            monitor.looks = 0  # Kodi stopping
            raise requests.ConnectionError('gone')
        return Reply(answers.pop(0))
    monkeypatch.setattr(cams, 'get', get)
    cams.watch_rings()
    assert len(warnings) == 1 and rings == ['front-door']


# ----- the Home page: only what Skyline shows -----

def test_the_home_page_publishes_only_what_skyline_shows(monkeypatch):
    import time
    monkeypatch.setattr(house.kodi, 'clock', lambda moment: time.strftime('%H:%M', time.localtime(moment)))
    now = time.mktime((2026, 12, 17, 15, 46, 0, 0, 0, -1))
    values = {'battery': {'percent': 59.0, 'power': 1.29}, 'house': {'load': 1.29, 'grid': 0.0, 'rate': 34.9,
                                                                     'cost_today': 295.0},
              'plan': {'bill': {'today': 2.55, 'tomorrow': 2.8}, 'chart': {'start': now, 'picture': '/home/plan.png'},
                       'steps': [{'kind': 'demand', 'start': now, 'end': now + 3600}]},
              'weather': {'temp': 7.0, 'condition': 'rainy', 'hourly': [{'at': now + 3600, 'condition': 'rainy'}]},
              'free_session': {'start': now + 86400, 'end': now + 90000}, 'water': {'temp': 43.0}}
    out = house.texts(values, '', now)
    assert set(out) == set(house.FIELDS)
    gone = {'now', 'today', 'water', 'rates', 'bill', 'plan.steps', 'plan.on', 'power', 'energy', 'free.sub',
            'heating.sub3', 't0', 'w0', 'wt0', 'plan.picture', 'battery.sub', 'car.sub', 'car.age', 'plan.lowest',
            'heating', 'heating.sub', 'heating.sub2', 'solar.sub', 'solar.sub2', 'home.sub', 'home.sub2', 'grid.sub2'}
    assert not gone & set(out)
    assert out['free'] == 'Fri 15:46' and out['plan.now'] == 'Demand'


def test_the_old_chart_pictures_go_once(monkeypatch, tmp_path):
    folder = tmp_path / house.OLD_CHARTS
    folder.mkdir()
    (folder / 'plan-1765984500.png').write_bytes(b'png')
    (folder / 'plan-1765984800.png.part').write_bytes(b'pn')
    house.remove_old_charts(str(tmp_path))
    assert not folder.exists()
    house.remove_old_charts(str(tmp_path))  # gone already: nothing to do
    folder.mkdir()
    (folder / 'notes.txt').write_text('mine')
    (folder / 'plan-1.png').write_bytes(b'png')
    house.remove_old_charts(str(tmp_path))
    assert [p.name for p in folder.iterdir()] == ['notes.txt']  # only the charts


def test_the_home_page_asks_and_tidies_once(monkeypatch, tmp_path):
    (tmp_path / house.OLD_CHARTS).mkdir()
    monkeypatch.setattr(house.kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(house.kodi, 'setting', lambda key: 'http://cams:8098' if key == 'cameras_server' else '')
    props, asked = {}, []
    monkeypatch.setattr(house.kodi, 'set_property', lambda key, value: props.__setitem__(key, value))
    monkeypatch.setattr(house.kodi, 'clock', lambda moment: '15:46')
    import requests

    class Response(object):
        status_code = 200

        def json(self):
            return {'battery': {'percent': 59.0}, 'plan': {'chart': {'picture': '/home/plan.png?v=1'}}}
    monkeypatch.setattr(requests, 'get', lambda url, timeout=None: asked.append(url) or Response())
    home = house.House()
    home.ask()
    assert asked == ['http://cams:8098/home.json']  # never the chart
    assert props['house.battery'] == '59%' and props['house.on'] == '1' and 'house.plan.picture' not in props
    assert not (tmp_path / house.OLD_CHARTS).exists()


# ----- iPlayer: what's kept, and one connection -----

class IblSession(object):
    """ibl through a stand-in for requests.Session: answers by path, each address asked noted."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get(self, url, timeout=None):
        self.asked.append(url)
        path = url[len(iplayer.IBL):].split('?')[0]
        answer = self.answers(path) if callable(self.answers) else self.answers.get(path, {})

        class Reply(object):
            def json(self):
                return answer
        return Reply()



def test_the_uhd_scan_keeps_no_pages(monkeypatch):
    def answers(path):
        if path == 'categories/films/programmes':
            return {'category_programmes': {'count': 1, 'elements': [{
                'id': 'm002m3tl', 'title': 'Mr Burton', 'count': 1, 'initial_children': [{
                    'id': 'm002m3tle', 'versions': [{'uhd': True, 'availability': {'start': '2026-01-01'}}]}]}]}}
        return {'category_programmes': {'count': 0, 'elements': []}}
    ibl = IblSession(answers)
    monkeypatch.setattr(iplayer, 'SESSIONS', [ibl])
    monkeypatch.setattr(iplayer, 'CACHE', {})
    monkeypatch.setattr(iplayer, 'UHD', {})
    assert [i['title'] for i in iplayer.uhd_programmes()] == ['Mr Burton']
    assert len(ibl.asked) == len(iplayer.UHD_CATEGORIES) and iplayer.CACHE == {}


def test_kept_answers_go_once_past_their_keep(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(iplayer.time, 'time', lambda: clock[0])
    monkeypatch.setattr(iplayer, 'SESSIONS', [IblSession({'groups/popular/episodes': {'group_episodes': {}}})])
    monkeypatch.setattr(iplayer, 'CACHE', {})
    iplayer.get('episodes/a', keep=60)
    iplayer.get('groups/popular/episodes')
    clock[0] += 61
    iplayer.get('episodes/b', keep=60)
    assert sorted(url[len(iplayer.IBL):] for url in iplayer.CACHE) == ['episodes/b', 'groups/popular/episodes']
    clock[0] += iplayer.KEEP
    iplayer.get('episodes/c')
    assert [url[len(iplayer.IBL):] for url in iplayer.CACHE] == ['episodes/c']


def test_an_episodes_programme_is_asked_once(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(iplayer.time, 'time', lambda: clock[0])
    ibl = IblSession(lambda path: {'episodes': [{'id': 'm0035mc', 'tleo_id': 'm0035m9'}]}
                     if path == 'episodes/m0035mc' else {})
    monkeypatch.setattr(iplayer, 'SESSIONS', [ibl])
    monkeypatch.setattr(iplayer, 'CACHE', {})
    monkeypatch.setattr(iplayer, 'PROGRAMMES', {})
    path = iplayer.episode_path('m0035mc', 'Kin')
    assert iplayer.programme_of(path) == 'm0035m9'
    clock[0] += iplayer.KEEP * 4  # an hour of TV page refreshes
    assert iplayer.programme_of(path) == 'm0035m9'
    assert len(ibl.asked) == 1
    unknown = iplayer.episode_path('m00zzzz', 'Gone')
    assert iplayer.programme_of(unknown) == '' and 'm00zzzz' not in iplayer.PROGRAMMES


def test_ibl_is_asked_through_one_session(monkeypatch):
    made = []
    import requests

    class Session(object):
        def __init__(self):
            made.append(self)
            self.headers = {}
    monkeypatch.setattr(requests, 'Session', Session)
    monkeypatch.setattr(iplayer, 'SESSIONS', [])
    assert iplayer.session() is iplayer.session() and len(made) == 1
    assert made[0].headers['User-Agent'] == iplayer.AGENT['User-Agent']


# ----- the match centre before kick-off -----

def test_a_centre_before_kick_off_is_asked_again_as_it_nears(monkeypatch):
    from resources.lib.silokodi import matchcentre
    props = {}
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    now = 1_800_000_000
    props.update({'mc.state': 'pre', 'mc.kickoff': str(now + 3 * 3600)})
    assert not matchcentre.due(True, now)  # three hours off: as it was opened
    props['mc.kickoff'] = str(now + 80 * 60)  # the lineups due within the hour
    assert matchcentre.due(True, now) and not matchcentre.due(False, now)
    props['mc.kickoff'] = str(now - 120)  # kick-off gone, ESPN not yet saying so
    assert matchcentre.due(True, now)
    props['mc.state'] = 'in'
    assert matchcentre.due(False, now)  # on: each turn
    props['mc.state'] = 'post'
    assert not matchcentre.due(True, now)
    props.update({'mc.state': 'pre', 'mc.kickoff': ''})  # no kick-off known
    assert not matchcentre.due(True, now)


def test_the_centre_publishes_its_kick_off():
    import calendar
    from resources.lib.silokodi import matchcentre
    answer = {'header': {'competitions': [{'date': '2026-12-20T15:00Z', 'status': {'type': {'state': 'pre'}},
                                           'competitors': []}]}}
    found = matchcentre.summary_values(answer)
    assert found['state'] == 'pre'
    assert found['kickoff'] == str(calendar.timegm((2026, 12, 20, 15, 0, 0)))
    assert matchcentre.summary_values({'header': {'competitions': [{}]}})['kickoff'] == ''


# ----- the Sports page's 30-second pass -----


class CountingStore(sportshub.Store):
    """A Store in memory whose ESPN calls are counted, by address."""

    def __init__(self, now, answers):
        self.path, self.now, self.online = '', now, True
        self.data, self.changed, self.asked = {}, False, []
        self.answers = answers

        def get(url, **params):
            self.asked.append(url)
            return self.answers(url, params) if callable(self.answers) else self.answers.get(url)
        self.get = get


def test_the_scoreboard_is_asked_for_only_for_a_match(monkeypatch):
    monkeypatch.setattr(kodi, 'clock', lambda moment: '15:00')
    scoreboard = {'events': []}
    store = CountingStore(1000, {sportshub.API + 'site/v2/sports/soccer/all/scoreboard': scoreboard})
    scores = sportshub.Scores(store)
    assert sportshub.playing_header('Darts: World Championship', 0, 0, scores) == ''
    assert sportshub.event_for('Live at Five', scores) is None
    assert store.asked == []  # nothing on is a match: ESPN not asked
    assert sportshub.event_for('Newcastle United v Chelsea', scores) is None
    assert sportshub.event_for('Leeds v Wolves', scores) is None
    assert len(store.asked) == 1  # once a pass


def test_the_next_matchs_summary_is_kept_by_how_it_stands():
    card = {'id': '401', 'start': 100000}
    states = ['pre']

    def answers(url, params):
        return {'header': {'competitions': [{'status': {'type': {'state': states[0]}}, 'competitors': []}]}}
    store = CountingStore(card['start'] - 3600, answers)
    assert sportshub.near_match(store, card, store.now)['state'] == 'pre'
    store.now += sportshub.MATCH_TTL_BEFORE - 1
    sportshub.near_match(store, card, store.now)
    assert len(store.asked) == 1  # before kick-off: five minutes
    store.now += 1
    sportshub.near_match(store, card, store.now)
    assert len(store.asked) == 2
    store.now = card['start'] + 5  # kick-off: ESPN asked again within 30 s, though it said pre
    sportshub.near_match(store, card, store.now)
    states[0] = 'in'
    store.now += sportshub.MATCH_TTL
    assert sportshub.near_match(store, card, store.now)['state'] == 'in' and len(store.asked) == 4
    states[0] = 'post'
    store.now += sportshub.MATCH_TTL
    sportshub.near_match(store, card, store.now)
    store.now += sportshub.MATCH_TTL_AFTER - 1
    sportshub.near_match(store, card, store.now)
    assert len(store.asked) == 5  # over: an hour


def test_one_gather_at_a_time(monkeypatch):
    import threading
    started, release = [], threading.Event()

    def gather(online=True):
        started.append(online)
        release.wait(5)
        raise RuntimeError('stop here')
    monkeypatch.setattr(sportshub, 'gather', gather)
    monkeypatch.setattr(kodi, 'log_warning', lambda text: None)
    monkeypatch.setattr(kodi, 'log_debug', lambda text: None)
    first = threading.Thread(target=sportshub.publish)
    first.start()
    while not started:
        pass
    sportshub.publish()  # the service's next turn, the first still on its way
    release.set()
    first.join()
    assert started == [True]
    sportshub.publish()  # done: the next goes ahead
    assert started == [True, True]


@pytest.fixture
def hub(monkeypatch, tmp_path):
    """gather()'s surroundings: no channels on, no teams; the playlist's reads counted."""
    import xbmc
    from resources.lib.silokodi import tvrows
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    monkeypatch.setattr(kodi, 'addon_data_dir', lambda: str(tmp_path))
    monkeypatch.setattr(kodi, 'clock', lambda moment: '15:00')
    monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: '', raising=False)
    monkeypatch.setattr(tvrows, 'playing_channel', lambda: None)
    monkeypatch.setattr(sportshub, 'tv_channels', lambda: [])
    monkeypatch.setattr(tvrows, 'load_reminders', lambda path=None: [])
    monkeypatch.setattr(tvrows, 'sources', lambda folder: ('http://playlist/live.m3u', 'http://playlist/epg.xml'))
    reads, guides = [], []
    playlist = b'#EXTM3U\n#EXTINF:-1 group-title="Sky Sports",Sky Sports Main Event\nhttp://x/1.ts\n'
    monkeypatch.setattr(tvrows, 'read', lambda location, timeout=60: reads.append(location) or playlist)
    monkeypatch.setattr(sportshub, 'guide_sport', lambda now, groups, names, guide: guides.append(groups) or [])
    monkeypatch.setattr(tvrows, 'GROUPS', {})
    return reads, guides


def test_the_pass_reads_the_playlist_only_when_the_guide_is_due(hub, monkeypatch):
    from resources.lib.silokodi import tvrows
    reads, guides = hub
    monkeypatch.setattr(tvrows, 'GROUPS', {'Sky Sports Main Event': 'Sky Sports'})  # the service's
    sportshub.gather()
    sportshub.gather()  # 30 s on: the guide's kept GUIDE_TTL
    assert reads == ['http://playlist/live.m3u'] and guides == [{'Sky Sports Main Event': 'Sky Sports'}]


def test_results_are_the_main_teams_alone(hub, monkeypatch):
    """The user's choice (2026-12-19): Results hold Newcastle's season, not England's too; fixtures still both."""
    teams = {'Newcastle United': {'id': '361', 'league': 'eng.1'}, 'England': {'id': '448', 'league': 'uefa.nations'}}
    monkeypatch.setattr(sportshub, 'with_chosen', lambda chosen, names: list(teams))
    monkeypatch.setattr(sportshub.Store, 'team', lambda self, name: teams.get(name))
    asked = {'results': [], 'fixtures': []}
    monkeypatch.setattr(sportshub, 'results',
                        lambda store, given, most=0: asked['results'].append([t['id'] for t in given]) or [])
    monkeypatch.setattr(sportshub, 'fixtures',
                        lambda store, given, now, most=0: asked['fixtures'].append([t['id'] for t in given]) or [])
    monkeypatch.setattr(sportshub, 'table', lambda store, league, ids: ('', []))
    monkeypatch.setattr(sportshub, 'highlights', lambda: [])
    monkeypatch.setattr(sportshub, 'club_highlights', lambda store, name, now: [])
    monkeypatch.setattr(sportshub, 'backdrop', lambda store, given: '')
    sportshub.gather()
    assert asked == {'results': [['361']], 'fixtures': [['361', '448']]}


def test_without_the_services_groups_the_pass_reads_the_playlist_once(hub):
    reads, guides = hub
    sportshub.gather()  # the plugin's run: the groups from the playlist, read once for them and the guide
    assert reads == ['http://playlist/live.m3u'] and guides == [{'Sky Sports Main Event': 'Sky Sports'}]


# ----- what the Sports page makes: failures paused, clubs through TheSportsDB's kept file -----

def test_a_failed_make_is_not_made_again_for_a_pause(tmp_path):
    path = str(tmp_path / 'hub.json')
    made = []

    def failing():
        made.append(1)
        return None
    for now in (1000, 1030, 1060):  # the service's passes, 30 s apart, each a new Store
        store = sportshub.Store(path, now, get=lambda *a, **k: None)
        assert store.made('youtube.highlights.x', 3600, failing) is None
        store.keep()
    assert len(made) == 1
    store = sportshub.Store(path, 1000 + sportshub.PAUSE, get=lambda *a, **k: None)
    store.made('youtube.highlights.x', 3600, failing)
    assert len(made) == 2
    assert store.data.get('paused_until', 0) == 0  # ESPN's lookups not paused for it


def test_nothing_found_is_kept_a_day_not_a_month(tmp_path):
    store = sportshub.Store(str(tmp_path / 'hub.json'), 1000, get=lambda *a, **k: None)
    found = ['']
    made = []

    def make():
        made.append(1)
        return found[0]
    assert store.made('youtube.channel.x', sportshub.CHANNEL_TTL, make, miss_ttl=sportshub.MISS_TTL) == ''
    store.now += sportshub.MISS_TTL - 1
    store.made('youtube.channel.x', sportshub.CHANNEL_TTL, make, miss_ttl=sportshub.MISS_TTL)
    assert len(made) == 1
    store.now += 1
    found[0] = 'UCnufc'
    assert store.made('youtube.channel.x', sportshub.CHANNEL_TTL, make, miss_ttl=sportshub.MISS_TTL) == 'UCnufc'
    store.now += sportshub.MISS_TTL * 2  # found: kept CHANNEL_TTL
    assert store.made('youtube.channel.x', sportshub.CHANNEL_TTL, make, miss_ttl=sportshub.MISS_TTL) == 'UCnufc'
    assert len(made) == 2


@pytest.fixture
def sportsdb_calls(monkeypatch, tmp_path):
    """TheSportsDB as SportsDB asks it (each call noted), the profile in tmp_path; YouTube's pages stand-ins."""
    from resources.lib.silokodi import sportsdb
    calls, answers = [], {}
    real = sportsdb.SportsDB

    def get(endpoint, **params):
        calls.append(params.get('t'))
        return answers.get(params.get('t'))
    monkeypatch.setattr(sportsdb, 'SportsDB', lambda path, now: real(path, now, get))
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))
    pages = {'https://www.youtube.com/user/NUFCOfficial1892': '..."externalId":"UCywGl_BPp9QhD0uAcP2HsJw"...'}
    monkeypatch.setattr(sportshub, 'fetch_text', lambda url: pages.get(url))
    return calls, answers


def test_a_clubs_channel_through_the_tv_pages_sportsdb(sportsdb_calls, tmp_path):
    import json
    from resources.lib.silokodi import sportsdb
    calls, answers = sportsdb_calls
    answers['Newcastle United'] = {'teams': [{'idTeam': '134777', 'strTeam': 'Newcastle United', 'strSport': 'Soccer',
                                              'strYoutube': 'www.youtube.com/user/NUFCOfficial1892'}]}
    store = sportshub.Store(str(tmp_path / 'hub.json'), 1000, get=lambda *a, **k: None)
    assert sportshub.club_channel(store, 'Newcastle United') == 'UCywGl_BPp9QhD0uAcP2HsJw'
    with open(str(tmp_path / sportsdb.CACHE)) as handle:
        kept = json.load(handle)
    assert kept['teams']['newcastle united']['team']['youtube'] == 'www.youtube.com/user/NUFCOfficial1892'
    assert calls == ['Newcastle United']


def test_a_refusal_pauses_the_clubs_channel_and_the_tv_page(sportsdb_calls, tmp_path):
    from resources.lib.silokodi import sportsdb
    calls, answers = sportsdb_calls  # no answers: refused
    path = str(tmp_path / 'hub.json')
    for now in (1000, 1030, 1000 + sportshub.PAUSE):
        store = sportshub.Store(path, now, get=lambda *a, **k: None)
        assert sportshub.club_channel(store, 'Arsenal') is None
        store.keep()
    assert calls == ['Arsenal']  # then paused: the hub's pause, and TheSportsDB's
    assert sportsdb.SportsDB(str(tmp_path / sportsdb.CACHE), 1000 + 60).paused()  # the TV page's too


def test_a_team_kept_without_its_youtube_address_is_asked_again(tmp_path):
    from resources.lib.silokodi import sportsdb
    path = str(tmp_path / sportsdb.CACHE)
    sportsdb.save(path, {'teams': {'arsenal': {'at': 1000, 'team': {'id': '133604', 'names': ['Arsenal'],
                                                                   'fanart': [], 'badge': ''}}}})
    calls = []

    def get(endpoint, **params):
        calls.append(params)
        return {'teams': [{'idTeam': '133604', 'strTeam': 'Arsenal', 'strYoutube': 'www.youtube.com/arsenal'}]}
    db = sportsdb.SportsDB(path, 2000, get)
    assert db.team('Arsenal')['youtube'] == 'www.youtube.com/arsenal' and len(calls) == 1
    assert db.team('Arsenal')['youtube'] == 'www.youtube.com/arsenal' and len(calls) == 1  # kept now
    assert sportsdb.team_record({'idTeam': '1', 'strTeam': 'Fulham'})['youtube'] == ''


# ----- properties set only when they change -----

@pytest.fixture
def writes(monkeypatch):
    """Home's properties (props) and every set or clear made (writes)."""
    props, made = {}, []

    def set_property(key, value):
        made.append((key, value))
        props[key] = value

    def clear_property(key):
        made.append((key, None))
        props.pop(key, None)
    monkeypatch.setattr(kodi, 'set_property', set_property)
    monkeypatch.setattr(kodi, 'clear_property', clear_property)
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    return props, made


def test_shown_sets_only_what_changed(writes):
    from resources.lib.silokodi.shown import Shown
    props, made = writes
    shown = Shown()
    assert shown.update({'a': '1', 'b': ''}) == 2  # the first time: each, '' cleared
    assert made == [('a', '1'), ('b', None)]
    assert shown.update({'a': '1', 'b': ''}) == 0 and len(made) == 2
    assert shown.set('a', '2') and not shown.set('a', '2') and props['a'] == '2'
    assert shown.set('a', '') and 'a' not in props


def test_the_camera_list_again_sets_nothing(writes, monkeypatch):
    props, made = writes
    monkeypatch.setattr(kodi, 'setting', lambda key: 'http://cams:8098' if key == 'cameras_server' else '')
    listed = {'cameras': [{'id': 'front-door', 'name': 'Front Door', 'kind': 'doorbell'},
                          {'id': 'garage', 'name': 'Garage', 'kind': 'camera'}],
              'recent': {'ring': {'kind': 'ring', 'name': 'Front Door', 'at': 1}}}

    class Reply(object):
        def json(self):
            return listed
    cams = cameras.Cameras(monitor=None)
    monkeypatch.setattr(cams, 'get', lambda *a, **k: Reply())
    cams.refresh_list(force=True)
    first = len(made)
    assert props['cam.count'] == '2' and props['cam.2.name'] == 'Garage'
    cams.refresh_list(force=True)  # the page's strip, 30 s on: the same list
    assert len(made) == first
    listed['cameras'] = listed['cameras'][:1]  # the garage's camera gone
    cams.refresh_list(force=True)
    assert props['cam.count'] == '1' and 'cam.2.name' not in props
    assert {key for key, _ in made[first:]} == {'cam.count', 'cam.2.id', 'cam.2.name'}


def test_multiviews_poll_sets_nothing_while_nothing_changes(writes, monkeypatch):
    from resources.lib.silokodi import multiview
    props, made = writes
    monkeypatch.setattr(multiview, 'kodi_channels', lambda: [])
    mv = multiview.Multiview(monitor=None)
    answer = {'tiles': 4, 'layout': 'side', 'audio': 0, 'chosen': ['a', 'b'], 'down': ['b'],
              'channels': [{'key': 'a', 'name': 'Sky Sports Main Event'}, {'key': 'b', 'name': 'TNT Sports 1'}]}
    monkeypatch.setattr(mv, 'call', lambda path, timeout=10, post=False, **form: dict(answer))
    mv.poll()  # first: all of it
    assert props['mv.2.down'] == '1' and props['mv.count'] == '2' and props['mv.sound'] == '1'
    first = len(made)
    for _ in range(5):  # 15 s of the page's polls
        mv.poll()
    assert len(made) == first
    answer['down'] = []  # the tile's feed back
    mv.poll()
    assert made[first:] == [('mv.2.down', None)]


def test_the_sound_follows_the_focus_once(writes, monkeypatch):
    from resources.lib.silokodi import multiview
    props, made = writes
    told = []
    monkeypatch.setattr(multiview.xbmc, 'getInfoLabel', lambda label: focus[0])
    monkeypatch.setattr(kodi, 'background', lambda name, target, *args: told.append(args))
    focus = ['2']
    mv = multiview.Multiview(monitor=None)
    mv.tiles = [{'key': 'a'}, {'key': 'b'}]
    mv.shown.set('mv.sound', '1')
    mv.follow_focus()
    mv.follow_focus()
    assert props['mv.sound'] == '2' and told == [(2,)]
    focus[0] = '1'
    mv.follow_focus()
    assert props['mv.sound'] == '1' and told == [(2,), (1,)]


# ----- one set of date formatters -----

def local_moment(*parts):
    import time
    return time.mktime(tuple(parts) + (0,) * (6 - len(parts)) + (0, 0, -1))


@pytest.mark.parametrize('year', [2026, 2027, 2028])  # 2028 is a leap year
def test_new_years_day_says_yesterday_for_new_years_eve(year):
    from resources.lib.silokodi import dates
    eve, day = local_moment(year, 12, 31, 18), local_moment(year + 1, 1, 1, 12)
    assert dates.recent_day(eve, day) == 'Yesterday'
    assert dates.recent_day(day, day) == 'Today'
    assert dates.recent_day(local_moment(year, 12, 30, 18), day) == '30 Dec'


def test_a_highlights_clip_from_new_years_eve(monkeypatch):
    feed = ('<feed><entry><yt:videoId>nye</yt:videoId><title>Newcastle United 2 Chelsea 1 | Highlights</title>'
            '<published>2026-12-31T20:00:00+00:00</published></entry></feed>')
    clips = sportshub.youtube_clips(feed, local_moment(2027, 1, 1, 12))
    assert clips[0]['sub'] == 'Highlights  ·  YouTube  ·  Yesterday'


def test_iplayers_days_without_strftimes_dash():
    import datetime
    import inspect
    from resources.lib.silokodi import dates
    sunday = datetime.date(2026, 11, 1)
    assert iplayer.day_name(sunday, today=datetime.date(2026, 11, 8)) == 'Sun 1 Nov'
    assert iplayer.day_name(sunday, today=datetime.date(2026, 11, 2)) == 'Yesterday'
    assert iplayer.day_name(None) == ''
    card = iplayer.programme_card({'pid': 'm1', 'day': sunday, 'picture': '', 'plot': '', 'length': '80 mins'})
    assert card['card.sub'] == 'Sunday 1 November'
    import re
    for module in (iplayer, dates, sportshub, cameras, house):  # Windows' strftime has no %-d
        assert not re.search(r"strftime\([^)]*%-", inspect.getsource(module))


def test_the_match_centres_days(monkeypatch):
    import time
    from resources.lib.silokodi import matchcentre
    monkeypatch.setattr(kodi, 'clock', lambda moment: time.strftime('%H:%M', moment if isinstance(
        moment, time.struct_time) else time.localtime(moment)))
    monkeypatch.setattr(matchcentre.time, 'time', lambda: local_moment(2026, 12, 18, 12))
    assert matchcentre.day('2026-12-06T17:30Z') == '6 Dec'
    assert matchcentre.day('2025-04-13T15:30Z') == '13 Apr 2025'
    assert matchcentre.day('') == ''
    kick = matchcentre.kick_off('2026-12-20T15:00Z')
    assert kick.startswith('Sun 20 Dec  ·  ') and matchcentre.kick_off(None) == ''


def test_the_next_matchs_day_in_full(monkeypatch):
    monkeypatch.setattr(kodi, 'clock', lambda moment: '15:00')
    start = local_moment(2026, 12, 5, 15)
    card = {'start': start, 'title': 'Newcastle v Burnley', 'home': 'Newcastle', 'away': 'Burnley',
            'home_big': '', 'away_big': '', 'competition': 'Premier League', 'venue': "St James' Park",
            'channel': '', 'reminded': '', 'live': '', 'watch': '', 'remind': ''}
    assert sportshub.next_match(card, start - 86400)['next.when'] == 'Saturday 5 December  ·  15:00'


def test_the_sports_pass_reads_kodis_channels_without_the_plugin(hub, monkeypatch):
    import sys
    import resources.lib.silokodi as package
    asked = []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: asked.append((method, params)) or {})
    monkeypatch.setattr(sportshub, 'tv_channels', TV_CHANNELS)  # not the fixture's stand-in
    # As if nothing had loaded the plugin yet (a from-import finds the package's attribute too).
    monkeypatch.delitem(sys.modules, 'resources.lib.silokodi.plugin', raising=False)
    monkeypatch.delattr(package, 'plugin', raising=False)
    sportshub.gather()
    assert 'resources.lib.silokodi.plugin' not in sys.modules
    assert ('PVR.GetChannels', {'channelgroupid': 'alltv', 'properties': sportshub.CHANNEL_FIELDS}) in asked
    assert 'broadcastnext' in sportshub.CHANNEL_FIELDS


# ----- values nothing reads -----

def test_the_lists_counts_go_to_the_log_not_the_skin(writes, monkeypatch):
    props, made = writes
    found = sportshub.values({'title': ''}, [], [], 'Premier League', [{'rank': '1', 'name': 'Arsenal'}], [])
    monkeypatch.setattr(sportshub, 'gather', lambda online=True: dict(found))
    logged = []
    monkeypatch.setattr(kodi, 'log', logged.append)
    sportshub.publish()
    assert props['hub.table.1.name'] == 'Arsenal' and not [key for key, _ in made if key.endswith('.count')]
    assert logged[-1].startswith('Sports Hub: on TV 0, fixtures 0, results 0, table 1, highlights 0')


def test_the_match_centre_publishes_only_what_the_skin_reads(monkeypatch):
    from resources.lib.silokodi import matchcentre
    values = matchcentre.summary_values({})
    assert (values['home_lineup'], values['lineups_out']) == ('', '')
    assert not {'away_lineup', 'ev.count', 'stat.count', 'stat.1.home_share'} & set(values)
    # The lineups: the home side's first, then both.
    monkeypatch.setattr(matchcentre, 'lines', lambda roster, formation: [[{'no': '1', 'name': 'G', 'off': ''}]]
                        if roster else [])
    sides = [{'homeAway': 'home', 'team': {'id': 'H'}}, {'homeAway': 'away', 'team': {'id': 'A'}}]
    answer = {'header': {'competitions': [{'competitors': sides}]},
              'rosters': [{'team': {'id': 'H'}, 'roster': [{'starter': True}]}]}
    values = matchcentre.summary_values(answer)
    assert (values['home_lineup'], values['lineups_out']) == ('1', '')
    answer['rosters'].append({'team': {'id': 'A'}, 'roster': [{'starter': True}]})
    values = matchcentre.summary_values(answer)
    assert (values['home_lineup'], values['lineups_out']) == ('1', '1')


# ----- dates read by hand, not with strptime -----

@pytest.mark.parametrize('text, day', [
    ('21 Nov 2026', (2026, 11, 21)), ('1 november 2026', (2026, 11, 1)), (' 29 Feb 2028 ', (2028, 2, 29)),
    ('29 Feb 2027', None), ('21 Noz 2026', None), ('21/11/2026', None), ('', None), (None, None)])
def test_iplayers_release_days(text, day):
    import datetime
    assert iplayer.released(text) == (datetime.date(*day) if day else None)


@pytest.mark.parametrize('label, moment', [
    ('27/11/2026 22:40', (2026, 11, 27, 22, 40)), ('27/11/2026 10:40 PM', (2026, 11, 27, 22, 40)),
    ('27/11/2026 12:05 am', (2026, 11, 27, 0, 5)), ('1/12/2026 12:30 p.m.', (2026, 12, 1, 12, 30)),
    ('27-11-2026 22:40', (2026, 11, 27, 22, 40)), ('27/11-2026 22:40', None), ('27/11/2026 24:00', None),
    ('27/11/2026 13:00 PM', None), ('31/11/2026 10:00', None), ('27/11/2026', None), ('', None)])
def test_the_guides_day_first_labels(label, moment):
    import time
    assert iplayer.guide_start(label) == (int(time.mktime(moment + (0, 0, 0, -1))) if moment else None)


def test_no_strptime_in_the_sports_and_iplayer_modules():
    import inspect
    from resources.lib.silokodi import catchup, dates, matchcentre, multiview, sportsdb
    for module in (iplayer, dates, sportshub, matchcentre, sportsdb, cameras, house, multiview, catchup):
        assert 'strptime(' not in inspect.getsource(module), module.__name__


# ----- a card's reminder is its own match's -----

def test_a_cards_reminder_is_asked_for_by_its_channels_and_title(monkeypatch):
    import calendar
    import time
    from resources.lib.silokodi import tvrows
    asked = []
    monkeypatch.setattr(tvrows, 'reminded_near', lambda start, reminded, ids=None, title=None:
                        asked.append((start, reminded, ids, title)) or True)
    monkeypatch.setattr(kodi, 'clock', lambda moment: '15:00')
    kick_off = calendar.timegm((2026, 12, 19, 15, 0, 0))
    channels = {'Sky Sports Main Event': {'channelid': 11, 'label': 'Sky Sports Main Event', 'icon': ''}}
    reminders = {str(kick_off): {'title': 'Napoli v AC Milan', 'ids': ['11']}}
    shows = [{'title': 'Napoli v AC Milan', 'start': kick_off, 'stop': kick_off + 7200,
              'channels': ['Sky Sports Main Event']}]
    card, = sportshub.upcoming_cards(shows, channels, reminders, kick_off - 86400)
    assert asked == [(kick_off, reminders, ['11'], 'Napoli v AC Milan')] and card['reminded'] == '1'
    del asked[:]
    side = lambda name: {'name': name, 'words': sorted(sportshub.words(name)), 'badge': '', 'big_badge': ''}  # noqa
    fixture = {'start': kick_off, 'when': time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(kick_off)),
               'competition': 'Serie A', 'venue': 'Maradona', 'home': side('Napoli'), 'away': side('AC Milan')}
    card, = sportshub.fixture_cards([fixture], shows, channels, reminders, kick_off - 86400)
    assert asked == [(kick_off, reminders, ['11'], 'Napoli v AC Milan')] and card['reminded'] == '1'


def test_the_sports_pass_hands_on_the_reminders_with_their_titles(hub, monkeypatch):
    from resources.lib.silokodi import tvrows
    reminders = {'1000': {'title': 'Napoli v AC Milan', 'ids': ['11']}}
    monkeypatch.setattr(tvrows, 'load_reminders', lambda path=None: reminders)
    handed = []
    monkeypatch.setattr(sportshub, 'upcoming_cards', lambda shows, by_name, reminded, now, skip=():
                        handed.append(reminded) or [])
    sportshub.gather()
    assert handed == [reminders]
