# -*- coding: utf-8 -*-
"""Direct paths: Kodi plays a title's file from the viewer's own storage,
where the folder settings put it, and its place goes to Silo's progress sync."""
import json
import os
import re
import time
import types

import pytest

from resources.lib.silokodi import commands, kodi, playback, plugin
from resources.lib.silokodi.service import direct_folders
from resources.lib.silokodi.store import Store
from resources.lib.silokodi.syncdb import SyncDB

from silo_fakes import movie
from test_api_playback import CAPABILITY, Response, client_with, plan

FOLDERS = [('/media/films', 'smb://nas.example/films/'), ('/media', 'nfs://nas.example/export/media')]
SETTINGS = {'max_resolution': '2160p', 'dynamic_range': 'dv', 'direct_paths': True, 'direct_folders': FOLDERS}
HEAT_PATH = 'smb://nas.example/films/Heat (1995)/Heat.mkv'
SAVED = Response(200, {'items': [{'media_item_id': 'movie-1', 'status': 'success'}], 'summary': {}})
DOWN = Response(503, {'title': 'Service Unavailable', 'status': 503, 'detail': 'Silo is starting'})
STRINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'resources', 'language', 'resource.language.en_gb', 'strings.po')


@pytest.fixture
def store(tmp_path):
    signed_in = Store(str(tmp_path))
    signed_in.update(server_url='https://silo.test', access_token='old', refresh_token='r1',
                     access_expires_at=time.time() + 3600, profile_id='p1')
    return signed_in


def heat(**extra):
    """Heat as Silo shows it to its admin: its file's path on the server."""
    item = movie(**extra)
    item['versions'][0].update(file_path='/media/films/Heat (1995)/Heat.mkv', duration=10260,
                               effective_audio_track_index=0,
                               marker_segments=[{'kind': 'credits', 'start_seconds': 9900, 'end_seconds': 10260}])
    return item


def looked_up(item=None):
    return ('GET', '/api/v2/catalog/items/movie-1', Response(200, item or heat()))


CAPABLE = ('GET', '/api/v2/playback/capabilities', Response(200, CAPABILITY))


def direct_manager(store, answers, reachable=True, settings=None, notes=None, ledger=None, log=None):
    client = client_with(store, answers)
    asked = []

    def exists(path):
        asked.append(path)
        return reachable

    manager = playback.PlaybackManager(client, '0.1.0', lambda: dict(SETTINGS, **(settings or {})), log=log,
                                       ledger=ledger, exists=exists, notify=notes.append if notes is not None else None)
    return manager, client, asked


def writes(client):
    return [sent[2]['items'] for sent in client.session.sent if sent[1].endswith('/sync/progress')]


def english(string_id):
    text = open(STRINGS, encoding='utf-8').read()
    return re.search(r'msgctxt "#%d"\nmsgid "(.*)"' % string_id, text).group(1)


@pytest.mark.parametrize('silo_path, folders, want', [
    # The longest folder that holds the file wins.
    ('/media/films/Heat (1995)/Heat.mkv', FOLDERS, HEAT_PATH),
    ('/media/tv/Taskmaster/S01E01.mkv', FOLDERS, 'nfs://nas.example/export/media/tv/Taskmaster/S01E01.mkv'),
    # A folder holds what's in it, not a folder whose name starts the same.
    ('/media/filmsextra/x.mkv', [('/media/films', 'smb://nas.example/films')], None),
    ('/media/films/x.mkv', [('/media/films/', 'smb://nas.example/films')], 'smb://nas.example/films/x.mkv'),
    ('/srv/x.mkv', [('/', '/storage/')], '/storage/srv/x.mkv'),
    # Windows on either side.
    ('/media/films/a/x.mkv', [('/media/films', 'D:\\Films\\')], 'D:\\Films\\a\\x.mkv'),
    ('/media/films/x.mkv', [('/media/films', '\\\\nas\\films')], '\\\\nas\\films\\x.mkv'),
    ('D:\\Media\\Films\\x.mkv', [('D:\\Media', 'smb://nas.example/media')], 'smb://nas.example/media/Films/x.mkv'),
    # A pair filled in on one side only counts for nothing.
    ('/media/films/x.mkv', [('', 'smb://nas.example/'), ('/media/films', ' ')], None),
    ('', FOLDERS, None),
])
def test_a_silo_path_becomes_kodis_through_the_longest_folder_that_holds_it(silo_path, folders, want):
    assert playback.kodi_path(silo_path, folders) == want


