# -*- coding: utf-8 -*-
from resources.lib.silokodi import matchcentre as mc

POSITIONS = {'H': ['G', 'CD-L', 'CD', 'CD-R', 'LM', 'CM-L', 'CM-R', 'RM', 'CF-L', 'CF-R', 'F'],
             'A': ['G', 'RB', 'LB', 'LM', 'CD-R', 'CD-L', 'AM-R', 'RM', 'F', 'AM', 'AM-L']}


def roster(side, formation):
    players = [{'starter': True, 'jersey': str(n + 1), 'formationPlace': str(n + 1), 'subbedOut': n == 10,
                'position': {'abbreviation': p}, 'athlete': {'lastName': '%s%s' % (side, p), 'displayName': side + p}}
               for n, p in enumerate(POSITIONS[side])]
    players.append({'starter': False, 'subbedIn': True, 'jersey': '20', 'athlete': {'lastName': 'Sub', 'displayName': side + ' Sub'}})
    players.append({'starter': False, 'subbedIn': False, 'jersey': '21', 'athlete': {'lastName': 'Unused'}})
    return {'team': {'id': side}, 'formation': formation, 'roster': players}


def summary(state='post'):
    side = lambda i, where: {'homeAway': where, 'score': '1', 'team': {'id': i, 'shortDisplayName': 'Team ' + i,  # noqa
                                                                       'logos': [{'href': 'https://x/%s.png' % i}]}}
    stats = lambda poss, passes, good: {'statistics': [  # noqa: E731
        {'name': 'possessionPct', 'displayValue': poss}, {'name': 'totalPasses', 'displayValue': passes},
        {'name': 'accuratePasses', 'displayValue': good}, {'name': 'yellowCards', 'displayValue': '0'}]}
    return {
        'header': {'league': {'abbreviation': 'Premier League'},
                   'competitions': [{'date': '2026-12-12T15:00Z', 'competitors': [side('H', 'home'), side('A', 'away')],
                                     'status': {'displayClock': "63'", 'type': {'state': state}}}]},
        'gameInfo': {'venue': {'fullName': 'Portman Road'}},
        'rosters': [roster('H', '3-4-2-1'), roster('A', '4-2-3-1')],
        'boxscore': {'teams': [dict(stats('49.4', '400', '300'), team={'id': 'H'}),
                               dict(stats('50.6', '400', '320'), team={'id': 'A'})]},
        'keyEvents': [
            {'type': {'text': 'Kickoff'}, 'clock': {'displayValue': "0'"}},
            {'type': {'text': 'Goal - Header'}, 'clock': {'displayValue': "12'"}, 'team': {'id': 'A'},
             'participants': [{'athlete': {'displayName': 'A Scorer'}}]},
            {'type': {'text': 'Yellow Card'}, 'clock': {'displayValue': "30'"}, 'team': {'id': 'H'},
             'participants': [{'athlete': {'displayName': 'H Booked'}}]},
            {'type': {'text': 'Substitution'}, 'clock': {'displayValue': "61'"}, 'team': {'id': 'H'},
             'participants': [{'athlete': {'displayName': 'H Sub'}}, {'athlete': {'displayName': 'HF'}}]}]}


def names(values, side, line):
    return [values['%s.%d.%d.name' % (side, line, n)] for n in range(1, 6) if values['%s.%d.%d.name' % (side, line, n)]]


def test_lineups_in_the_formations_lines_left_to_right():
    v = mc.summary_values(summary())
    assert [names(v, 'home', n) for n in range(6)] == [
        ['HG'], ['HCD-L', 'HCD', 'HCD-R'], ['HLM', 'HCM-L', 'HCM-R', 'HRM'], ['HCF-L', 'HCF-R'], ['HF'], []]
    assert [names(v, 'away', n) for n in range(5)] == [
        ['AG'], ['ALB', 'ACD-L', 'ACD-R', 'ARB'], ['ALM', 'ARM'], ['AAM-L', 'AAM', 'AAM-R'], ['AF']]
    assert v['home.4.1.no'] == '11' and v['home_lineup'] == '1'
    assert v['home_formation'] == '3-4-2-1'
    assert (v['home_lines'], v['away_lines']) == ('4', '4')
    # Who came on for a player, with the minute; that he came off, when ESPN doesn't say for whom.
    assert (v['home.4.1.sub'], v['away.3.2.name'], v['away.3.1.sub'], v['away.0.1.sub']) == (
        "61'  Sub", 'AAM', 'Came off', '')


