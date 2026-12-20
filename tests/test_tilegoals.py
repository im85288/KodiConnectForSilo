# -*- coding: utf-8 -*-
"""Goals on Multiview's other tiles (tilegoals.py)."""
import calendar
import time

import pytest

from resources.lib.silokodi import kodi, moments, multiview, sportshub, tilegoals
from resources.lib.silokodi.sportshub import score_text

UTC = lambda *parts: calendar.timegm(parts + (0,) * (6 - len(parts)))  # noqa: E731
STARTED = UTC(2026, 12, 20, 13, 0)  # Sky Sports Main Event's programme
KICK_OFF = UTC(2026, 12, 20, 14, 0, 30)
FOREST = {'key': 'ssme', 'name': 'Sky Sports Main Event', 'now': 'Live: Nottingham Forest v Everton',
          'started': STARTED}
SUNDERLAND = {'key': 'sspl', 'name': 'Sky Sports Premier League', 'now': "Live PL: Sunderland v Crystal Palace",
              'started': STARTED}
RUSH = {'key': 'rush', 'name': 'Premier League Goal Rush', 'now': 'Goal Rush', 'started': STARTED}


def stamp(seconds):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(seconds))


def key_event(kind, at, minute, side='', who=''):
    found = {'type': {'text': kind}, 'clock': {'displayValue': minute}, 'wallclock': stamp(at)}
    if side:
        found['team'] = {'id': side}
    if who:
        found['participants'] = [{'athlete': {'displayName': who}}]
    return found


def summary(*goals):
    """ESPN's summary of Forest v Everton, in play, with goals (at, minute, team id, who, kind)."""
    return {'header': {'competitions': [{
        'date': stamp(KICK_OFF), 'status': {'type': {'state': 'in'}},
        'competitors': [
            {'homeAway': 'home', 'team': {'id': '393', 'displayName': 'Nottingham Forest', 'abbreviation': 'NFO'}},
            {'homeAway': 'away', 'team': {'id': '368', 'displayName': 'Everton', 'abbreviation': 'EVE'}}]}]},
        'keyEvents': [key_event('Kickoff', KICK_OFF, "0'")] + [
            key_event(kind, at, minute, side, who) for at, minute, side, who, kind in goals]}


OPENER = (KICK_OFF + 20 * 60, "21'", '393', 'Callum Hudson-Odoi', 'Goal')
EQUALISER = (KICK_OFF + 50 * 60, "61'", '368', 'Iliman Ndiaye', 'Goal')
WINNER = (KICK_OFF + 75 * 60, "83'", '393', 'Morgan Gibbs-White', 'Goal - Header')


@pytest.fixture
def props(monkeypatch):
    values, started = {}, []
    monkeypatch.setattr(kodi, 'set_property', values.__setitem__)
    monkeypatch.setattr(kodi, 'clear_property', lambda key: values.pop(key, None))
    monkeypatch.setattr(kodi, 'background', lambda name, target, *args: started.append((name, args)))
    values['started'] = started  # what tick() put on a thread (look()), kept apart from the properties
    return values


def strips(values):
    return {key: value for key, value in values.items() if key.startswith('mv.')}


def known(goals, *pairs):
    """goals with its tiles' matches already looked up: (tile, ESPN's id)."""
    for tile, event_id in pairs:
        goals.matches[(tile['key'], tile['now'], tile['started'])] = (event_id, 0)
    return goals


def test_a_matchs_moments_say_which_side_scored():
    found = moments.match_moments(summary(OPENER, EQUALISER))
    assert (found['home_abbr'], found['away_abbr']) == ('NFO', 'EVE')
    assert [(g['text'], g['side'], g['score']) for g in found['goals']] == [
        ('Hudson-Odoi', 'home', score_text(1, 0)), ('Ndiaye', 'away', score_text(1, 1))]


