# -*- coding: utf-8 -*-
"""Goals on Multiview's other tiles (tilegoals.py)."""
import calendar
import time

import pytest

from resources.lib.silokodi import bbcgoals, kodi, moments, multiview, sportshub, tilegoals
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


def board(*goals):
    """ESPN's scoreboard of the match, with goals (clock, minute, team id, who, flags)."""
    return {'id': '401', 'competitions': [{
        'competitors': [{'homeAway': 'home', 'id': '393'}, {'homeAway': 'away', 'id': '368'}],
        'details': [{'type': {'text': 'Yellow Card'}, 'clock': {'value': 60.0, 'displayValue': "2'"},
                     'team': {'id': '393'}, 'scoringPlay': False}] + [
            dict({'clock': {'value': float(clock), 'displayValue': minute}, 'team': {'id': side}, 'scoringPlay': True,
                  'athletesInvolved': [{'displayName': who}] if who else []}, **flags)
            for clock, minute, side, who, flags in goals]}]}


SECOND_HALF = KICK_OFF + 62 * 60


def halves(answer):
    """summary() with the second half begun."""
    answer['keyEvents'].append(key_event('Start 2nd Half', SECOND_HALF, "45'"))
    return answer


LEAGUE = 'urn:bbc:sportsdata:football:tournament:premier-league'


def bbc(*goals, **match):
    """The BBC's scores: Forest v Everton (match: other fields of it), with goals (minute, side, who, kind)."""
    def actions(side):
        return [{'playerName': 'A. Defender', 'actionType': 'card',
                 'actions': [{'type': 'Red Card', 'timeLabel': {'value': "9'"}}]}] + [
            {'playerName': who, 'actionType': 'goal' + ('-unconfirmed' if new else ''),
             'actions': [{'type': kind, 'timeLabel': {'value': minute}}]}
            for minute, theirs, who, kind, new in [(goal + (False,))[:5] for goal in goals] if theirs == side]
    event = dict({'id': 's-1', 'startDateTime': stamp(KICK_OFF - 30), 'tournament': {'urn': LEAGUE},
                  'home': {'fullName': 'Nottingham Forest', 'shortName': 'Nottm Forest', 'actions': actions('home')},
                  'away': {'fullName': 'Everton', 'shortName': 'Everton', 'actions': actions('away')}}, **match)
    other = {'id': 's-2', 'startDateTime': stamp(KICK_OFF - 30), 'home': {'fullName': 'Sunderland'},
             'away': {'fullName': 'Crystal Palace'}}
    return {'eventGroups': [{'secondaryGroups': [{'events': [other]}, {'events': [event]}]}, {'secondaryGroups': None}]}


def espn(monkeypatch, boards, summaries, scores=None):
    """ESPN's next answers (and the BBC's, if any); what ESPN was asked for, in order."""
    asked, boards, summaries, scores = [], iter(boards), iter(summaries), iter(scores or [])

    def fetch(url, **params):
        if 'urn' in params:
            return next(scores, None)
        asked.append('summary' if params else 'board')
        assert params == {'event': '401'} if params else url.endswith('/scoreboard/401')
        return next(summaries if params else boards)
    monkeypatch.setattr(sportshub, 'fetch', fetch)
    return asked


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
    asked = espn(monkeypatch, [None] * 4, [None, summary(OPENER), summary(OPENER, EQUALISER)])
    same = dict(FOREST, key='sspl', name='Sky Sports Premier League')  # the match on two channels
    goals = known(tilegoals.TileGoals(), (FOREST, '401'), (same, '401'), (RUSH, ''))
    goals.looking = True
    goals.look([FOREST, same, RUSH], EQUALISER[0] - 600)
    assert asked == ['board', 'summary'] and goals.seen == {} and not goals.looking  # no answer: nothing kept
    goals.look([FOREST, same], EQUALISER[0] - 5)
    assert goals.seen == {'401': {OPENER[0]}} and goals.pending == []
    goals.look([FOREST, same], EQUALISER[0] - 5 + tilegoals.LIST_ALONE - 1)
    assert asked[4:] == ['board']  # its scoreboard doesn't answer: the summary alone, less often
    goals.look([FOREST, same], EQUALISER[0] - 5 + tilegoals.LIST_ALONE)
    assert [w['goal']['text'] for w in goals.pending] == ['Ndiaye'] and asked[5:] == ['board', 'summary']