def test_before_kick_off_the_places_say_where_each_plays_and_nobody_came_off():
    """ESPN's positions are then only G, D, M and F, in no order, and subbedOut is {'didSub': False}."""
    match = summary('pre')
    for team in match['rosters']:
        team['formation'] = '4-2-3-1'
        for n, p in enumerate(team['roster'][:11]):
            p['position'] = {'abbreviation': 'G' if n == 0 else 'F' if n == 8 else 'D' if n in (1, 2, 4, 5) else 'M'}
            p['athlete'] = {'lastName': str(n + 1)}
            p['subbedOut'] = {'didSub': False}
        team['roster'][:11] = [team['roster'][n] for n in (0, 5, 2, 1, 4, 10, 6, 7, 3, 9, 8)]
    v = mc.summary_values(match)
    # From the team's left: the back four, the two behind, the three, the striker.
    want = [['1'], ['3', '6', '5', '2'], ['4', '8'], ['11', '10', '7'], ['9']]
    assert [names(v, 'home', n) for n in range(5)] == want and [names(v, 'away', n) for n in range(5)] == want
    assert not [key for key, value in v.items() if value == 'Came off']


def test_a_player_came_off_however_espn_says_it():
    said = (True, False, None, {'didSub': True}, {'didSub': False}, {})
    assert [mc.came_off({'subbedOut': off}) for off in said] == [True, False, False, True, False, False]


def test_every_formations_places_fill_its_lines():
    for formation, roles in mc.ROLES.items():
        players = [{'starter': True, 'formationPlace': str(n), 'position': {'abbreviation': 'G' if n == 1 else 'M'},
                    'athlete': {'lastName': role}} for n, role in enumerate(roles, 1)]
        found = [[p['name'] for p in line] for line in mc.lines(players, formation)]
        assert [len(line) for line in found] == [1] + [int(n) for n in formation.split('-')], formation
        deep = [[mc.depth(name) for name in line] for line in found[1:]]
        assert all(max(a) <= min(b) for a, b in zip(deep, deep[1:])), (formation, found)
        assert all([mc.across(n) for n in line] == sorted(mc.across(n) for n in line) for line in found), (formation, found)


def test_an_unknown_formation_or_a_missing_place_keeps_espns_order():
    players = [{'starter': True, 'formationPlace': str(n), 'position': {'abbreviation': 'G' if n == 1 else 'D' if n < 6 else 'M'},
                'athlete': {'lastName': str(n)}} for n in range(1, 12)]
    assert mc.positions(players, '2-3-5') == ['G', 'D', 'D', 'D', 'D'] + ['M'] * 6
    players[4]['formationPlace'] = None
    assert mc.positions(players, '4-4-2') == ['G', 'D', 'D', 'D', 'D'] + ['M'] * 6
    assert [len(line) for line in mc.lines(players, '4-4-2')] == [1, 4, 4, 2]


def event(kind, minute, side, *players):
    return {'type': {'text': kind}, 'clock': {'displayValue': minute}, 'team': {'id': side},
            'participants': [{'athlete': {'id': i, 'displayName': name}} for i, name in players]}


def test_goals_cards_and_replacements_on_the_pitch_and_scorers_in_the_header():
    match = summary()
    for team in match['rosters']:
        for n, p in enumerate(team['roster']):
            p['athlete']['id'] = '%s%d' % (team['team']['id'], n)
    hg, hcd, hf, hsub = ('H0', 'H Keeper'), ('H2', 'H Back'), ('H10', 'HF'), ('H11', 'H Sub')
    af, aam = ('A8', 'AF'), ('A9', 'AAM')
    match['keyEvents'] = [
        event('Goal', "4'", 'A', af, aam), event('Goal - Header', "9'", 'A', aam), event('Yellow Card', "12'", 'A', af),
        event('Penalty - Scored', "34'", 'A', af), event('Own Goal', "40'", 'A', hcd), event('Red Card', "41'", 'H', hg),
        event('Yellow Card', "50'", 'H', hcd), event('Second Yellow Card', "55'", 'H', hcd),
        event('Substitution', "61'", 'H', hsub, hf), event('Goal', "90'+2'", 'H', hsub)]
    v = mc.summary_values(match)
    placed = {v['%s.%d.%d.name' % (s, l, n)]: tuple(v['%s.%d.%d.%s' % (s, l, n, f)] for f in ('goals', 'card', 'sub'))
              for s in ('home', 'away') for l in range(6) for n in range(1, 6)}  # noqa: E741
    assert placed['AF'] == ('⚽⚽', 'yellow', '') and placed['AAM'][:2] == ('⚽', '')
    assert placed['HG'] == ('', 'red', '')
    assert placed['HCD'] == ('', 'red', '')  # his own goal isn't a goal of his; sent off for a second yellow
    assert placed['HF'] == ('', '', "61'  Sub")
    assert v['home_scorers.1'] == "Sub 90'+2'" and v['home_scorers.2'] == ''
    assert (v['away_scorers.1'], v['away_scorers.2']) == ("AF 4', 34' pen  ·  AAM 9'  ·  HCD 40' og", '')
    assert v['home_reds'] == "HG 41'  ·  HCD 55'" and v['away_reds'] == ''