def test_the_tiles_know_their_programmes_start():
    status = {'chosen': ['ssme'], 'channels': [dict(FOREST, number=401)]}
    assert multiview.tiles_of(status, [])[0]['started'] == STARTED
    assert multiview.tiles_of({'chosen': ['x'], 'channels': [{'key': 'x', 'name': 'X'}]}, [])[0]['started'] == 0


def test_a_tiles_match_is_looked_up_once_a_programme(props, monkeypatch):
    asked = []

    def event(store, title, start, stop):
        asked.append((title, start, stop))
        return '401' if 'Forest' in title else ''
    monkeypatch.setattr(moments, 'event', event)
    monkeypatch.setattr(moments, 'open_store', lambda now: None)
    monkeypatch.setattr(moments, 'keep', lambda store: None)
    goals, now = tilegoals.TileGoals(), KICK_OFF + 600
    assert goals.match(FOREST, now) == '401' and goals.match(FOREST, now + 3600) == '401'
    assert asked == [(FOREST['now'], STARTED, STARTED + tilegoals.LONGEST)]
    assert goals.match(RUSH, now) == '' and goals.match(dict(FOREST, started=0), now) == ''
    assert len(asked) == 1  # Goal Rush names no sides; a programme without a start can't be placed
    # A match ESPN didn't know: asked again, but not every look.
    assert goals.match(SUNDERLAND, now) == '' and goals.match(SUNDERLAND, now + 60) == ''
    assert goals.match(SUNDERLAND, now + tilegoals.MISS_AGAIN) == '' and len(asked) == 3
    assert goals.event_of(FOREST) == '401' and goals.event_of(SUNDERLAND) == '' and goals.event_of(RUSH) == ''


def test_a_new_goal_shows_on_its_tile_once_its_in_the_picture(props):
    goals = known(tilegoals.TileGoals(), (SUNDERLAND, '402'), (FOREST, '401'))
    tiles = [SUNDERLAND, FOREST]
    now = WINNER[0] + 10
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER)), now - 60)  # first look: not news
    assert goals.pending == []
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER, WINNER)), now)
    assert [(w['event'], w['due']) for w in goals.pending] == [('401', WINNER[0] + tilegoals.BEHIND)]
    goals.looked = now  # ESPN was just asked
    goals.tick(tiles, 1, True, now)
    assert strips(props) == {}  # not in the picture yet
    due = WINNER[0] + tilegoals.BEHIND
    goals.tick(tiles, 1, True, due)
    assert strips(props) == {'mv.2.goal': "Gibbs-White 83'",
                             'mv.2.goalscore': '[B]NFO[/B]  %s  EVE' % score_text(2, 1), 'mv.2.goalnew': '1'}
    goals.tick(tiles, 1, True, due + tilegoals.FLASH)
    assert sorted(strips(props)) == ['mv.2.goal', 'mv.2.goalscore']  # the edge's pulse is over
    goals.tick(tiles, 1, True, due + tilegoals.SHOW)
    assert strips(props) == {} and goals.shown == {}


def test_not_on_the_tile_heard_nor_late_nor_gone(props):
    tiles = [SUNDERLAND, FOREST]
    first = moments.match_moments(summary(OPENER))
    goals = known(tilegoals.TileGoals(), (SUNDERLAND, '402'), (FOREST, '401'))
    goals.looked = 10 ** 12
    goals.note('401', first, OPENER[0] - 60)
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER)), EQUALISER[0] + 5)
    goals.tick(tiles, 2, True, EQUALISER[0] + tilegoals.BEHIND)
    assert strips(props) == {} and goals.pending == []  # you're listening to that match
    # ESPN listing a goal long after it: the moment has gone.
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER, WINNER)), WINNER[0] + tilegoals.LATE + 1)
    assert goals.pending == []
    # A goal for a match no longer on the page.
    goals = known(tilegoals.TileGoals(), (FOREST, '401'))
    goals.looked = 10 ** 12
    goals.note('401', first, OPENER[0] - 60)
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER)), EQUALISER[0] + 5)
    goals.tick([SUNDERLAND, RUSH], 1, True, EQUALISER[0] + tilegoals.BEHIND)
    assert strips(props) == {} and goals.pending == []
    # Shown while the picture is down? It waits for the picture.
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER, WINNER)), WINNER[0] + 5)
    goals.tick(tiles, 1, False, WINNER[0] + tilegoals.BEHIND)
    assert strips(props) == {} and len(goals.pending) == 1
    goals.tick(tiles, 1, True, WINNER[0] + tilegoals.BEHIND + 30)
    assert props['mv.2.goal'] == "Gibbs-White 83'"


