import calendar

from resources.lib.silokodi import sportshub


def side(where, name, short='', team_id='1', score=None, winner=False, logo=''):
    return {'homeAway': where, 'winner': winner, 'score': score,
            'team': {'id': team_id, 'displayName': name, 'shortDisplayName': short or name,
                     'logos': [{'href': logo}] if logo else []}}


def board_event(home, away, state, clock='', name='STATUS_IN_PROGRESS', detail=''):
    return {'competitions': [{'competitors': [home, away],
                              'status': {'displayClock': clock,
                                         'type': {'state': state, 'name': name, 'shortDetail': detail}}}]}


SCOREBOARD = {'events': [
    board_event(side('home', 'Newcastle United', score='1'), side('away', 'Chelsea', score='0'), 'in', "62'"),
    board_event(side('home', 'Leeds United', score='0'), side('away', 'Wolverhampton Wanderers', 'Wolves', score='0'),
                'in', "45'+2'", name='STATUS_HALFTIME'),
    board_event(side('home', 'Arsenal', score='0'), side('away', 'AFC Bournemouth', score='0'), 'pre'),
    board_event(side('home', 'Everton', score='2'), side('away', 'Fulham', score='2'), 'post', detail='FT')]}


def test_the_scoreboard_gives_scores_and_clocks():
    found = sportshub.events(SCOREBOARD)
    assert [(e['home'], e['score'], e['clock']) for e in found] == [
        ('Newcastle United', '1 – 0', "62'"), ('Leeds United', '0 – 0', 'HT'),
        ('Arsenal', '', ''), ('Everton', '2 – 2', 'FT')]


def test_a_title_finds_its_match_not_another_united():
    found = sportshub.events(SCOREBOARD)
    assert sportshub.event_for('Newcastle United v Chelsea', found)['score'] == '1 – 0'
    # Short names count ("Wolves"); "United" alone doesn't make Leeds Newcastle.
    assert sportshub.event_for('Leeds v Wolves', found)['clock'] == 'HT'
    assert sportshub.event_for('Newcastle United v Leeds United', found) is None
    assert sportshub.event_for('Bournemouth v Arsenal', found)['state'] == 'pre'
    assert sportshub.event_for('Darts: World Championship', found) is None


def test_the_first_team_is_chosen_not_the_womens():
    items = [{'id': '17', 'displayName': 'New England Patriots', 'sport': 'football', 'league': 'nfl'},
             {'id': '5159', 'displayName': 'England', 'sport': 'soccer', 'league': 'fifa.wworldq.uefa'},
             {'id': '448', 'displayName': 'England', 'sport': 'soccer', 'league': 'uefa.nations',
              'defaultLeagueSlug': 'uefa.nations'},
             {'id': '1', 'displayName': 'England', 'sport': 'rugby', 'league': '141304'}]
    assert sportshub.chosen_team('England', items) == {'id': '448', 'league': 'uefa.nations'}
    assert sportshub.chosen_team('Newcastle United', items) is None


class FakeStore(sportshub.Store):
    def __init__(self, answers, teams=None):
        self.answers, self.known = answers, teams or {}
        self.data, self.changed, self.now, self.online = {}, False, 0, True

    def answer(self, key, ttl, url, parse, **params):
        return parse(self.answers[key]) if key in self.answers else None

    def team(self, name):
        return self.known.get(name)


def schedule_event(event_id, date, home, away, league='Premier League'):
    return {'id': event_id, 'date': date, 'league': {'shortName': league},
            'competitions': [{'status': {'type': {'completed': True}}, 'competitors': [home, away]}]}


def test_results_newest_first_with_the_teams_outcome():
    newcastle = {'id': '361', 'league': 'eng.1'}
    schedule = {'events': [
        schedule_event('1', '2026-12-06T17:30Z', side('home', 'Newcastle United', team_id='361',
                                                         score={'displayValue': '0'}),
                       side('away', 'Sunderland', team_id='366', score={'displayValue': '1'}, winner=True)),
        schedule_event('3', '2026-12-02T20:00Z', side('home', 'Newcastle United', 'Newcastle', team_id='361',
                                                         score={'displayValue': '1'}),
                       side('away', 'Manchester United', 'Man United', team_id='360', score={'displayValue': '1'})),
        schedule_event('2', '2026-12-12T15:00Z', side('home', 'Ipswich Town', team_id='373',
                                                         score={'displayValue': '0'},
                                                         logo='https://a.espncdn.com/i/teamlogos/soccer/500/373.png'),
                       side('away', 'Newcastle United', team_id='361', score={'displayValue': '2'}, winner=True))]}
    found = sportshub.results(FakeStore({'schedule.361': schedule}), [newcastle])
    assert [(r['home'], r['away'], r['score'], r['outcome']) for r in found] == [
        ('Ipswich Town', 'Newcastle United', '0 – 2', 'W'), ('Newcastle United', 'Sunderland', '0 – 1', 'L'),
        ('Newcastle', 'Man United', '1 – 1', 'D')]
    assert found[0]['home_badge'] == ('https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/373.png'
                                      '&h=96&w=96')
    assert found[0]['competition'] == 'Premier League' and found[0]['date'].endswith('12 Dec')


