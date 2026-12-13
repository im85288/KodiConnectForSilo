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
    assert v['home.4.1.off'] == '1' and v['home.4.1.no'] == '11' and v['home_lineup'] == '1'
    assert v['home_formation'] == '3-4-2-1'
    assert (v['home_lines'], v['away_lines']) == ('4', '4')
    # The substitute who came on, with the minute; not the unused one.
    assert (v['home.sub.1.minute'], v['home.sub.1.name'], v['home.sub.2.name']) == ("61'", 'Sub', '')


def test_header_stats_and_timeline():
    v = mc.summary_values(summary())
    assert (v['home'], v['away'], v['competition'], v['venue'], v['status']) == (
        'Team H', 'Team A', 'Premier League', 'Portman Road', 'Full time')
    assert v['score'] == '1 – 1' and v['home_badge'] == 'https://x/H.png'
    assert [(v['stat.%d.label' % n], v['stat.%d.home' % n], v['stat.%d.away' % n]) for n in (1, 2, 3, 4)] == [
        ('Possession', '49%', '51%'), ('Passes', '400', '400'), ('Pass accuracy', '75%', '80%'), ('Yellow cards', '0', '0')]
    assert (v['stat.1.home_share'], v['stat.1.away_share'], v['stat.4.home_share']) == ('49', '51', '0')
    assert v['stat.count'] == '4' and v['stat.5.label'] == ''
    assert [(v['ev.%d.minute' % n], v['ev.%d.side' % n], v['ev.%d.kind' % n], v['ev.%d.text' % n]) for n in (1, 2, 3)] == [
        ("12'", 'away', 'goal', 'A Scorer'), ("30'", 'home', 'yellow', 'H Booked'), ("61'", 'home', 'sub', 'H Sub on, HF off')]
    assert v['ev.count'] == '3'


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
