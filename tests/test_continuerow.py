# -*- coding: utf-8 -*-
"""Home's Continue Watching with BBC iPlayer's and YouTube's cards (continuerow.py)."""
import time

from resources.lib.silokodi import continuerow
from resources.lib.silokodi.sync import home_row_items

IPLAYER = ('plugin://plugin.video.iplayerwww/?url=https%3A%2F%2Fwww.bbc.co.uk%2Fiplayer%2Fepisode%2Fm0026abc'
           '&mode=202&name=Vigil&resume_time=600&total_time=3600')


def test_each_source_s_videos_have_a_key_and_nothing_else_does():
    assert continuerow.source_key('plugin://plugin.video.youtube/play/?v=XS18_d8uk3U') == 'youtube:XS18_d8uk3U'
    assert continuerow.source_key('plugin://plugin.video.youtube/play/?video_id=XS18_d8uk3U') == 'youtube:XS18_d8uk3U'
    assert continuerow.source_key(IPLAYER) == 'iplayer:m0026abc'
    for other in ('', 'pvr://channels/tv/1.pvr', '/storage/films/a.mkv',
                  'plugin://plugin.video.youtube/browse/?id=FEhistory'):
        assert continuerow.source_key(other) == ''


def test_a_start_is_noted_and_playing_again_brings_back_a_removed_video(tmp_path):
    assert continuerow.note_started('plugin://plugin.video.youtube/play/?v=abcdefgh', str(tmp_path), now=1000)
    assert not continuerow.note_started('/storage/films/a.mkv', str(tmp_path), now=1001)
    continuerow.hide_youtube('abcdefgh', str(tmp_path))
    assert continuerow.load(str(tmp_path)) == {'played': {'youtube:abcdefgh': 1000}, 'hidden': ['abcdefgh']}
    continuerow.note_started('plugin://plugin.video.youtube/play/?v=abcdefgh', str(tmp_path), now=2000)
    assert continuerow.load(str(tmp_path)) == {'played': {'youtube:abcdefgh': 2000}, 'hidden': []}


def test_old_play_times_are_forgotten(tmp_path):
    continuerow.note_started(IPLAYER, str(tmp_path), now=1000)
    continuerow.note_started('plugin://plugin.video.youtube/play/?v=abcdefgh', str(tmp_path),
                             now=1000 + continuerow.FORGET + 1)
    assert list(continuerow.load(str(tmp_path))['played']) == ['youtube:abcdefgh']


def entry(video, position, total, **more):
    found = {'file': 'plugin://plugin.video.youtube/play/?v=%s' % video, 'label': 'Video ' + video,
             'resume': {'position': position, 'total': total}, 'art': {'thumb': 't', 'fanart': 'f'}}
    found.update(more)
    return found


def test_only_youtube_videos_part_way_through_are_kept():
    listing = {'files': [entry('started01', 190, 612, studio=['Newcastle United']), entry('unwatched', 0, 0),
                         entry('justpeek1', 5, 3000), entry('nearlyend', 590, 612), entry('hiddenone', 300, 600),
                         {'file': 'plugin://plugin.video.youtube/browse/?id=FEx', 'label': 'More'}]}
    items = continuerow.youtube_items(listing, hidden={'hiddenone'})
    assert [i['id'] for i in items] == ['started01']
    card = continuerow.youtube_card(items[0])
    assert card['card.sub'] == 'Newcastle United' and card['left'] == '7 min left' and card['percent'] == '31'
    assert card['tv.play'] == 'plugin://plugin.video.kodiconnectforsilo/?mode=youtube&id=started01&at=190'
    assert card['tv.logo'] == continuerow.YOUTUBE_LOGO and card['key'] == 'youtube:started01'


def test_the_row_goes_by_when_each_was_last_watched():
    silo = [({'n': 'pilot'}, 900), ({'n': 'next ep'}, None), ({'n': 'dead ringer'}, 700), ({'n': 'old'}, 100)]
    extras = [{'n': 'iplayer', 'key': 'iplayer:a'}, {'n': 'youtube', 'key': 'youtube:b'},
              {'n': 'phone', 'key': 'youtube:c'}]
    played = {'iplayer:a': 1000, 'youtube:b': 800}
    row = continuerow.merge(silo, extras, played, 20)
    # Newest first; Silo's next episode stays after the title before it; no time here: after Silo's.
    assert [c['n'] for c in row] == ['iplayer', 'pilot', 'next ep', 'youtube', 'dead ringer', 'old', 'phone']
    assert len(continuerow.merge(silo, extras, played, 3)) == 3


def test_kodi_s_own_last_played_counts_too():
    row = continuerow.merge([({'n': 'film'}, 500), ({'n': 'old'}, 100)],
                            [{'n': 'yt', 'key': 'youtube:x', 'played': 300},
                             {'n': 'ip', 'key': 'iplayer:y', 'played': 50}], {'iplayer:y': 900}, 20)
    assert [c['n'] for c in row] == ['ip', 'film', 'yt', 'old']


def test_kodi_s_last_played_is_read(monkeypatch):
    answers = {'plugin://plugin.video.youtube/play/?v=abcdefgh': {'filedetails': {'lastplayed': '2026-12-14 20:01:48'}}}
    monkeypatch.setattr(continuerow.kodi, 'jsonrpc', lambda method, **p: answers.get(p['file']) or {})
    cards = continuerow.with_times([{'key': 'youtube:abcdefgh'}, {'key': 'iplayer:m1', 'path': 'plugin://x'}])
    assert cards[0]['played'] and cards[1]['played'] is None