def test_a_goal_the_scoreboard_lists_first_shows_once(props, monkeypatch):
    """The scoreboard has a goal's match clock: its time is the half's start and that."""
    opener = (20 * 60 - 1, "20'", '393', 'Callum Hudson-Odoi', {})
    asked = espn(monkeypatch, [board(), board(opener), board(opener), board(opener)], [summary(), summary(OPENER)])
    goals = known(tilegoals.TileGoals(), (FOREST, '401'))
    goals.look([FOREST], OPENER[0] - 10)
    assert goals.pending == []
    goals.look([FOREST], OPENER[0] + 40)
    assert asked == ['board', 'summary', 'board']  # its time is known: no need of the summary
    waiting, = goals.pending
    assert waiting['due'] == OPENER[0] - 1 + tilegoals.BEHIND  # not before it's in the picture
    assert waiting['goal'] == {'at': OPENER[0] - 1, 'minute': "20'", 'text': 'Hudson-Odoi', 'side': 'home',
                               'score': score_text(1, 0), 'nth': 1}
    assert tilegoals.score_line(waiting['match'], waiting['goal']) == '[B]NFO[/B]  %s  EVE' % score_text(1, 0)
    # The summary lists it too, its time a second off: the same goal.
    goals.look([FOREST], OPENER[0] - 10 + tilegoals.LIST_EVERY)
    goals.look([FOREST], OPENER[0] + tilegoals.LIST_EVERY)
    assert asked[3:] == ['board', 'summary', 'board'] and len(goals.pending) == 1


def test_a_goal_the_scoreboard_cant_time_waits_for_the_summarys(props, monkeypatch):
    """In added time the scoreboard's clock stands still, and a half's start isn't known till the summary is asked."""
    added = (45 * 60, "45'+2'", '368', 'Iliman Ndiaye', {'penaltyKick': True})
    second = (50 * 60, "51'", '393', 'Morgan Gibbs-White', {})
    at = KICK_OFF + 45 * 60 + 100
    listed = (at, "45'+2'", '368', 'Iliman Ndiaye', 'Penalty - Scored')
    later = SECOND_HALF + 5 * 60
    asked = espn(monkeypatch, [board(), board(added), board(added), board(added), board(added, second)],
                 [summary(), summary(), summary(listed), halves(summary(listed))])
    goals = known(tilegoals.TileGoals(), (FOREST, '401'))
    goals.look([FOREST], at - 10)
    goals.look([FOREST], at + 30)
    assert asked[2:] == ['board', 'summary'] and goals.pending == []  # asked at once, but not listed there yet
    goals.look([FOREST], at + 35)
    assert [(w['goal']['at'], w['goal']['text']) for w in goals.pending] == [(at, 'Ndiaye (pen)')]
    goals.look([FOREST], at + 40)
    assert asked[6:] == ['board']  # listed now: the summary isn't asked each look
    goals.look([FOREST], later + 50)
    assert [(w['goal']['at'], w['goal']['score']) for w in goals.pending] == [
        (at, score_text(0, 1)), (later, score_text(1, 1))]


def test_the_scoreboards_goals():
    match = {'kick_off': 1000, 'second_half': 5000}
    found = moments.board_goals(board(
        (600, "11'", '393', 'Vitalii Mykolenko', {'ownGoal': True}), (2700, "45'+3'", '368', 'Beto', {}),
        (3000, "51'", '368', '', {}), (5700, "96'", '368', 'Beto', {}), (0, "120'", '393', 'Chris Wood', {'shootout': True})),
        match)
    assert [(g['at'], g['text'], g['side'], g['score']) for g in found] == [
        (1600, 'Mykolenko (og)', 'home', score_text(1, 0)), (0, 'Beto', 'away', score_text(1, 1)),
        (5300, 'Goal', 'away', score_text(1, 2)), (0, 'Beto', 'away', score_text(1, 3))]
    assert moments.board_goals({'events': [board()]}, match) == []
    assert moments.board_goals(None, match) is None and moments.board_goals({}, match) is None
    assert moments.board_goals(board((3000, "51'", '368', 'Beto', {})), {'kick_off': 1000})[0]['at'] == 0