def test_a_file_kodi_can_open_plays_directly_without_a_silo_session(store, tmp_path):
    ledger = str(tmp_path / 'open_sessions.json')
    manager, client, asked = direct_manager(store, [looked_up(heat(position_seconds=1325.0)), CAPABLE],
                                            ledger=ledger)
    answer = manager.start('movie-1', resume=True)
    # The fake server refuses anything it wasn't told of: no playback/start went.
    assert answer['url'] == HEAT_PATH and answer['direct'] is True and asked == [HEAT_PATH]
    assert answer['hls'] is False and answer['subtitles'] == [] and answer['start_offset'] == 0
    session = manager.pending
    assert isinstance(session, playback.DirectSession) and session.session_id is None
    # Kodi resumes at its own copy of the resume point; the add-on backs it up a little.
    assert session.resume_to == 1322.0 and session.rewind_target(1325.0) == 1322.0
    # As for the original file streamed: Silo's audio track, the markers, the file for subtitle searches.
    assert session.audio_track == 0 and session.markers == [('credits', 9900.0, 10260.0)]
    assert session.plan['effective_media_file_id'] == '120'
    # Nothing for the relay to let through, nor to end after a crash.
    assert manager.session_ids() == []
    assert json.load(open(ledger)) == []


def test_a_file_kodi_cant_open_streams_from_silo_as_before(store):
    manager, client, asked = direct_manager(store, [looked_up(), CAPABLE,
                                                    ('POST', '/api/v2/playback/start', Response(201, plan()))],
                                            reachable=False)
    answer = manager.start('movie-1')
    assert asked == [HEAT_PATH]
    assert answer['url'] == 'https://silo.test/api/v2/stream/s1?st=signed' and 'direct' not in answer
    assert manager.pending.session_id == 's1'


@pytest.mark.parametrize('settings', [{'direct_paths': False}, {'direct_folders': []},
                                      {'direct_folders': [('/srv/films', 'smb://nas.example/films/')]}])
def test_direct_paths_off_or_no_folder_holding_the_file_streams(store, settings):
    manager, client, asked = direct_manager(store, [looked_up(), CAPABLE,
                                                    ('POST', '/api/v2/playback/start', Response(201, plan()))],
                                            settings=settings)
    assert 'direct' not in manager.start('movie-1')
    assert asked == []


def test_without_file_paths_titles_stream_and_the_viewer_is_told_once(store):
    """Another profile, or an account Silo shows no paths: Silo leaves them out."""
    notes = []
    manager, client, asked = direct_manager(store, [
        looked_up(movie()), CAPABLE, ('POST', '/api/v2/playback/start', Response(201, plan())),
        looked_up(movie()), ('POST', '/api/v2/playback/start', Response(201, plan())),
        ('DELETE', '/api/v2/playback/s1', Response(200, {'outcome': 'stopped'}))], notes=notes)
    manager.start('movie-1')
    manager.start('movie-1')
    assert notes == [playback.NO_FILE_PATH] and asked == []


def test_a_direct_plays_place_goes_to_silos_progress_sync(store):
    manager, client, _ = direct_manager(store, [looked_up(), CAPABLE] + [('POST', '/api/v2/sync/progress', SAVED)] * 3)
    manager.start('movie-1')
    session = manager.on_started()
    manager.on_tick(600, False)
    manager.on_tick(601, False)  # within 10 s of the last: nothing
    manager.on_tick(602, True)  # pausing writes at once
    manager.on_stopped(700)
    place = {'media_item_id': 'movie-1', 'duration_ms': 10260000}
    assert writes(client) == [[dict(place, position_ms=600000)], [dict(place, position_ms=602000)],
                              [dict(place, position_ms=700000)]]
    assert session.stopped and manager.active is None


