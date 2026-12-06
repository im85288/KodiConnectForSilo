# -*- coding: utf-8 -*-
"""A multi-episode file (S01E67-E68): Silo lists it as one row since
silo-server #5516, the later episode inside it; the add-on lists every
episode again, so a sync keeps E68 in Kodi's library."""
from resources.lib.silokodi import mapping
from resources.lib.silokodi.api import unfold_episodes


def folded_row():
    return {'content_id': 'episode-tvdb-1-1-67', 'series_id': 'series-tvdb-1', 'season_number': 1,
            'episode_number': 67, 'title': 'Part One', 'overview': 'First half.', 'sort_title': 'Part One',
            'runtime': 22, 'still_url': 'https://silo/still.jpg', 'files': [{'id': 'f1'}],
            'user_data': {'played': True, 'play_count': 1},
            'episode_number_end': 68,
            'spanned_episodes': [{'content_id': 'episode-tvdb-1-1-68', 'episode_number': 68,
                                  'title': 'Part Two', 'overview': 'Second half.'}]}


def test_a_folded_episode_comes_back_as_its_own():
    rows = unfold_episodes([folded_row()])
    assert [r['content_id'] for r in rows] == ['episode-tvdb-1-1-67', 'episode-tvdb-1-1-68']
    second = rows[1]
    assert (second['episode_number'], second['title'], second['overview']) == (68, 'Part Two', 'Second half.')
    # Its video, picture and watch state are the row's: one file plays both.
    assert second['files'] == [{'id': 'f1'}] and second['still_url'] == 'https://silo/still.jpg'
    assert second['user_data'] == {'played': True, 'play_count': 1}
    assert 'sort_title' not in second


def test_the_row_loses_the_folds_fields():
    first = unfold_episodes([folded_row()])[0]
    assert 'spanned_episodes' not in first and 'episode_number_end' not in first


def test_the_rows_fingerprint_is_as_before_the_fold():
    before = dict(folded_row())
    del before['spanned_episodes'], before['episode_number_end']
    assert mapping.details_fingerprint(unfold_episodes([folded_row()])[0]) == mapping.details_fingerprint(before)


def test_single_episodes_are_left_alone():
    rows = [{'content_id': 'e1', 'episode_number': 1}, {'content_id': 'e2', 'episode_number': 2}]
    assert unfold_episodes(rows) == rows


def test_a_part_without_an_id_is_skipped():
    row = folded_row()
    row['spanned_episodes'] = [{'episode_number': 68, 'title': 'Part Two'}]
    assert len(unfold_episodes([row])) == 1
