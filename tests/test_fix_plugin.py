# -*- coding: utf-8 -*-
"""The plugin's fixes from the December 2026 review: one rule for a show's
next episode, the guide read once per programme for the restart row, and
the rest (each test says which)."""
import time

from resources.lib.silokodi import kodi, plugin, shuffle


def episode(episodeid, season, number, playcount=0, **extra):
    return dict({'episodeid': episodeid, 'season': season, 'episode': number, 'playcount': playcount,
                 'file': 'plugin://x/?id=e%d' % episodeid}, **extra)


def guide_time(epoch):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(epoch))


def test_a_shows_play_starts_its_first_unwatched_episode_specials_aside():
    episodes = [episode(1, 1, 1, 1), episode(2, 1, 2), episode(3, 0, 1), episode(4, 2, 1)]
    assert shuffle.show_next(episodes)['episodeid'] == 2
    assert shuffle.show_next([dict(e, playcount=1) for e in episodes])['episodeid'] == 1  # all watched: the first
    assert shuffle.show_next([episode(3, 0, 1)]) is None  # only specials


def test_audio_and_subtitles_read_the_episode_play_starts(monkeypatch):
    """Not one being watched again, nor a part-watched special: Play starts
    the first unwatched episode (play_item, Skyline's Play button)."""
    episodes = [episode(1, 1, 1, 1, resume={'position': 300}), episode(2, 1, 2),
                episode(3, 0, 1, resume={'position': 60})]
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: {'episodes': [dict(e) for e in episodes]})
    assert plugin.next_episode_file(7) == 'plugin://x/?id=e2'
    episodes = [episode(1, 1, 1, 1), episode(2, 1, 2, 1)]
    assert plugin.next_episode_file(7) == 'plugin://x/?id=e1'  # all watched: its first
    episodes = [episode(3, 0, 1)]
    assert plugin.next_episode_file(7) == 'plugin://x/?id=e3'  # only specials: still a file to read
    episodes = []
    assert plugin.next_episode_file(7) == ''


def test_the_playing_channel_is_tvrows_own(monkeypatch):
    from resources.lib.silokodi import tvrows
    monkeypatch.setattr(tvrows, 'playing_channel', lambda: 42)
    assert plugin.playing_channel() == 42


def test_the_programme_just_ended_comes_from_the_channels_guide(monkeypatch):
    start = 1_800_000_000
    monkeypatch.setattr(plugin, '_ended', {})
    guide = [{'title': 'Earlier', 'starttime': guide_time(start - 7200), 'endtime': guide_time(start - 3600)},
             {'title': 'Just ended', 'starttime': guide_time(start - 3600), 'endtime': guide_time(start + 30)},
             {'title': 'On now', 'starttime': guide_time(start), 'endtime': guide_time(start + 3600)}]
    asked = []

    def jsonrpc(method, **params):
        asked.append((method, params['channelid']))
        return {'broadcasts': [dict(b) for b in guide]}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    assert plugin.ended_before({'channelid': 9}, start)['title'] == 'Just ended'
    assert asked == [('PVR.GetBroadcasts', 9)]
    assert plugin.ended_before({'channelid': 9}, start + 600) is None  # a gap in the guide


def test_the_restart_row_reads_a_channels_guide_once_per_programme(monkeypatch):
    """The service rebuilds the row each minute; the programme that ended as
    the one on now started can't change, so its guide is read once."""
    start = 1_800_000_000
    monkeypatch.setattr(plugin, '_ended', {})
    reads = []

    def jsonrpc(method, **params):
        if method == 'PVR.GetBroadcasts':
            reads.append(params['channelid'])
            return {'broadcasts': [{'title': 'Before', 'starttime': guide_time(start - 3600),
                                    'endtime': guide_time(start)}]}
        if method == 'PVR.GetChannels':
            return {'channels': [{'channelid': 9, 'label': 'Sky Sports', 'hasarchive': True, 'channelnumber': 1,
                                  'broadcastnow': {'title': 'Now', 'starttime': guide_time(start),
                                                   'endtime': guide_time(start + 3600)}}]}
        return {}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    monkeypatch.setattr(kodi, 'get_property', lambda key: '')
    monkeypatch.setattr(plugin.channels, 'last_watched', lambda: {})
    for minute in range(5):
        cards = plugin.restart_cards(now=start + 60 * minute + 1)
        assert [card['title'] for card in cards] == ['Before']
    assert reads == [9]
    assert 'minutes' not in cards[0]  # Skyline no longer shows it
    assert [card['title'] for card in plugin.restart_cards(now=start + plugin.RESTART_AFTER + 1)] == ['Now']
    assert plugin._ended == {}  # past the programme's first minutes: forgotten