MATCH = moments.match_moments(halves(summary()))
FIRST, SECOND = ("21'", 'home', 'C. Hudson-Odoi', 'Goal'), ("61'", 'away', 'I. Ndiaye', 'Penalty')


def test_the_bbcs_goals():
    found = bbcgoals.goals_of(entry(bbc(
        ("90'+4", 'home', 'M. Gibbs-White', 'Goal'), ("45'+2", 'home', 'V. Mykolenko', 'Own Goal'), SECOND,
        ("96'", 'away', 'Beto', 'Goal'))), MATCH)
    assert [(g['minute'], g['text'], g['side'], g['nth'], g['score']) for g in found] == [
        ("45'+2'", 'Mykolenko (og)', 'home', 1, score_text(1, 0)), ("61'", 'Ndiaye (pen)', 'away', 1, score_text(1, 1)),
        ("90'+4'", 'Gibbs-White', 'home', 2, score_text(2, 1)), ("96'", 'Beto', 'away', 2, score_text(2, 2))]
    # The latest each can have gone in: its minute's end ("61'" is 60:00 to 60:59); not known for extra time's.
    assert [g['at'] for g in found] == [KICK_OFF + 47 * 60 + bbcgoals.SPARE, SECOND_HALF + 16 * 60 + bbcgoals.SPARE,
                                          SECOND_HALF + 49 * 60 + bbcgoals.SPARE, 0]
    assert bbcgoals.minute_over("61'", dict(MATCH, second_half=0)) == 0


def test_a_goal_the_bbc_hasnt_confirmed_counts_once():
    """How it lists a new one: an entry of its own, then one of its scorer's."""
    before, new = ("55'", 'home', 'B. Touré', 'Goal'), ("90'+4", 'home', 'B. Touré', 'Goal')
    unsure = new + (True,)
    both = [("55'", 1, score_text(1, 0)), ("90'+4'", 2, score_text(2, 0))]
    for listed in ([before, unsure], [unsure, before], [before, new], [before, new, unsure]):
        found = bbcgoals.goals_of(entry(bbc(*listed)), MATCH)
        assert [(g['minute'], g['nth'], g['score']) for g in found] == both, listed


def events_of(answer):
    return [e for group in answer['eventGroups'] for part in group['secondaryGroups'] or [] for e in part['events']]


def entry(answer):
    return bbcgoals.find(events_of(answer), MATCH)


def test_the_bbcs_match_is_the_one_with_both_sides_and_its_kick_off():
    assert entry(bbc())['id'] == 's-1' and bbcgoals.goals_of(entry(bbc()), MATCH) == []
    assert bbcgoals.find(events_of(bbc()) * 2, MATCH)['id'] == 's-1'  # in two of its lists: one match
    assert entry(bbc(startDateTime=stamp(KICK_OFF + 5 * 3600))) is None  # another day's, or the women's
    assert entry(bbc(away={'fullName': 'Everton Lookalikes'}, home={'fullName': 'Leeds'})) is None
    assert bbcgoals.find(events_of(bbc()) + events_of(bbc(id='s-9')), MATCH) is None  # which one?
    assert bbcgoals.find(None, MATCH) is None
    assert bbcgoals.competition_of(entry(bbc())) == LEAGUE and bbcgoals.competition_of({}) == ''