def test_a_place_silo_misses_as_a_title_stops_goes_with_the_next_start(store):
    log = []
    manager, client, _ = direct_manager(store, [
        looked_up(), CAPABLE, ('POST', '/api/v2/sync/progress', DOWN),
        looked_up(), ('POST', '/api/v2/sync/progress', SAVED)], log=log.append)
    manager.start('movie-1')
    manager.on_started()
    manager.on_stopped(700)
    assert list(manager.unsent) == ['movie-1']
    assert any('Saving the place in movie-1 failed' in line for line in log)
    manager.start('movie-1')
    late = writes(client)[-1]
    # Stamped with when it was taken: Silo keeps whichever of it and a later write is newer.
    assert late[0]['position_ms'] == 700000 and re.match(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$', late[0]['updated_at'])
    assert manager.unsent == {}


def test_after_a_failed_write_a_direct_play_waits_before_trying_again(store, monkeypatch):
    clock = [time.time()]
    monkeypatch.setattr(playback.time, 'time', lambda: clock[0])
    manager, client, _ = direct_manager(store, [looked_up(), CAPABLE, ('POST', '/api/v2/sync/progress', DOWN),
                                                ('POST', '/api/v2/sync/progress', SAVED)])
    manager.start('movie-1')
    session = manager.on_started()
    manager.on_tick(600, False)
    assert session.failing and len(writes(client)) == 1
    clock[0] += 30
    manager.on_tick(630, True)  # neither a pause nor 30 s on tries again
    assert len(writes(client)) == 1
    clock[0] += 31
    manager.on_tick(661, True)
    assert len(writes(client)) == 2 and not session.failing


def test_a_stop_while_silo_isnt_answering_isnt_waited_on(store):
    manager, client, _ = direct_manager(store, [looked_up(), CAPABLE, ('POST', '/api/v2/sync/progress', DOWN)])
    manager.start('movie-1')
    manager.on_started()
    manager.on_tick(600, False)
    manager.on_stopped(640)
    assert len(writes(client)) == 1  # the stop didn't try
    assert manager.unsent['movie-1']['position_ms'] == 640000


def test_a_write_silo_refuses_counts_as_failed(store):
    refused = Response(200, {'items': [{'media_item_id': 'movie-1', 'status': 'failure', 'failure': {
        'type': 'about:blank', 'title': 'Not Found', 'status': 404, 'detail': 'catalog item not found'}}]})
    manager, client, _ = direct_manager(store, [looked_up(), CAPABLE, ('POST', '/api/v2/sync/progress', refused)])
    manager.start('movie-1')
    session = manager.on_started()
    with pytest.raises(playback.ApiError) as raised:
        session.report(600, False)
    assert raised.value.status == 404 and 'catalog item not found' in str(raised.value)


def test_a_subtitle_downloaded_through_silo_brings_the_title_back_on_silos_stream(store, monkeypatch):
    manager, client, _ = direct_manager(store, [
        looked_up(), CAPABLE, looked_up(), ('POST', '/api/v2/playback/start', Response(201, plan())),
        looked_up(), ('DELETE', '/api/v2/playback/s1', Response(200, {'outcome': 'stopped'}))])
    manager.start('movie-1')
    session = manager.on_started()
    opened, downloaded = [], []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: opened.append((method, params)))
    rows = {'movie-1': {'content_id': 'movie-1', 'kind': 'movie', 'kodi_id': 7}}
    service = types.SimpleNamespace(
        playback=manager, db=types.SimpleNamespace(get=rows.get), subtitle_pick=None,
        client=types.SimpleNamespace(download_subtitle=lambda file_id, result: downloaded.append(file_id) or {'id': 9}))
    assert commands.subtitle_get(service, {'result': '{"id": "r1"}'}) == {'subtitle': 9}
    assert downloaded == ['120'] and session.plan['delivery'] == playback.DIRECT
    assert opened == [('Player.Open', {'item': {'movieid': 7}, 'options': {'resume': False}})]
    # Played again: from Silo's stream, which serves the subtitle; then directly again.
    assert 'direct' not in manager.start('movie-1')
    assert manager.start('movie-1')['direct'] is True


class Item(object):
    """xbmcgui.ListItem, noting what the plugin sets."""

    def __init__(self, label='', path='', offscreen=False):
        self.path, self.properties = path, {}

    def setContentLookup(self, value):
        pass

    def setMimeType(self, value):
        pass

    def setSubtitles(self, value):
        self.subtitles = value

    def setProperty(self, key, value):
        self.properties[key] = value