def test_a_gap_in_the_guide_is_read_again(monkeypatch):
    """Not kept: just after Kodi starts, the guide may still be loading."""
    start = 1_800_000_000
    monkeypatch.setattr(plugin, '_ended', {})
    guide = []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: {'broadcasts': [dict(b) for b in guide]})
    channel = {'channelid': 9}
    assert plugin.ended_before(channel, start) is None and plugin._ended == {}
    guide.append({'title': 'Before', 'starttime': guide_time(start - 3600), 'endtime': guide_time(start)})
    assert plugin.ended_before(channel, start)['title'] == 'Before'
    del guide[:]
    assert plugin.ended_before(channel, start)['title'] == 'Before'  # kept once found


def test_marking_a_show_writes_only_the_episodes_that_change_and_clears_resume_points(monkeypatch):
    episodes = [{'episodeid': 1, 'playcount': 2, 'resume': {'position': 0}},
                {'episodeid': 2, 'playcount': 0, 'resume': {'position': 600}},
                {'episodeid': 3, 'playcount': 0, 'resume': {'position': 0}},
                {'episodeid': 4, 'playcount': 1, 'resume': {'position': 120}}]
    written = []

    def jsonrpc(method, **params):
        if method == 'VideoLibrary.GetEpisodes':
            assert params == {'tvshowid': 5, 'properties': ['playcount', 'resume']}
            return {'episodes': episodes}
        written.append((params['episodeid'], params['playcount'], params['resume']))
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    plugin.mark('tvshow', '5', 'watched')
    assert written == [(2, 1, {'position': 0, 'total': 0}), (3, 1, {'position': 0, 'total': 0}),
                       (4, 1, {'position': 0, 'total': 0})]  # the first was watched already: its count stays
    del written[:]
    plugin.mark('tvshow', '5', 'unwatched')
    assert [w[:2] for w in written] == [(1, 0), (2, 0), (4, 0)]


def test_a_shows_page_finds_its_silo_id_in_the_details_it_already_has(monkeypatch):
    """No second GetTVShowDetails for the show's folder."""
    from resources.lib.silokodi import infotrail
    show = {'tvshowid': 268, 'title': 'Slow Horses', 'cast': [], 'episode': 24, 'watchedepisodes': 6,
            'file': 'plugin://plugin.video.kodiconnectforsilo/tvshows/series-9/'}
    item, asked, calls = Item(), [], []
    monkeypatch.setattr(plugin, 'details_of', lambda kind, dbid, extra=(): (dict(show), None))
    monkeypatch.setattr(plugin, 'library_item', lambda kind, dbid, cached=None: (
        'videodb://tvshows/titles/268/', item, True))
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: asked.append(query['id']) or {})
    monkeypatch.setattr(plugin.kodi, 'jsonrpc', lambda method, **params: calls.append(method))
    monkeypatch.setattr(plugin, 'info_lists', lambda *args: None)
    monkeypatch.setattr(plugin.xbmcgui, 'Window', Window)
    monkeypatch.setattr(infotrail, 'shown', lambda *args: None)
    monkeypatch.setattr(plugin.xbmcgui, 'Dialog', lambda: type('D', (), {'info': lambda self, li: None})())
    plugin.info('tvshow', '268')
    assert asked == ['series-9'] and item.props['silo.content_id'] == 'series-9'
    assert 'VideoLibrary.GetTVShowDetails' not in calls