def test_moving_to_the_tile_or_other_channels_take_its_strip_away(props):
    tiles = [SUNDERLAND, FOREST]
    goals = known(tilegoals.TileGoals(), (SUNDERLAND, '402'), (FOREST, '401'))
    goals.looked = 10 ** 12
    goals.note('401', moments.match_moments(summary(OPENER)), OPENER[0] - 60)
    goals.note('401', moments.match_moments(summary(OPENER, EQUALISER)), EQUALISER[0] + 5)
    at = EQUALISER[0] + tilegoals.BEHIND
    goals.tick(tiles, 1, True, at)
    assert props['mv.2.goalscore'] == 'NFO  %s  [B]EVE[/B]' % score_text(1, 1)
    goals.tick(tiles, 2, True, at + 1)  # moved over: you're there for the picture
    assert strips(props) == {}
    goals.shown[2] = [at + 20, 0]
    props['mv.2.goal'] = 'x'
    goals.tick([FOREST, SUNDERLAND], 1, True, at + 2)  # the tiles' channels changed places
    assert strips(props) == {} and goals.shown == {}


def test_espn_asked_once_a_match_and_a_failure_isnt_a_first_look(props, monkeypatch):
    asked = []
    answers = iter([None, summary(OPENER), summary(OPENER, EQUALISER)])
    monkeypatch.setattr(sportshub, 'fetch', lambda url, **params: asked.append(params) or next(answers))
    same = dict(FOREST, key='sspl', name='Sky Sports Premier League')  # the match on two channels
    goals = known(tilegoals.TileGoals(), (FOREST, '401'), (same, '401'), (RUSH, ''))
    goals.looking = True
    goals.look([FOREST, same, RUSH], EQUALISER[0] - 600)
    assert asked == [{'event': '401'}] and goals.seen == {} and not goals.looking  # no answer: nothing kept
    goals.look([FOREST, same], EQUALISER[0] - 300)
    assert goals.seen == {'401': {OPENER[0]}} and goals.pending == []
    goals.look([FOREST, same], EQUALISER[0] + 20)
    assert [w['goal']['text'] for w in goals.pending] == ['Ndiaye'] and len(asked) == 3


def test_the_tick_asks_espn_every_so_often_while_the_picture_is_up(props):
    goals = tilegoals.TileGoals()
    goals.tick([FOREST, SUNDERLAND], 1, False, 1000)
    assert props['started'] == []  # no picture, no asking
    goals.tick([FOREST, SUNDERLAND], 1, True, 1000)
    goals.tick([FOREST, SUNDERLAND], 1, True, 1001)  # still asking
    goals.looking = False
    goals.tick([FOREST, SUNDERLAND], 1, True, 1000 + tilegoals.EVERY - 1)
    goals.tick([FOREST, SUNDERLAND], 1, True, 1000 + tilegoals.EVERY)
    assert [name for name, _ in props['started']] == ['multiview-goals'] * 2


def test_the_page_going_clears_its_strips_and_what_it_knew(props):
    goals = known(tilegoals.TileGoals(), (FOREST, '401'))
    goals.seen['401'] = {OPENER[0]}
    goals.shown[1] = [10 ** 12, 0]
    props.update({'mv.1.goal': 'x', 'mv.1.goalscore': 'y', 'mv.3.goalnew': '1'})
    goals.clear()
    assert strips(props) == {} and goals.seen == {} and goals.matches == {} and goals.shown == {}