def test_the_table_marks_the_viewers_team():
    def entry(rank, name, team_id, points):
        return {'team': {'id': team_id, 'shortDisplayName': name, 'logos': []},
                'stats': [{'name': 'rank', 'displayValue': rank}, {'name': 'gamesPlayed', 'displayValue': '15'},
                          {'name': 'pointDifferential', 'displayValue': '+1'},
                          {'name': 'points', 'displayValue': points}]}
    standings = {'abbreviation': 'Premier League', 'children': [{'standings': {'entries': [
        entry('9', 'Newcastle', '361', '22'), entry('1', 'Arsenal', '359', '31')]}}]}
    name, rows = sportshub.table(FakeStore({'table.eng.1': standings}), 'eng.1', ['361'])
    assert name == 'Premier League'
    assert [(r['rank'], r['name'], r['mine']) for r in rows] == [('1', 'Arsenal', ''), ('9', 'Newcastle', '1')]
    values = sportshub.values({}, [], [], name, rows, [])
    assert values['table.count'] == '2' and values['table.2.mine'] == '1' and values['table.3.name'] == ''
    assert values['table.mine'] == '1'  # the Table tab opens on the viewer's team


def stamp(seconds):
    import time
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(seconds))


NOW = calendar.timegm((2026, 12, 13, 15, 0, 0))


def channel(cid, number, label, now=None, nxt=None):
    return {'channelid': cid, 'channelnumber': number, 'label': label, 'icon': label + '.png',
            'broadcastnow': now or {}, 'broadcastnext': nxt or {}}


def programme(title, start, stop, live=True, percent=0):
    return {'title': title, 'starttime': stamp(start), 'endtime': stamp(stop), 'progresspercentage': percent,
            'genre': ['Live'] if live else ['Sport']}


def test_live_now_is_live_sport_on_now_then_soon_without_the_playing_one():
    found = [
        channel(1, 1, 'Sky Sports Main Event', dict(programme('Newcastle United v Chelsea', NOW - 3600, NOW + 1800, percent=65),
                                                    thumbnail='http://playlist/img/match.jpg')),
        channel(2, 2, 'Sky Sports Premier League', programme('LIVE: Newcastle United v Chelsea', NOW - 3600, NOW + 1800)),
        channel(3, 3, 'TNT Sports 1', programme('Leeds v Wolves', NOW - 1800, NOW + 3600, percent=30)),
        channel(4, 4, 'Sky News', programme('Live at Five', NOW - 600, NOW + 600)),
        channel(5, 5, 'Sky Sports Golf', programme('Golf Replay', NOW - 600, NOW + 600, live=False),
                programme('DP World Tour', NOW + 1800, NOW + 9000)),
        channel(6, 6, 'BBC One', programme('Bargain Hunt', NOW - 600, NOW + 600, live=False),
                programme('Scotland v Wales', NOW + 4 * 3600, NOW + 6 * 3600)),
        channel(7, 50, 'Newcastle United', programme('Arsenal v Bournemouth', NOW - 600, NOW + 6000))]
    groups = {'Sky Sports Main Event': 'Sky Sports', 'Sky Sports Premier League': 'Sky Sports',
              'TNT Sports 1': 'TNT Sports', 'Sky News': 'News', 'Sky Sports Golf': 'Sky Sports',
              'BBC One': 'Freeview', 'Newcastle United': 'Match day'}
    cards = sportshub.live_cards(found, 7, groups, sportshub.events(SCOREBOARD), NOW)
    assert [(c['title'], c['channel'], c['tag']) for c in cards] == [
        ('Newcastle United v Chelsea', 'Sky Sports Main Event', 'LIVE'),
        ('Leeds v Wolves', 'TNT Sports 1', 'LIVE'),
        ('DP World Tour', 'Sky Sports Golf', 'UPCOMING')]
    assert cards[0]['score'] == '1 – 0' and cards[0]['clock'] == "62'" and cards[0]['progress'] == '65'
    assert cards[0]['sub'] == 'Sky Sports Main Event  ·  30 min left'
    assert cards[0]['play'].endswith('mode=play_channel&id=1')
    assert cards[0]['picture'] == 'http://playlist/img/match.jpg' and cards[1]['picture'] == ''
    assert cards[1]['logo'] == 'TNT Sports 1.png'
    assert cards[2]['sub'].startswith('Starts ') and cards[2]['score'] == ''


def test_sport_is_a_sports_group_or_a_fixture_never_news():
    assert sportshub.sporty('Sky Sports', 'Soccer Saturday')
    assert sportshub.sporty('Match day', 'Newcastle United')
    assert sportshub.sporty('Freeview', 'England v Wales')
    assert not sportshub.sporty('Freeview', 'Bargain Hunt')
    assert not sportshub.sporty('News', 'Sport Today: Leeds v Wolves')


def test_the_header_gives_the_clock_else_the_times():
    scores = sportshub.events(SCOREBOARD)
    assert sportshub.playing_header('Newcastle United v Chelsea', NOW - 3600, NOW + 1800, scores) == "62'"
    assert ' – ' in sportshub.playing_header('Darts', NOW - 3600, NOW + 1800, scores)
    assert sportshub.playing_header('Darts', 0, 0, scores) == ''


def test_the_store_keeps_answers_and_pauses_after_a_failure(tmp_path):
    calls = []
    def get(url, **params):
        calls.append(url)
        return None if 'fail' in url else {'ok': url}
    path = str(tmp_path / 'hub.json')
    store = sportshub.Store(path, 1000, get)
    def parse(answer):  # what's kept: only what parse makes of an answer
        return answer['ok'][-1]
    assert store.answer('a', 30, 'https://x/a', parse) == 'a'
    assert store.answer('a', 30, 'https://x/a', parse) == 'a' and len(calls) == 1
    assert store.answer('b', 30, 'https://x/fail', parse) is None
    store.keep()
    later = sportshub.Store(path, 1100, get)  # past a's TTL, but paused
    assert later.answer('a', 30, 'https://x/a', parse) == 'a' and len(calls) == 2
    offline = sportshub.Store(path, 5000, get, online=False)
    assert offline.answer('a', 30, 'https://x/a', parse) == 'a' and len(calls) == 2
    assert 'ok' not in (tmp_path / 'hub.json').read_text()