class Item(object):
    def __init__(self):
        self.props = {}

    def setProperty(self, key, value):
        self.props[key] = value

    def setProperties(self, values):
        self.props.update(values)

    def setPath(self, path):
        pass


class Window(object):
    def __init__(self, *args):
        pass

    def clearProperty(self, key):
        pass


# ----- tokens: only the service refreshes, and only once for a refused token -----

class FakeResponse(object):
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body
        self.content = b'' if body is None else b'{}'

    def json(self):
        return self._body


def signed_in_store(tmp_path, token='old'):
    from resources.lib.silokodi.store import Store
    store = Store(str(tmp_path))
    store.update(server_url='https://silo.test', access_token=token, refresh_token='r1',
                 access_expires_at=time.time() + 3600, profile_id='p1')
    return store


def test_a_refused_token_another_request_already_replaced_isnt_refreshed_again(tmp_path):
    """The service's threads ask Silo at once: when Silo refuses the token they
    all sent, the first to get here refreshes and the rest use its tokens."""
    from resources.lib.silokodi.api import SiloClient
    store = signed_in_store(tmp_path)
    sent = []

    class Session(object):
        def request(self, method, url, headers=None, **kwargs):
            sent.append((method, url.rsplit('/', 1)[-1], headers.get('Authorization')))
            if headers.get('Authorization') == 'Bearer old':
                store.update(access_token='fresh')  # another thread refreshed while this one waited
                return FakeResponse(401, {})
            return FakeResponse(200, {'items': []})

        def post(self, url, **kwargs):
            raise AssertionError('refreshed a second time')
    client = SiloClient(store, '0.1.0', 'Living room')
    client.session = Session()
    assert client.get('/libraries') == {'items': []}
    assert sent == [('GET', 'libraries', 'Bearer old'), ('GET', 'libraries', 'Bearer fresh')]


def test_a_refused_token_still_current_is_refreshed(tmp_path):
    from resources.lib.silokodi.api import SiloClient
    store = signed_in_store(tmp_path)
    posted = []

    class Session(object):
        def post(self, url, json=None, **kwargs):
            posted.append(json)
            return FakeResponse(200, {'access_token': 'new', 'refresh_token': 'r2', 'expires_in': 900})
    client = SiloClient(store, '0.1.0', 'Living room')
    client.session = Session()
    client.refresh(force=True, refused='old')
    assert posted == [{'refresh_token': 'r1'}] and store.get('access_token') == 'new'


def test_the_service_gives_the_plugin_a_token_with_ten_minutes_left(tmp_path):
    from resources.lib.silokodi import commands
    from resources.lib.silokodi.api import SiloClient
    store = signed_in_store(tmp_path)
    store.update(access_expires_at=time.time() + 300)  # fine for the service's own requests

    class Session(object):
        def post(self, url, json=None, **kwargs):
            return FakeResponse(200, {'access_token': 'new', 'refresh_token': 'r2', 'expires_in': 900})
    client = SiloClient(store, '0.1.0', 'Living room')
    client.session = Session()
    service = type('Service', (), {'client': client})()
    assert commands.handle(service, 'fresh_token', {}) == {'ok': True}
    assert store.get('access_token') == 'new'
    assert commands.handle(service, 'fresh_token', {}) == {'ok': True}  # 900 s left: kept


def test_switching_profile_doesnt_refresh_in_the_plugin(monkeypatch, tmp_path):
    from resources.lib.silokodi import auth
    signed_in_store(tmp_path)
    asked, clients, notes = [], [], []
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(kodi, 'notify', notes.append)
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: asked.append(path) or answers.get(path, {}))
    monkeypatch.setattr(auth, 'choose_profile', lambda store, client, switching=False: clients.append(client))
    answers = {}
    plugin.switch_profile()
    assert asked[0] == 'command/fresh_token' and clients[0].can_refresh is False
    answers['command/fresh_token'] = {'error': 'The service did not answer'}
    del asked[:], clients[:]
    plugin.switch_profile()
    assert asked == ['command/fresh_token'] and clients == [] and notes == ['The service did not answer']