@pytest.mark.parametrize('direct', [True, False])
def test_kodi_looks_for_subtitle_files_beside_a_file_played_directly_only(monkeypatch, direct):
    answer = {'url': HEAT_PATH if direct else 'http://127.0.0.1:57578/media/s1', 'mime_type': '', 'hls': False,
              'start_offset': 0, 'headers': {}, 'subtitles': [], 'title': 'Heat'}
    if direct:
        answer['direct'] = True
    resolved = []
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: answer)
    monkeypatch.setattr(plugin.xbmcgui, 'ListItem', Item)
    monkeypatch.setattr(plugin.xbmcplugin, 'setResolvedUrl', lambda handle, ok, item: resolved.append(item))
    plugin.play(1, {'id': 'movie-1'}, False)
    assert resolved[0].path == answer['url']
    assert ('no-ext-subs-scan' in resolved[0].properties) is not direct


def test_the_folder_settings_leave_out_pairs_not_filled_in(monkeypatch):
    values = {'direct_silo_1': ' /media/films ', 'direct_kodi_1': 'smb://nas.example/films/',
              'direct_silo_2': '/media/tv', 'direct_kodi_2': '', 'direct_kodi_3': 'smb://nas.example/'}
    monkeypatch.setattr(kodi, 'setting', lambda key: values.get(key, ''))
    assert direct_folders() == [('/media/films', 'smb://nas.example/films/')]


def check_service(folder, items, settings=None):
    os.makedirs(str(folder), exist_ok=True)
    db = SyncDB(str(folder))
    for content_id, row in items.items():
        db.put(content_id=content_id, **row['row'])
    looked = {content_id: row['item'] for content_id, row in items.items() if 'item' in row}
    client = types.SimpleNamespace(item=lambda content_id: looked[content_id])
    return types.SimpleNamespace(db=db, client=client, playback_settings=lambda: dict(SETTINGS, **(settings or {})))


def library(file_path=None):
    """A film library with Heat, and a show library with one episode, at file_path's folders."""
    film, episode = heat(), movie('episode-1', 'Pilot', type='episode')
    for item, path in ((film, file_path or '/media/films/Heat (1995)/Heat.mkv'), (episode, '/media/tv/Show/S01E01.mkv')):
        if file_path is False:
            item['versions'][0].pop('file_path', None)
        else:
            item['versions'][0]['file_path'] = path
    return {'movie-1': {'row': {'kind': 'movie', 'library_id': 'films'}, 'item': film},
            'show-1': {'row': {'kind': 'tvshow', 'library_id': 'tv'}},
            'episode-1': {'row': {'kind': 'episode', 'library_id': 'tv', 'parent_id': 'show-1'}, 'item': episode}}


@pytest.fixture
def strings(monkeypatch):
    monkeypatch.setattr(kodi, 'string', english)


def test_the_check_says_kodi_opens_every_file_it_tried(tmp_path, monkeypatch, strings):
    monkeypatch.setattr(kodi, 'file_exists', lambda path: True)
    assert commands.direct_check(check_service(tmp_path, library()), {}) == {
        'lines': ['Kodi opened all 2 files it tried directly.']}


def test_the_check_shows_a_silo_path_no_folder_holds_and_a_file_kodi_cant_open(tmp_path, monkeypatch, strings):
    monkeypatch.setattr(kodi, 'file_exists', lambda path: False)
    service = check_service(tmp_path, library(), {'direct_folders': [('/media/films', 'smb://user:secret@nas.example/films')],
                                                  'direct_paths': False})
    assert commands.direct_check(service, {}) == {'lines': [
        'Kodi opened 0 of the 2 files it tried directly.',
        'No Silo folder setting holds: /media/tv/Show/S01E01.mkv',
        # Without a login typed into the folder.
        "Kodi couldn't open: smb://nas.example/films/Heat (1995)/Heat.mkv",
        'Direct paths are off, so titles still stream.']}


def test_the_check_says_when_silo_shows_no_file_paths_or_there_is_nothing_to_try(tmp_path, strings):
    assert commands.direct_check(check_service(tmp_path / 'a', library(False)), {})['lines'] == [english(30335)]
    assert commands.direct_check(check_service(tmp_path / 'b', {}), {})['lines'] == [english(30339)]