def test_the_headers_scorers_fit_its_lines_and_two_of_a_name_stay_two():
    events = mc.timeline([event('Goal', "%d'" % n, 'A', (str(n), 'First Surname%d' % n)) for n in range(1, 6)], 'H', None)
    lines = mc.packed(mc.told(events, 'away', 'goal', {}))
    assert lines == ["Surname1 1'  ·  Surname2 2'  ·  Surname3 3'", "Surname4 4'  ·  Surname5 5'"]
    pair = mc.timeline([event('Goal', "1'", 'A', ('1', 'Jo Murphy')), event('Goal', "2'", 'A', ('2', 'Al Murphy'))], 'H')
    assert mc.told(pair, 'away', 'goal', {}) == ["Murphy 1'", "Murphy 2'"]
    assert mc.packed([]) == ['', ''] and len(mc.packed(['x' * 30] * 7)) == 2


def test_the_sides_colours_differ_and_their_numbers_read():
    team = lambda colour, other='': {'color': colour, 'alternateColor': other}  # noqa: E731
    assert mc.club_colours(team('e20520'), team('0606fa', 'ffffff')) == ('E20520', '0606FA')
    assert mc.club_colours(team('0606fa'), team('0606fa', '005F60')) == ('0606FA', '005F60')  # alike: the away side's other
    assert mc.club_colours(team('ffffff'), team('ffffff', 'fefefe')) == ('FFFFFF', mc.DARK)  # both alike
    assert mc.club_colours({}, None) == (mc.WHITE, mc.DARK) and mc.club_colours(team('red'), team('')) == (mc.WHITE, mc.DARK)
    assert (mc.ink_on('FFFFFF'), mc.ink_on('99C5EA'), mc.ink_on('E20520')) == ('FF000000', 'FF000000', 'FFFFFFFF')
    v = mc.summary_values(summary())
    assert (v['home_colour'], v['home_ink'], v['away_colour'], v['away_ink']) == (
        'FF' + mc.WHITE, 'FF000000', 'FF' + mc.DARK, 'FFFFFFFF')


def test_header_stats_and_timeline():
    v = mc.summary_values(summary())
    assert (v['home'], v['away'], v['competition'], v['venue'], v['status']) == (
        'Team H', 'Team A', 'Premier League', 'Portman Road', 'Full time')
    assert v['score'] == '1 – 1' and v['home_badge'] == 'https://x/H.png'
    assert [(v['stat.%d.label' % n], v['stat.%d.home' % n], v['stat.%d.away' % n]) for n in (1, 2, 3, 4)] == [
        ('Possession', '49%', '51%'), ('Passes', '400', '400'), ('Pass accuracy', '75%', '80%'), ('Yellow cards', '0', '0')]
    assert (v['stat.1.home_rest'], v['stat.1.away_share'], v['stat.4.away_share']) == ('51', '51', '0')
    assert v['stat.5.label'] == ''
    assert [(v['ev.%d.minute' % n], v['ev.%d.side' % n], v['ev.%d.kind' % n], v['ev.%d.text' % n]) for n in (1, 2, 3)] == [
        ("12'", 'away', 'goal', 'A Scorer'), ("30'", 'home', 'yellow', 'H Booked'), ("61'", 'home', 'sub', 'H Sub on, HF off')]
    assert v['ev.4.kind'] == ''