def test_a_profile_switch_keeps_the_tokens_the_service_saved_meanwhile(monkeypatch, tmp_path):
    from resources.lib.silokodi import auth
    from resources.lib.silokodi.store import Store
    plugins = signed_in_store(tmp_path)
    Store(str(tmp_path)).update(access_token='refreshed', refresh_token='r2')  # the service, during the choice

    class Client(object):
        def profiles(self):
            return [{'id': 'p1', 'name': 'Ian'}, {'id': 'p2', 'name': 'Aurora'}]

    monkeypatch.setattr(auth.xbmcgui, 'Dialog', lambda: type('D', (), {'select': lambda self, *a, **k: 1})())
    assert auth.choose_profile(plugins, Client(), switching=True) is True
    saved = Store(str(tmp_path))
    assert saved.get('profile_id') == 'p2' and saved.get('refresh_token') == 'r2'
    assert saved.get('access_token') == 'refreshed'


# ----- an info page's and a card menu's Silo lookups, asked at once -----

def test_an_info_pages_silo_lookups_are_asked_at_once(monkeypatch):
    """Each waits for the others: asked one after another, the first would wait in vain."""
    import threading
    import requests
    from resources.lib.silokodi import commands
    from resources.lib.silokodi.api import ApiError
    version = {'file_id': 7, 'resolution': '1080p', 'subtitle_tracks': [],
               'audio_tracks': [{'language': 'eng', 'codec': 'ac3', 'channels': 6, 'layout': '5.1'}]}
    film = {'content_id': 'movie-1', 'type': 'movie', 'versions': [version]}
    together = threading.Barrier(5, timeout=5)  # Also in, both track choices, watchlist, rating

    class Client(object):
        def item(self, content_id):
            return film

        def get(self, path, **params):
            together.wait()
            if path == '/audio-prefs/movie-1':
                return {'audio_track_index': 0, 'audio_language': 'eng'}
            raise ApiError(404, 'not_found', 'none stored')

        def in_watchlist(self, content_id):
            together.wait()
            return True

        def rating(self, content_id):
            together.wait()
            raise requests.ConnectionError('unreachable')  # the page goes without it, as before

    class Service(object):
        client = Client()

        def offer_theme(self, item):
            pass

        def also_in(self, content_id):
            together.wait()
            return [{'title': 'Mendes'}]
    monkeypatch.setattr(commands.kodi, 'setting', lambda key: '1080p')
    answer = commands.handle(Service(), 'tint', {'id': 'movie-1', 'also_in': '1', 'tracks': '1'})
    assert answer['also_in'] == [{'title': 'Mendes'}] and answer['watchlist'] == 'true' and answer['rating'] == ''
    assert answer['tracks']['audio'] and answer['tracks']['subtitles'] == ''


def test_a_cards_menu_asks_silo_at_once_and_still_fails_as_one(monkeypatch):
    import threading
    from resources.lib.silokodi import commands
    from resources.lib.silokodi.api import ApiError
    together = threading.Barrier(3, timeout=5)
    refuse = []

    class Client(object):
        def in_watchlist(self, content_id):
            together.wait()
            return False

        def rating(self, content_id):
            together.wait()
            if refuse:
                raise ApiError(503, 'unavailable', 'Silo is down')
            return 8

        def not_interested(self, content_id):
            together.wait()
            return False
    row = {'kind': 'movie', 'content_id': 'movie-1'}
    service = type('S', (), {'client': Client(), 'db': type('Db', (), {'by_kodi': lambda self, k, d: row})()})()
    assert commands.handle(service, 'card', {'type': 'movie', 'dbid': '3'}) == \
        {'content_id': 'movie-1', 'watchlist': False, 'rating': 8, 'not_interested': False}
    refuse.append(True)
    monkeypatch.setattr(commands.errors.kodi, 'string', lambda string_id: 'Silo had a problem (error %s).')
    assert commands.handle(service, 'card', {'type': 'movie', 'dbid': '3'}) == \
        {'error': 'Silo had a problem (error 503).'}


