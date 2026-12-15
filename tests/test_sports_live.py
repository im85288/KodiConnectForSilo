"""The Sports page's live hero (sportshub.match_state, next_match) and the
match centre's team news (matchcentre.team_news, news_values)."""
from resources.lib.silokodi import matchcentre, sportshub


def goal(minute, team, name, kind='Goal'):
    return {'type': {'text': kind}, 'clock': {'displayValue': minute}, 'team': {'id': team},
            'participants': [{'athlete': {'displayName': name}}]}


def summary(state='in', clock="67'", name='STATUS_SECOND_HALF', key_events=(), rosters=None):
    return {'header': {'competitions': [{
        'status': {'displayClock': clock, 'type': {'state': state, 'name': name, 'shortDetail': 'FT'}},
        'competitors': [{'homeAway': 'home', 'score': '1', 'team': {'id': '337', 'abbreviation': 'BRE'}},
                        {'homeAway': 'away', 'score': '2', 'team': {'id': '361', 'abbreviation': 'NEW'}}]}]},
        'keyEvents': list(key_events), 'rosters': rosters if rosters is not None else []}


CARD = {'title': 'Brentford v Newcastle', 'home': 'Brentford', 'away': 'Newcastle', 'home_big': 'h', 'away_big': 'a',
        'competition': 'Premier League', 'start': 1000, 'venue': 'Gtech Community Stadium', 'channel': 'Sky Sports',
        'reminded': '', 'live': '1', 'watch': 'w', 'remind': 'r', 'centre': 'c', 'id': '401879203'}


def test_live_match():
    match = sportshub.match_state(summary(key_events=[
        goal("34'", '361', 'Alexander Isak'), goal("41'", '337', 'Yoane Wissa'),
        {'type': {'text': 'Yellow Card'}, 'clock': {'displayValue': "50'"}, 'team': {'id': '361'}, 'participants': []},
        goal("58'", '361', 'Anthony Gordon', 'Penalty - Scored'), goal("80'", '361', 'Alexander Isak')]))
    assert match == {'state': 'in', 'clock': "67'", 'score': '1–2',
                     'scorers': "Wissa 41'  ·  Isak 34', 80', Gordon 58' pen", 'lineups': ''}
    hero = sportshub.next_match(CARD, 2000, match)
    assert hero['next.title'] == 'Brentford 1–2 Newcastle'
    assert (hero['next.heading'], hero['next.when'], hero['next.versus']) == ('Live now', "67'", '1–2')
    assert hero['next.facts'] == match['scorers']
    assert (hero['next.state'], hero['next.centre_label']) == ('in', 'Match centre')


def test_half_time_and_full_time():
    assert sportshub.match_state(summary(clock="45'+2'", name='STATUS_HALFTIME'))['clock'] == 'Half time'
    over = sportshub.match_state(summary(state='post', name='STATUS_FULL_TIME'))
    assert over['clock'] == 'Full time'
    hero = sportshub.next_match(CARD, 9000, over)
    assert hero['next.heading'] == 'Full time'
    assert 'December' in hero['next.when'] or 'January' in hero['next.when']  # the day, not "Full time" again
    assert hero['next.facts'] == 'No goals yet'


def test_before_kick_off():
    rosters = [{'roster': [{'starter': True}]}, {'roster': [{'starter': True}]}]
    match = sportshub.match_state(summary(state='pre', rosters=rosters))
    assert (match['score'], match['clock'], match['lineups']) == ('', '', '1')
    hero = sportshub.next_match(CARD, 0, match)
    assert hero['next.title'] == 'Brentford v Newcastle'
    assert (hero['next.heading'], hero['next.versus'], hero['next.state']) == ('Next match', 'v', '')
    assert hero['next.facts'].endswith('Lineups are in')
    assert hero['next.centre_label'] == 'Match preview'
    assert sportshub.next_match(CARD, 0)['next.heading'] == 'Next match'  # not near yet


def test_near_match_only_near_kick_off():
    asked = []

    class Store(object):
        def answer(self, key, ttl, url, parse, **params):
            asked.append((key, params))
            return {'state': 'pre'}
    assert sportshub.near_match(Store(), CARD, CARD['start'] - 2 * 3600) is None
    assert sportshub.near_match(Store(), CARD, CARD['start'] - 3600) == {'state': 'pre'}
    assert asked == [('match.401879203', {'event': '401879203'})]
    assert sportshub.near_match(Store(), None, 0) is None


FPL = {'teams': [{'id': 1, 'short_name': 'NEW'}, {'id': 2, 'short_name': 'MUN'}, {'id': 3, 'short_name': 'BRE'}],
       'elements': [
           {'team': 1, 'web_name': 'Elanga', 'status': 'd', 'chance_of_playing_next_round': 75,
            'news': 'Illness - 75% chance of playing'},
           {'team': 1, 'web_name': 'Woltemade', 'status': 'u', 'news': 'Has joined Juventus on loan'},
           {'team': 1, 'web_name': 'Livramento', 'status': 'i', 'chance_of_playing_next_round': 0,
            'news': 'Hamstring injury - Unknown return date'},
           {'team': 1, 'web_name': 'Tonali', 'status': 'd', 'chance_of_playing_next_round': 25, 'news': 'Knock '},
           {'team': 1, 'web_name': 'Burn', 'status': 's', 'chance_of_playing_next_round': 0,
            'news': 'Suspended until 20 Dec'},
           {'team': 1, 'web_name': 'Pope', 'status': 'a', 'news': ''},
           {'team': 2, 'web_name': 'Mount', 'status': 'i', 'news': 'Calf injury'}]}


def test_team_news():
    news = matchcentre.team_news(FPL)
    assert [(p['name'], p['status']) for p in news['NEW']] == [
        ('Burn', 'out'), ('Livramento', 'out'), ('Tonali', 'doubt'), ('Elanga', 'doubt')]
    assert news['NEW'][2]['text'] == 'Knock'
    assert news['clubs'] == ['BRE', 'MUN', 'NEW']
    values = matchcentre.news_values(news, ('MAN', 'NEW'))  # ESPN's Manchester United is FPL's MUN
    assert values['news.home'] == '1' and values['news.home.1.name'] == 'Mount'
    assert values['news.away.4.name'] == 'Elanga' and values['news.away.5.name'] == ''
    assert values['news.away.4.text'] == 'Illness  ·  75% chance of playing'
    values = matchcentre.news_values(news, ('BRE', 'ENG'))
    assert (values['news.home'], values['news.home.1.name']) == ('1', '')  # a club with none
    assert values['news.away'] == ''  # not a Premier League club
    assert matchcentre.news_values(None, ('BRE', 'NEW'))['news.home'] == ''  # after kick-off: none asked