def test_the_bbc_is_asked_for_the_matches_days(monkeypatch):
    asked, answers = [], iter([bbc(), {'error': 'x'}, None, bbc(), None])
    monkeypatch.setattr(sportshub, 'fetch', lambda url, **params: asked.append(params) or next(answers))
    late = UTC(2026, 12, 20, 23, 30)
    assert [e['id'] for e in bbcgoals.ask([KICK_OFF, late], late)] == ['s-2', 's-1']
    assert (asked[0]['selectedStartDate'], asked[0]['selectedEndDate'], asked[0]['todayDate']) == (
        '2026-12-20', '2026-12-21', '2026-12-20')
    assert bbcgoals.ask([late], late) is None and bbcgoals.ask([late], late) is None  # not its scores; no answer
    assert bbcgoals.ask([], late) is None and len(asked) == 3
    # Its cache keeps an answer by its address: this order's is the one its page asks for.
    assert list(asked[0]) == ['selectedEndDate', 'selectedStartDate', 'todayDate', 'urn']
    assert len(bbcgoals.ask([late], late, ['a', 'b'])) == 2  # one of the two answered
    assert [params['urn'] for params in asked] == [bbcgoals.FOOTBALL] * 3 + ['a', 'b']


def test_a_matchs_competition_is_looked_up_once(props, monkeypatch):
    asked = []
    answers = {'events': events_of(bbc())}
    monkeypatch.setattr(bbcgoals, 'ask', lambda kickoffs, now, leagues: asked.append(leagues) or answers['events'])
    goals, now = tilegoals.TileGoals(), KICK_OFF + 600
    goals.lists.update({'401': (MATCH, 0), '402': (dict(MATCH, home_words=['milan'], away_words=['napoli']), 0)})
    goals.look_early(['401', '402'], now)
    goals.look_early(['401', '402'], now + 5)
    assert asked == [[bbcgoals.FOOTBALL], [LEAGUE]] and goals.leagues == {'401': (LEAGUE, now), '402': ('', now)}
    goals.look_early(['402'], now + 10)
    assert len(asked) == 2  # not one the BBC has: ESPN's alone
    goals.look_early(['401', '402'], now + tilegoals.MISS_AGAIN)
    assert asked[2:] == [[bbcgoals.FOOTBALL]]  # it may have it by now
    answers['events'] = events_of(bbc(tournament=None))
    goals.leagues = {}
    goals.look_early(['401'], now)
    assert goals.leagues['401'] == (bbcgoals.FOOTBALL, now)  # it doesn't say: all of football's, then


def heads_up(monkeypatch, scores, boards=None, summaries=None):
    """Both tiles' matches known, Forest v Everton's after its first look (no goals yet)."""
    espn(monkeypatch, [board()] + (boards or [board()] * 9), [summary()] + (summaries or [summary()] * 9),
         [bbc()] + scores)
    goals = known(tilegoals.TileGoals(), (SUNDERLAND, ''), (FOREST, '401'))
    goals.lists['401'] = (moments.match_moments(summary()), 0)
    goals.look([FOREST], OPENER[0] - 10)
    assert goals.listed['401'] == {'home': 0, 'away': 0, 'less': {}} and goals.pending == []
    goals.looked = 10 ** 12
    return goals


def test_a_goal_the_bbc_has_shows_at_once_and_whose_it_was_once_its_in_the_picture(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST)] * 3)
    tiles, now = [SUNDERLAND, FOREST], OPENER[0] + 30
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    assert strips(props) == {'mv.2.goal': tilegoals.AHEAD, 'mv.2.goalnew': '1'}  # not who, nor the score
    goals.tick(tiles, 1, True, now + tilegoals.FLASH)
    assert strips(props) == {'mv.2.goal': tilegoals.AHEAD}
    goals.look([FOREST], now + 5)  # listed still: no news
    assert len(goals.pending) == 1
    sure = now + tilegoals.BEHIND  # it had gone in by when it was listed
    goals.tick(tiles, 1, True, sure - 1)
    assert strips(props) == {'mv.2.goal': tilegoals.AHEAD}
    goals.tick(tiles, 1, True, sure)
    assert strips(props) == {'mv.2.goal': "Hudson-Odoi 21'",  # its edge doesn't pulse again
                             'mv.2.goalscore': '[B]NFO[/B]  %s  EVE' % score_text(1, 0)}
    goals.tick(tiles, 1, True, sure + tilegoals.SHOW)
    assert strips(props) == {} and goals.pending == []