# ----- Skyline's keys run without loading the plugin -----

def run_default(monkeypatch, query):
    """default.py as Kodi runs it, for a plugin call with this query (not
    runpy, which puts the script's path in sys.argv[0], Kodi's plugin address)."""
    import os
    import sys
    monkeypatch.setattr(sys, 'argv', ['plugin://plugin.video.kodiconnectforsilo/', '1', query])
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'default.py')
    with open(path) as script:
        exec(compile(script.read(), path, 'exec'), {'__name__': '__main__'})


def test_skylines_keys_run_before_the_plugin_loads(monkeypatch):
    from resources.lib.silokodi import context
    ran, plugin_runs = [], []
    monkeypatch.setitem(context.KEYS, 'homemenu', lambda: ran.append('homemenu'))
    monkeypatch.setattr(context, 'list_info', lambda base: ran.append(('listinfo', base)))
    monkeypatch.setattr(plugin, 'run', plugin_runs.append)
    run_default(monkeypatch, '?mode=homemenu&key=menu')  # the keymap's own address
    run_default(monkeypatch, '?mode=listinfo')
    assert ran == ['homemenu', ('listinfo', 'plugin://plugin.video.kodiconnectforsilo/')] and plugin_runs == []
    run_default(monkeypatch, '?mode=signin')
    assert plugin_runs == [['plugin://plugin.video.kodiconnectforsilo/', '1', '?mode=signin']]


def test_a_key_called_some_other_way_still_runs(monkeypatch):
    from resources.lib.silokodi import context
    assert context.key_mode(['plugin://x/', '1', '?mode=homeback']) == 'homeback'
    assert context.key_mode(['plugin://x/', '1', '?key=menu&mode=homemenu']) == ''
    assert context.key_mode(['plugin://x/', '1', '']) == '' and context.key_mode(['plugin://x/']) == ''
    ran = []
    monkeypatch.setitem(context.KEYS, 'homemenu', lambda: ran.append('homemenu'))
    plugin.run(['plugin://plugin.video.kodiconnectforsilo/', '1', '?key=menu&mode=homemenu'])
    assert ran == ['homemenu']


# ----- the relay: no signed addresses in the log, no way out of a session's path -----

def relay_on_port(tmp_path, log, upstream_url='https://silo.test', **kwargs):
    import socket
    from resources.lib.silokodi.relay import Relay
    from resources.lib.silokodi.syncdb import SyncDB

    class Client(object):
        server_url = upstream_url

        def base_headers(self):
            return {'User-Agent': 'test'}

        def auth_headers(self, profile=True):
            return {'User-Agent': 'test', 'Authorization': 'Bearer t'}

        def ensure_fresh_token(self):
            pass

        def url(self, path):
            return self.server_url + path
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    options = dict(media_allowed=lambda path: 'sess-1' in path)
    options.update(kwargs)
    server = Relay(Client(), SyncDB(str(tmp_path)), lambda content_id: None, lambda query: {},
                   lambda name, query: {}, port=port, log=log, **options)
    server.start()
    return server


