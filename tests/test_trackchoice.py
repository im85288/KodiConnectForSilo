# -*- coding: utf-8 -*-
"""The info page's Audio and Subtitles buttons (trackchoice.py and its commands)."""
from resources.lib.silokodi import commands, trackchoice
from resources.lib.silokodi.api import ApiError

VERSION = {
    'file_id': 7, 'resolution': '2160p', 'effective_audio_track_index': 0,
    'audio_tracks': [
        {'language': 'eng', 'codec': 'truehd', 'channels': 8, 'layout': '7.1', 'title': 'Dolby Atmos',
         'default': True},
        {'language': 'eng', 'codec': 'ac3', 'channels': 2, 'layout': 'stereo', 'title': 'Commentary'},
        {'language': 'fre', 'codec': 'eac3', 'channels': 6, 'layout': '5.1'},
    ],
    'subtitle_tracks': [
        # Silo leaves out an embedded track's index 0.
        {'language': 'eng', 'codec': 'subrip', 'default': True},
        {'index': 5, 'language': 'eng', 'codec': 'subrip', 'hearing_impaired': True, 'title': 'English SDH'},
        {'index': 6, 'language': 'eng', 'codec': 'subrip', 'forced': True},
        {'language': 'fre', 'codec': 'subrip', 'external': True, 'file_name': 'Film.fr.srt'},  # no index: not offered
        {'index': 20, 'language': 'spa', 'codec': 'subrip', 'external': True, 'file_name': 'Film.es.srt'},
    ],
}
FILM = {'content_id': 'movie-1', 'type': 'movie', 'versions': [VERSION]}
EPISODE = {'content_id': 'ep-1', 'type': 'episode', 'series_id': 'series-9', 'versions': [VERSION]}


def test_a_choice_is_kept_for_the_series_or_the_film():
    assert trackchoice.pref_key(EPISODE) == 'series-9'
    assert trackchoice.pref_key(FILM) == 'movie-1'


def test_the_audio_list_is_auto_then_each_track():
    options, current = trackchoice.audio_options(VERSION, None)
    assert [o['id'] for o in options] == ['auto', '0', '1', '2']
    assert options[0]['detail'] == 'Now English · TrueHD Atmos · 7.1'
    # Atmos in the label, so the title says nothing more.
    assert options[1] == {'id': '0', 'label': 'English · TrueHD Atmos · 7.1', 'detail': ''}
    assert options[2] == {'id': '1', 'label': 'English · AC3 · 2.0', 'detail': 'Commentary'}
    assert options[3]['label'] == 'French · EAC3 · 5.1' and options[3]['detail'] == ''
    assert current == 'auto'
    assert trackchoice.audio_options(VERSION, {'audio_track_index': 2, 'audio_language': 'fre'})[1] == '2'
    # An index past the file's tracks: the track in its language.
    assert trackchoice.audio_options(VERSION, {'audio_track_index': 9, 'audio_language': 'fre'})[1] == '2'


def test_an_audio_title_keeps_only_what_the_label_does_not_say():
    def detail(title):
        return trackchoice.audio_options({'audio_tracks': [{'language': 'eng', 'codec': 'eac3', 'channels': 6,
                                                            'title': title}]}, None)[0][1]['detail']
    assert detail('ATSC A/52B (AC-3, E-AC-3)') == ''
    assert detail('AAC (Advanced Audio Coding)') == ''
    assert detail('English DD+ 5.1') == ''
    assert detail('Track 2') == ''
    assert detail('Commentary by Isaac') == 'Commentary by Isaac'
    assert detail('Descriptive Audio (E-AC-3 5.1)') == 'Descriptive Audio'


def test_the_subtitle_list_is_auto_off_then_each_track_that_can_be_chosen():
    options, current = trackchoice.subtitle_options(VERSION, None)
    assert [o['id'] for o in options] == ['auto', 'off', '0', '5', '6', '20']
    assert [o['label'] for o in options[2:]] == ['English', 'English · SDH', 'English · Forced', 'Spanish']
    assert options[5]['detail'] == 'SRT · External' and options[2]['detail'] == 'SRT'
    zh = trackchoice.subtitle_options({'subtitle_tracks': [{'index': 3, 'language': 'zh', 'codec': 'hdmv_pgs_subtitle',
                                                            'title': 'Chinese (Mandarin Traditional)'}]}, None)[0][2]
    assert zh['label'] == 'Chinese' and zh['detail'] == 'Chinese (Mandarin Traditional) · PGS'
    assert current == 'auto'
    off = {'subtitle_mode': 'off', 'subtitle_track_index': -1}
    assert trackchoice.subtitle_options(VERSION, off)[1] == 'off'
    sdh = {'subtitle_mode': 'always', 'subtitle_language': 'eng', 'subtitle_track_index': 5,
           'track_signature': {'language': 'eng', 'hearing_impaired': True}}
    assert trackchoice.subtitle_options(VERSION, sdh)[1] == '5'
    # Saved on another episode, whose indexes differ: the likest track here.
    forced = {'subtitle_mode': 'always', 'subtitle_language': 'eng', 'subtitle_track_index': 3,
              'track_signature': {'language': 'eng', 'forced': True}}
    assert trackchoice.subtitle_options(VERSION, forced)[1] == '6'
    assert trackchoice.subtitle_options(VERSION, {'subtitle_language': 'jpn', 'subtitle_track_index': 2})[1] == 'auto'


