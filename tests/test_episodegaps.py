# -*- coding: utf-8 -*-
"""Missing and upcoming episodes in a show's episode row (episodegaps)."""
import datetime

from resources.lib.silokodi import episodegaps

TODAY = datetime.date(2026, 12, 17)  # a Thursday


def gap(number, date):
    return {'episode_number': number, 'title': 'E%d' % number, 'air_date': date}


def test_upcoming_from_today_missing_before_and_undated_left_out():
    assert episodegaps.kind_of('2026-12-17', TODAY) == 'upcoming'
    assert episodegaps.kind_of('2026-12-16', TODAY) == 'missing'
    assert episodegaps.kind_of(None, TODAY) == '' and episodegaps.kind_of('soon', TODAY) == ''


def test_when_it_airs_reads_as_a_poster_does_within_a_week():
    label = lambda date: episodegaps.air_label(date, TODAY)
    assert label('2026-12-17') == 'Airs today'
    assert label('2026-12-18') == 'Airs tomorrow'
    assert label('2026-12-21') == 'Airs Monday'
    assert label('2026-12-24') == 'Airs 24 Dec 2026'
    assert label('2026-10-02') == 'Aired 2 Oct 2026'


def test_gaps_sit_among_the_library_episodes_by_number():
    cards = episodegaps.entries([1, 2, 4], [gap(3, '2026-10-02'), gap(5, '2026-12-18'), gap(6, '2026-12-25')], TODAY)
    assert [(what, value if what == 'episode' else (value['episode_number'], value['kind']))
            for what, value in cards] == [('episode', 1), ('episode', 2), ('gap', (3, 'missing')),
                                          ('episode', 4), ('gap', (5, 'upcoming')), ('gap', (6, 'upcoming'))]


def test_a_run_of_more_than_three_missing_is_one_card():
    missing = [gap(number, '2026-10-0%d' % number) for number in range(2, 6)]
    cards = episodegaps.entries([1, 6], missing + [gap(7, '2026-10-09')], TODAY)
    assert [what for what, _ in cards] == ['episode', 'stack', 'episode', 'gap']
    assert [episode['episode_number'] for episode in cards[1][1]] == [2, 3, 4, 5]


def test_three_missing_stay_cards_and_one_in_the_library_is_no_gap():
    cards = episodegaps.entries([2], [gap(number, '2026-10-01') for number in (1, 2, 3, 4)], TODAY)
    assert [(what, value if what == 'episode' else value['episode_number']) for what, value in cards] == \
        [('gap', 1), ('episode', 2), ('gap', 3), ('gap', 4)]


class Client(object):
    def __init__(self):
        self.asked = []

    def seasons(self, series):
        self.asked.append('seasons')
        return [{'season_number': 1, 'content_id': 'season-1'}, {'season_number': 2, 'content_id': 'season-2'}]

    def get(self, path):
        self.asked.append(path)
        if path.endswith('unavailable-episodes'):
            return {'items': [dict(gap(3, '2026-10-02'), still_url='x', still_is_episode_still=False, extra=1)]}
        return {'state': 'requestable', 'season_number': 2, 'request': {'media_type': 'tv'}}


def test_a_seasons_gaps_are_kept_with_its_request_state(monkeypatch):
    episodegaps._cache.clear()
    client = Client()
    first = episodegaps.season_gaps(client, 'series-1', 2)
    again = episodegaps.season_gaps(client, 'series-1', 2)
    assert first is again and client.asked == ['seasons', '/catalog/items/season-2/unavailable-episodes',
                                               '/catalog/items/season-2/request-state']
    assert first['request'] == {'state': 'requestable', 'by_viewer': True}  # the body is read again to send
    assert 'extra' not in first['episodes'][0]
    episodegaps.forget('series-1', 2)
    episodegaps.season_gaps(client, 'series-1', 2)
    assert client.asked.count('/catalog/items/season-2/unavailable-episodes') == 2
    assert client.asked.count('seasons') == 1


def test_a_season_silo_hasnt_got_has_no_gaps():
    episodegaps._cache.clear()
    assert episodegaps.season_gaps(Client(), 'series-1', 9) == {'episodes': [], 'request': None}