def ask_relay(server, path, headers=None):
    """(status, body) for a GET of this exact path (urllib would tidy it)."""
    import http.client
    connection = http.client.HTTPConnection('127.0.0.1', server.port, timeout=10)
    try:
        connection.request('GET', path, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_a_media_path_cant_climb_out_of_the_playback_session(tmp_path):
    from resources.lib.silokodi import relay
    fetched = []
    server = relay_on_port(tmp_path, lambda line: None)
    server.fetch_media = lambda *args: fetched.append(args)
    try:
        for path in ('/media/api/v2/playback/sess-1/../../admin/users',
                     '/media/api/v2/playback/sess-1/%2e%2e/%2E%2E/admin/users',
                     '/media/api/v2/playback/sess-1/%252e%252e/%252e%252e/admin/users',
                     '/media/api/v2/playback/sess-1/..%2f..%2fadmin/users',
                     '/media/api/v2/./admin/users/sess-1'):
            assert ask_relay(server, path)[0] == 403, path
        assert fetched == []
    finally:
        server.stop()
    assert relay.dot_segments('/api/v2/stream/sess-1') is False
    assert relay.dot_segments('/api/v2/playback/sess-1/hls/v1..2/seg%201.ts') is False  # dots inside a name


def test_the_relays_log_and_answers_leave_out_silos_signed_addresses(tmp_path):
    import json
    import requests
    logged = []
    leak = 'Max retries exceeded with url: /api/v2/stream/sess-1?st=SIGNED-SECRET'

    def play(query):
        raise requests.ConnectionError(leak)
    server = relay_on_port(tmp_path, logged.append)
    server.play = play
    try:
        status, body = ask_relay(server, '/play?token=%s&id=1' % server.token)
        assert status == 500 and json.loads(body.decode('utf-8')) == {'error': 'ConnectionError'}

        def fetch(method, path, query, headers):
            raise requests.ConnectionError(leak)
        server.fetch_media = fetch
        broken = type('Response', (), {'status_code': 200, 'headers': {}})()
        assert server.reopen_media('/api/v2/stream/sess-1', 'st=SIGNED-SECRET', {}, broken, 1000) is None

        def refresh_art(content_id):
            raise requests.ConnectionError(leak)
        server.refresh_art = refresh_art
        assert server.fetch_art('movie-1', 'poster') is None
    finally:
        server.stop()
    assert logged == ['Relay error on /play: ConnectionError', 'Relay: reconnecting to Silo failed: ConnectionError',
                      'Could not refresh artwork for movie-1: ConnectionError']


def test_the_relay_asks_silo_for_media_as_is(tmp_path):
    """It copies Silo's bytes to Kodi without their Content-Encoding, so a
    compressed answer (Silo compresses text, a subtitle) would reach Kodi garbled."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    asked = []

    class Silo(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.headers.get('Accept-Encoding'))
            body = b'WEBVTT\n'
            self.send_response(200)
            self.send_header('Content-Type', 'text/vtt')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    upstream = HTTPServer(('127.0.0.1', 0), Silo)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    server = relay_on_port(tmp_path, lambda line: None, upstream_url='http://127.0.0.1:%d' % upstream.server_address[1])
    try:
        status, body = ask_relay(server, '/media/api/v2/playback/sess-1/subtitles/2.vtt',
                                 {'Accept-Encoding': 'deflate, gzip'})  # as Kodi's player asks
        assert (status, body, asked) == (200, b'WEBVTT\n', ['identity'])
    finally:
        server.stop()
        upstream.shutdown()


# ----- a row's log line: its own time in Kodi's JSON-RPC -----

def test_a_rows_log_line_counts_only_its_own_json_rpc_time(monkeypatch):
    """The plugin's Python is reused for the next row; kodi's total runs on."""
    logged = []
    answer = {'title': 'Continue Watching', 'items': [{'type': 'movie', 'kodi_id': 1}]}

    def library_item(kind, kodi_id, shows, cached):
        kodi.JSONRPC_SECONDS[0] += 0.25  # this row's library lookups
        return 'url', Item(), False
    monkeypatch.setattr(kodi, 'JSONRPC_SECONDS', [40.0])  # earlier rows'
    monkeypatch.setattr(kodi, 'log', logged.append)
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: answer)
    monkeypatch.setattr(plugin, 'library_item', library_item)
    monkeypatch.setattr(plugin.xbmcplugin, 'addDirectoryItem', lambda *a, **k: None, raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'setContent', lambda *a: None, raising=False)
    plugin.run(['plugin://x/', '1', '?mode=widget&section=1'])
    assert logged[-1].startswith('Row 1: 1 items') and logged[-1].endswith('(0.25 s in JSON-RPC)')