def test_a_goal_isnt_news_again_once_the_bbc_confirms_it(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST + (True,)), bbc(FIRST + (True,)), bbc(FIRST), bbc(FIRST)])
    tiles, now = [SUNDERLAND, FOREST], OPENER[0] + 30
    for later in (0, 5, 10):
        goals.look([FOREST], now + later)
        goals.tick(tiles, 1, True, now + later)
        assert props['mv.2.goal'] == tilegoals.AHEAD and len(goals.pending) == 1
    goals.tick(tiles, 1, True, now + tilegoals.BEHIND)
    goals.look([FOREST], now + tilegoals.BEHIND + 5)
    goals.tick(tiles, 1, True, now + tilegoals.BEHIND + tilegoals.SHOW)
    assert goals.pending == [] and strips(props) == {}


def test_a_heads_up_too_short_to_read_is_left_out(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST)])
    sure = KICK_OFF + 21 * 60 + bbcgoals.SPARE + tilegoals.BEHIND
    now, tiles = sure - tilegoals.BRIEF, [SUNDERLAND, FOREST]
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    assert strips(props) == {} and len(goals.pending) == 1
    goals.tick(tiles, 1, True, sure)
    assert props['mv.2.goal'] == "Hudson-Odoi 21'" and props['mv.2.goalnew'] == '1'
    # One a little longer: the edge's pulse goes on as the scorer comes.
    goals = heads_up(monkeypatch, [bbc(FIRST)])
    now = sure - tilegoals.BRIEF - 0.5
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    assert props['mv.2.goal'] == tilegoals.AHEAD
    goals.tick(tiles, 1, True, sure)
    assert props['mv.2.goal'] == "Hudson-Odoi 21'" and props['mv.2.goalnew'] == '1'
    goals.tick(tiles, 1, True, now + tilegoals.FLASH)
    assert 'mv.2.goalnew' not in props


def test_espns_time_for_the_bbcs_goal_says_whose_it_was_sooner(props, monkeypatch):
    listed = (20 * 60, "21'", '393', 'Callum Hudson-Odoi', {})
    goals = heads_up(monkeypatch, [bbc(FIRST)] * 4, [board()] + [board(listed)] * 3, [summary(OPENER)])
    tiles, now = [SUNDERLAND, FOREST], OPENER[0] + 30
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    assert goals.pending[0]['due'] == now + tilegoals.BEHIND
    goals.look([FOREST], now + 10)
    assert [w['due'] for w in goals.pending] == [OPENER[0] + tilegoals.BEHIND]  # the same goal: its time now known
    goals.tick(tiles, 1, True, OPENER[0] + tilegoals.BEHIND)
    assert props['mv.2.goal'] == "Hudson-Odoi 21'"
    goals.look([FOREST], now + 20)
    goals.tick(tiles, 1, True, OPENER[0] + tilegoals.BEHIND + tilegoals.SHOW)
    assert goals.pending == [] and strips(props) == {}  # shown once


def test_a_goal_espn_had_first_isnt_the_bbcs_news(props, monkeypatch):
    listed = (20 * 60, "21'", '393', 'Callum Hudson-Odoi', {})
    goals = heads_up(monkeypatch, [bbc(), bbc(FIRST)], [board(listed)] * 3)
    goals.look([FOREST], OPENER[0] + 40)
    goals.look([FOREST], OPENER[0] + 45)
    waiting, = goals.pending
    assert not waiting.get('early') and waiting['due'] == OPENER[0] + tilegoals.BEHIND
    assert goals.listed['401']['home'] == 1