def test_an_unstarted_next_episode_first_stays_first():
    row = continuerow.merge([({'n': 'next'}, None), ({'n': 'film'}, 500)], [{'n': 'yt', 'key': 'youtube:x'}],
                            {'youtube:x': 600}, 20)
    assert [c['n'] for c in row] == ['next', 'yt', 'film']


def test_silo_s_times_are_read():
    assert continuerow.epoch('2026-12-13T09:06:55.000Z') == 1797152815
    assert continuerow.epoch('') is None and continuerow.epoch(None) is None


def test_continue_watching_s_items_carry_when_they_were_watched():
    class Db(object):
        def get(self, content_id):
            return {'kind': 'episode', 'kodi_id': 5, 'content_id': content_id}
    page = {'section_type': 'continue_watching',
            'items': [{'content_id': 'a', 'type': 'episode', 'progress_updated_at': '2026-12-13T09:06:55.000Z'},
                      {'content_id': 'b', 'type': 'episode'}]}
    assert [i.get('updated') for i in home_row_items(page, 'x', Db())] == ['2026-12-13T09:06:55.000Z', None]


def test_extras_show_only_the_sources_switched_on(monkeypatch, tmp_path):
    monkeypatch.setattr(continuerow.kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(continuerow.kodi, 'setting_bool', lambda key: key == 'continue_youtube')
    extras = continuerow.Extras(lambda: None, lambda: False)
    extras.read_at = 10 ** 12  # read just now: no read started
    extras.cards = {'iplayer': [{'n': 'i'}], 'youtube': [{'n': 'y'}]}
    assert extras.current() == [{'n': 'y'}]


def test_a_home_iplayer_card_s_menu_offers_remove(monkeypatch):
    from resources.lib.silokodi import iplayer, options
    shown = {}
    monkeypatch.setattr(options, 'publish', lambda values, found, labels=None: shown.update(found=found))
    monkeypatch.setattr(iplayer, 'programme_of', lambda path: '')
    card = continuerow.iplayer_card({'title': 'Vigil', 'left': '45 mins left', 'path': IPLAYER, 'plot': '',
                                     'programme': 'p0vigil', 'position': 600, 'total': 3600, 'picture': 'p'})
    # Home has no tv.iplayer field: the programme comes in the card's play address.
    assert options.open_iplayer_card({'tv.play': card['tv.play'], 'card.title': 'Vigil', 'left': card['left']})
    assert 'remove_iplayer' in shown['found']


def test_a_list_s_missing_times_come_from_its_neighbours():
    assert continuerow.fill_times([None, 900, None, None, 500, None]) == [900, 900, 900, 900, 500, None]
    assert continuerow.fill_times([None, None]) == [None, None]


def test_iplayer_s_next_episodes_are_kept_and_go_by_their_programme(monkeypatch):
    monkeypatch.setattr(continuerow, 'last_played', lambda path: None)
    items = [{'title': 'MasterChef: The Professionals', 'left': 'next episode', 'path': IPLAYER.replace('m0026abc', 'm0nextmc'),
              'plot': '', 'programme': 'p0mc', 'position': 0, 'total': 0, 'picture': 'p'},
             {'title': 'Blue Planet III', 'left': '45 min left', 'path': IPLAYER, 'plot': '', 'programme': 'p0bp',
              'position': 785, 'total': 3505, 'picture': 'p'},
             {'title': 'Time', 'left': 'next episode', 'path': IPLAYER.replace('m0026abc', 'm0time01'), 'plot': '',
              'programme': 'p0time', 'position': 0, 'total': 0, 'picture': 'p'}]
    # MasterChef's last episode was played here at 900 (its next one has no time of its own).
    played = {'iplayer:m0lastmc': 900, 'youtube:x': 950}
    cards = continuerow.iplayer_cards(items, played, programme_of={'m0lastmc': 'p0mc'}.get)
    assert [c['card.title'] for c in cards] == ['MasterChef: The Professionals', 'Blue Planet III', 'Time']
    assert [c['played'] for c in cards] == [900, None, None]
    assert cards[0]['left'] == 'Next episode' and cards[0]['percent'] == ''


def test_youtube_keeps_only_a_few_fresh_videos():
    now = 10 ** 6
    cards = [{'key': 'youtube:%d' % n, 'played': now - n * 86400} for n in range(6)]
    kept = continuerow.recent_youtube(cards, {'youtube:5': now - 60}, now)
    assert [c['key'] for c in kept] == ['youtube:0', 'youtube:1', 'youtube:2']
    assert continuerow.recent_youtube([{'key': 'youtube:old', 'played': None}], {}, now) == []


def test_kodi_s_own_iplayer_plays_are_read(tmp_path):
    import sqlite3
    path = str(tmp_path / 'MyVideos131.db')
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE files (strFilename TEXT, lastPlayed TEXT)')
    db.executemany('INSERT INTO files VALUES (?, ?)', [
        (IPLAYER, '2026-12-15 22:40:10'), (IPLAYER.replace('resume_time=600', 'resume_time=0'), '2026-12-14 20:00:00'),
        ('plugin://plugin.video.youtube/play/?v=abcdefgh', '2026-12-16 10:00:00'), ('/films/a.mkv', None)])
    db.commit()
    db.close()
    found = continuerow.kodi_iplayer_plays(path)
    assert list(found) == ['iplayer:m0026abc']
    assert found['iplayer:m0026abc'] == time.mktime((2026, 12, 15, 22, 40, 10, 0, 0, -1))