def test_the_bodies_are_the_ones_silos_apps_send():
    assert trackchoice.audio_body(VERSION, '1') == {
        'audio_track_index': 1, 'audio_language': 'eng',
        'track_signature': {'language': 'eng', 'title': 'Commentary', 'embedded_title': '', 'codec': 'ac3',
                            'layout': 'stereo', 'channels': 2, 'default': False}}
    assert trackchoice.audio_body(VERSION, 'auto') is None and trackchoice.audio_body(VERSION, '3') is None
    assert trackchoice.subtitle_body(VERSION, 'off') == {
        'subtitle_language': '', 'subtitle_track_index': -1, 'external_subtitle_path': '', 'subtitle_mode': 'off'}
    assert trackchoice.subtitle_body(VERSION, '0') == {
        'subtitle_language': 'eng', 'subtitle_track_index': 0, 'external_subtitle_path': '',
        'subtitle_mode': 'always',
        'track_signature': {'source': 'embedded', 'language': 'eng', 'codec': 'subrip', 'label': '',
                            'forced': False, 'hearing_impaired': False}}
    external = trackchoice.subtitle_body(VERSION, '20')
    assert external['external_subtitle_path'] == 'Film.es.srt' and external['track_signature']['source'] == 'external'
    assert 'show_forced_subtitles' not in external
    assert trackchoice.subtitle_body(VERSION, 'auto') is None


class Client(object):
    def __init__(self, item, prefs=None):
        self.the_item, self.prefs, self.calls = item, dict(prefs or {}), []

    def item(self, content_id):
        return self.the_item

    def get(self, path, **params):
        if path not in self.prefs:
            raise ApiError(404, 'not_found', 'none')
        return self.prefs[path]

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        return {}


def host(client):
    return type('S', (), {'client': client})()


def test_the_tracks_command_lists_the_file_play_would_start(monkeypatch):
    monkeypatch.setattr(commands.kodi, 'setting', lambda key: '2160p')
    client = Client(EPISODE, {'/audio-prefs/series-9': {'audio_track_index': 2, 'audio_language': 'fre'}})
    answer = commands.handle(host(client), 'tracks', {'kind': 'audio', 'id': 'ep-1'})
    assert answer['current'] == '2' and answer['key'] == 'series-9' and answer['series'] is True
    answer = commands.handle(host(client), 'tracks', {'kind': 'subtitles', 'id': 'ep-1'})
    assert answer['current'] == 'auto' and answer['options'][1]['id'] == 'off'


def test_choosing_saves_on_silo_and_auto_forgets(monkeypatch):
    monkeypatch.setattr(commands.kodi, 'setting', lambda key: '2160p')
    client = Client(FILM, {'/subtitle-prefs/movie-1': {'subtitle_mode': 'off', 'subtitle_track_index': -1}})
    assert commands.handle(host(client), 'track_set', {'kind': 'audio', 'id': 'movie-1', 'choice': '2'}) == \
        {'line': 'French · EAC3 · 5.1'}
    assert commands.handle(host(client), 'track_set', {'kind': 'subtitles', 'id': 'movie-1', 'choice': 'auto'}) == \
        {'line': ''}
    # Auto with nothing stored: nothing to forget.
    commands.handle(host(client), 'track_set', {'kind': 'audio', 'id': 'movie-1', 'choice': 'auto'})
    assert [(m, p) for m, p, _ in client.calls] == [('PUT', '/audio-prefs/movie-1'),
                                                  ('DELETE', '/subtitle-prefs/movie-1')]


def test_the_info_line_shows_the_stored_choices(monkeypatch):
    monkeypatch.setattr(commands.kodi, 'setting', lambda key: '2160p')
    client = Client(FILM, {'/subtitle-prefs/movie-1': {'subtitle_mode': 'off', 'subtitle_track_index': -1}})
    assert commands.track_lines(host(client), FILM) == {'audio': '', 'subtitles': 'Off'}