def test_a_goal_the_bbc_lists_once_its_in_the_picture_says_whose_at_once(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST), bbc(FIRST, SECOND)])
    over = KICK_OFF + 21 * 60  # "21'" was over by then
    goals.look([FOREST], over + tilegoals.BEHIND + 5)
    goals.tick([SUNDERLAND, FOREST], 1, True, over + tilegoals.BEHIND + 5)
    assert props['mv.2.goal'] == "Hudson-Odoi 21'" and props['mv.2.goalnew'] == '1'
    # One it only lists long after isn't news (its half's start known).
    goals.lists['401'] = (MATCH, 10 ** 11)
    goals.look([FOREST], SECOND_HALF + 16 * 60 + bbcgoals.SPARE + tilegoals.LATE + 1)
    assert goals.pending == [] and goals.listed['401']['away'] == 1


def test_no_heads_up_on_the_tile_heard_and_moving_there_takes_it_away(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST)])
    tiles, now = [SUNDERLAND, FOREST], OPENER[0] + 30
    goals.look([FOREST], now)
    goals.tick(tiles, 2, True, now)
    assert strips(props) == {}
    goals.tick(tiles, 1, True, now + tilegoals.BEHIND)  # moved off it since: whose it was
    assert props['mv.2.goal'] == "Hudson-Odoi 21'"
    goals = heads_up(monkeypatch, [bbc(FIRST)])
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    assert props['mv.2.goal'] == tilegoals.AHEAD
    goals.tick(tiles, 2, True, now + 3)  # moved over to see it
    assert strips(props) == {}
    goals.tick(tiles, 2, True, now + tilegoals.BEHIND)
    assert strips(props) == {} and goals.pending == []


def test_a_goal_the_bbc_takes_back(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST), bbc(), bbc(FIRST), bbc(), bbc(), bbc(FIRST)])
    tiles, now = [SUNDERLAND, FOREST], OPENER[0] + 30
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    goals.look([FOREST], now + 5)   # an old answer came between
    goals.look([FOREST], now + 10)
    goals.tick(tiles, 1, True, now + 10)
    assert props['mv.2.goal'] == tilegoals.AHEAD and len(goals.pending) == 1
    goals.look([FOREST], now + 15)
    goals.look([FOREST], now + 15 + tilegoals.GONE)
    goals.tick(tiles, 1, True, now + 15 + tilegoals.GONE)
    assert strips(props) == {} and goals.pending == [] and goals.listed['401']['home'] == 0
    goals.look([FOREST], now + 40)  # the next one is news
    goals.tick(tiles, 1, True, now + 40)
    assert props['mv.2.goal'] == tilegoals.AHEAD


def test_a_goal_taken_back_once_its_scorers_up(props, monkeypatch):
    goals = heads_up(monkeypatch, [bbc(FIRST), bbc(), bbc()])
    tiles, now = [SUNDERLAND, FOREST], OPENER[0] + 30
    goals.look([FOREST], now)
    goals.tick(tiles, 1, True, now)
    at = now + tilegoals.BEHIND
    goals.tick(tiles, 1, True, at)
    assert props['mv.2.goal'] == "Hudson-Odoi 21'"
    goals.look([FOREST], at - 1)
    goals.look([FOREST], at - 1 + tilegoals.GONE)
    goals.tick(tiles, 1, True, at - 1 + tilegoals.GONE)
    assert strips(props) == {} and goals.pending == []


def test_the_bbc_not_answering_is_left_a_while_and_only_asked_while_a_match_is_on(props, monkeypatch):
    asked = []
    monkeypatch.setattr(bbcgoals, 'ask', lambda kickoffs, now, leagues: asked.append(now))
    goals = tilegoals.TileGoals()
    goals.look_early(['401'], KICK_OFF + 60)
    assert asked == []  # its sides aren't known yet
    goals.lists['401'] = (MATCH, 0)
    for now in (KICK_OFF - 60, KICK_OFF + 60, KICK_OFF + 65, KICK_OFF + 60 + tilegoals.BBC_AGAIN):
        goals.look_early(['401'], now)
    assert asked == [KICK_OFF + 60, KICK_OFF + 60 + tilegoals.BBC_AGAIN]
    goals.lists['401'] = (dict(MATCH, state='post'), 0)
    goals.look_early(['401'], KICK_OFF + 3 * 3600)
    assert len(asked) == 2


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