def test_before_kick_off_and_live():
    pre = summary('pre')
    pre['rosters'] = [{'team': {'id': 'H'}, 'roster': []}, {'team': {'id': 'A'}, 'roster': []}]
    v = mc.summary_values(pre)
    assert v['score'] == '' and v['status'] == 'Kick-off ' + v['when'].split('·')[-1].strip()
    assert v['home_lineup'] == '' and v['home.0.1.name'] == ''
    assert mc.summary_values(summary('in'))['status'] == "63'"


def test_centre_url():
    assert mc.centre_url('123') == 'plugin://plugin.video.kodiconnectforsilo/?mode=match_centre&event=123'
    assert mc.centre_url('123', 'fx.2').endswith('&card=fx.2')
    assert mc.centre_url('') == ''


def test_preview_form_meetings_and_table():
    def game(date, result, score, at, opponent):
        home, away = score.split('-') if at == 'vs' else score.split('-')[::-1]
        return {'gameDate': date, 'gameResult': result, 'score': score, 'atVs': at, 'homeTeamScore': home,
                'awayTeamScore': away,
                'opponent': {'displayName': opponent, 'logo': 'https://a.espncdn.com/i/teamlogos/soccer/500/1.png'}}

    def meeting(date, home, away, home_score, away_score, competition='2025-26 English Premier League'):
        return {'date': date, 'statusType': {'state': 'post'}, 'competitionName': competition, 'competitors': [
            {'homeAway': 'home', 'winner': home_score > away_score, 'score': str(home_score),
             'team': {'id': home[0], 'displayName': home[1]}},
            {'homeAway': 'away', 'winner': away_score > home_score, 'score': str(away_score),
             'team': {'id': away[0], 'displayName': away[1]}}]}

    bre, new = ('337', 'Brentford'), ('361', 'Newcastle United')
    entries = [{'id': str(n), 'team': 'Team %d' % n, 'stats': [{'name': 'rank', 'displayValue': str(n)},
                                                              {'name': 'points', 'displayValue': str(40 - n)}]}
               for n in range(1, 21)]
    entries[4]['id'], entries[8]['id'] = '337', '361'
    answer = {'header': {'competitions': [{'competitors': [
        {'homeAway': 'home', 'team': {'id': '337', 'displayName': 'Brentford'}},
        {'homeAway': 'away', 'team': {'id': '361', 'displayName': 'Newcastle United'}}]}]},
        'lastFiveGames': [{'team': {'id': '337'}, 'events': [game('2026-11-23T20:00Z', 'W', '4-0', 'vs', 'Everton'),
                                                             game('2026-12-12T15:00Z', 'W', '2-0', '@', 'Fulham')]},
                          {'team': {'id': '361'}, 'events': [game('2026-12-06T14:00Z', 'L', '0-1', 'vs', 'Sunderland')]}],
        'seasonseries': [{'type': 'head-to-head', 'events': [
            meeting('2025-11-09T14:00:00Z', bre, new, 3, 1), meeting('2026-02-07T17:30:00Z', new, bre, 2, 3),
            meeting('2024-12-18T19:45:00Z', new, bre, 1, 1, '2024-25 English Carabao Cup')]}],
        'standings': {'groups': [{'header': 'English Premier League Standings', 'standings': {'entries': entries}}]}}
    v = mc.summary_values(answer)
    assert (v['form.home.1.opponent'], v['form.home.1.where'], v['form.home.1.score'], v['form.home.1.outcome']) == \
        ('Fulham', 'A', '0 – 2', 'W')
    assert v['form.home.2.opponent'] == 'Everton' and v['form.away.2.opponent'] == ''
    assert (v['form.away.1.score'], v['form.away.1.outcome']) == ('0 – 1', 'L')
    assert v['h2h'] == 'Last 3 meetings  ·  Brentford 2 wins  ·  Newcastle United 0 wins  ·  1 draw'
    assert (v['h2h.1.home'], v['h2h.1.score']) == ('Newcastle United', '2 – 3')
    assert v['h2h.3.line'].endswith('Carabao Cup')
    assert v['tbl'] == 'Premier League'
    assert [v['tbl.%d.rank' % n] for n in range(1, 7)] == ['4', '5', '6', '8', '9', '10']
    assert (v['tbl.2.mine'], v['tbl.3.mine'], v['tbl.5.mine']) == ('1', '', '1')
