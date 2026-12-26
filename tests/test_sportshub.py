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


def schedule_event(event_id, date, home, away, league='Premier League', slug='eng.1'):
    return {'id': event_id, 'date': date, 'league': {'shortName': league, 'slug': slug},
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


def test_results_hold_the_whole_season_without_friendlies():
    newcastle = {'id': '361', 'league': 'eng.1'}

    def match(n, day, slug='eng.1', league='Premier League'):
        return schedule_event(str(n), '2026-%s' % day, side('home', 'Newcastle United', team_id='361',
                                                           score={'displayValue': '2'}, winner=True),
                              side('away', 'Fulham', team_id='370', score={'displayValue': '0'}), league, slug)
    days = ['08-%02dT15:00Z' % d for d in (22, 29)] + ['09-%02dT15:00Z' % d for d in (5, 12, 19, 26)] \
        + ['10-%02dT15:00Z' % d for d in (3, 17, 24, 31)] + ['11-%02dT15:00Z' % d for d in (7, 21, 28)]
    events = [match(n, day) for n, day in enumerate(days, 1)]
    events.append(match(50, '10-29T19:45Z', 'eng.league_cup', 'Carabao Cup'))
    events += [match(60, '07-29T19:00Z', 'club.friendly', 'Club Friendly'),
               match(61, '08-12T19:00Z', 'club.friendly', 'Club Friendly'),
               match(62, '10-10T19:45Z', 'fifa.friendly', "Men's International Friendly")]
    found = sportshub.results(FakeStore({'schedule.361': {'events': events}}), [newcastle])
    assert len(found) == 14 > 6  # every competitive match this season, the friendlies left out
    assert found[0]['date'].endswith('28 Nov') and found[-1]['date'].endswith('22 Aug')
    assert not {'Club Friendly', "Men's International Friendly"} & {r['competition'] for r in found}
    assert [r['competition'] for r in found].count('Carabao Cup') == 1
    assert sportshub.RESULTS >= 60  # a season's league and cup matches; Skyline's Results lists hold as many


def test_a_schedule_kept_before_leagues_is_asked_for_again():
    ttls = []

    class TtlStore(FakeStore):
        def answer(self, key, ttl, url, parse, **params):
            ttls.append(ttl)
            return []
    sportshub.results(TtlStore({}), [{'id': '361', 'league': 'eng.1'}])
    ttl = ttls[0]
    assert ttl([{'id': '1', 'when': '2026-12-19T12:30Z'}]) == 0  # kept by the version before: asked now
    assert ttl([{'id': '1', 'league': 'eng.1'}]) == sportshub.RESULTS_TTL == ttl(None)


def test_results_kept_before_leagues_were_still_list():
    """A schedule the store kept from an earlier version (parsed, without 'league') is listed, not an error."""
    kept = [{'id': '1', 'when': '2026-12-19T12:30Z', 'competition': 'Premier League',
             'home': {'id': '337', 'name': 'Brentford', 'badge': '', 'goals': '1', 'winner': False},
             'away': {'id': '361', 'name': 'Newcastle', 'badge': '', 'goals': '4', 'winner': True}}]

    class KeptStore(FakeStore):
        def answer(self, key, ttl, url, parse, **params):
            return kept
    found = sportshub.results(KeptStore({}), [{'id': '361', 'league': 'eng.1'}])
    assert [(r['home'], r['score'], r['outcome']) for r in found] == [('Brentford', '1 – 4', 'W')]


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
    # On two channels, one titled otherwise: one card, OK offers both.
    assert cards[0]['sub'] == '2 channels  ·  30 min left' and cards[0]['play'].endswith('mode=tv_watch&ids=1,2')
    assert cards[1]['sub'] == 'TNT Sports 1  ·  1 h left' and cards[1]['play'].endswith('mode=play_channel&id=3')
    assert [(c['badge'], c['heading']) for c in cards] == [
        ("LIVE  62'", 'Newcastle United 1 – 0 Chelsea'), ('LIVE  HT', 'Leeds United 0 – 0 Wolves'), ('', 'DP World Tour')]
    assert cards[0]['picture'] == 'http://playlist/img/match.jpg' and cards[1]['picture'] == ''
    assert cards[1]['logo'] == 'TNT Sports 1.png'
    assert cards[2]['sub'].startswith('Starts ') and cards[2]['score'] == ''


def test_a_match_is_one_card_however_its_channels_spell_it():
    board = {'events': [{'competitions': [{'status': {'displayClock': "90'+6'", 'type': {'state': 'in'}}, 'competitors': [
        {'homeAway': 'home', 'score': '2', 'team': {'displayName': 'Sheffield United', 'shortDisplayName': 'Sheffield Utd'}},
        {'homeAway': 'away', 'score': '0', 'team': {'displayName': 'Middlesbrough', 'shortDisplayName': 'Boro'}}]}]}]}
    on = lambda title: programme(title, NOW - 3600, NOW + 1800)  # noqa: E731
    found = [channel(1, 1, 'Sky Sports Football', on('EFL: Sheff Utd v Middlesbrough')),
             channel(2, 2, 'Sky Sports UHD 2', on('Sheffield United v Middlesbrough')),
             channel(3, 50, 'Our match', on('Sheffield Utd v Boro')),
             channel(4, 4, 'TNT Sports 1', on('Aston Villa v Leeds Utd')), channel(5, 5, 'TNT Sports 2', on('Aston Villa v Leeds United')),
             channel(6, 51, 'Our other match', on('Napoli v AC Milan'))]
    groups = {c['label']: 'Match day' if c['label'].startswith('Our') else 'Sky Sports' for c in found}
    cards = sportshub.live_cards(found, 0, groups, sportshub.events(board), NOW)
    assert [(c['heading'], c['badge'], c['channels']) for c in cards] == [
        # The UHD feed first; the Match day group's channel, the same feed again, isn't one more.
        ('Sheffield Utd 2 – 0 Boro', 'LIVE  90+6\'', ['Sky Sports UHD 2', 'Sky Sports Football']),
        ('Aston Villa v Leeds Utd', 'LIVE', ['TNT Sports 1', 'TNT Sports 2']),  # without ESPN's: by the titles
        ('Napoli v AC Milan', 'LIVE', ['Our other match'])]  # on no other
    assert cards[0]['play'].endswith('ids=2,1') and cards[0]['logo'] == 'Sky Sports UHD 2.png'
    # However it's spelled, one title to compare: what's still to come skips it.
    assert {sportshub.title_key(t) for t in cards[0]['titles']} == {'sheffieldunitedvmiddlesbrough'}
    # Over, its programme still on.
    board['events'][0]['competitions'][0]['status'] = {'type': {'state': 'post', 'shortDetail': 'FT'}}
    assert sportshub.live_cards(found, 0, groups, sportshub.events(board), NOW)[0]['badge'] == 'FT'


def test_a_channel_on_a_listed_match_still_gives_its_next():
    match = programme('Leeds v Wolves', NOW - 600, NOW + 600)
    found = [channel(1, 1, 'TNT Sports 1', match),
             channel(2, 2, 'TNT Sports 2', match, programme('Darts Final', NOW + 600, NOW + 7200))]
    groups = {'TNT Sports 1': 'TNT Sports', 'TNT Sports 2': 'TNT Sports'}
    cards = sportshub.live_cards(found, 0, groups, [], NOW)
    assert [(c['title'], c['tag']) for c in cards] == [('Leeds v Wolves', 'LIVE'), ('Darts Final', 'UPCOMING')]


def show(title, start, *names, **more):
    return dict({'title': title, 'start': start, 'stop': start + 7200, 'channels': list(names), 'picture': ''}, **more)


def test_a_match_to_come_is_listed_once_on_its_real_channels():
    groups = {'Leeds United': 'Match day', 'Premier League 2': 'Match day'}
    shows = [show('Leeds United v Manchester City', NOW, 'Leeds United', picture='slot.jpg'),
             show('Leeds v Man City', NOW, 'Sky Sports Main Event', 'Sky Sports Premier League', picture='sky.jpg'),
             show('Everton v Sunderland', NOW, 'Premier League 2'),  # on no other
             show('Peterborough United v Wycombe Wanderers', NOW, 'Sky Sports UHD 2'),
             show("P'boro v Wycombe", NOW + 900, 'Sky Sports Football')]
    found = sportshub.one_each(shows, groups)
    assert [(s['title'], s['channels'], s['picture']) for s in found] == [
        ('Leeds v Man City', ['Sky Sports Main Event', 'Sky Sports Premier League'], 'sky.jpg'),
        ('Everton v Sunderland', ['Premier League 2'], ''),
        ("P'boro v Wycombe", ['Sky Sports UHD 2', 'Sky Sports Football'], '')]
    # The fixture's card names the real channel, and its reminder offers those.
    assert sportshub.showing({'home': {'words': ['leeds']}, 'away': {'words': ['manchester']}, 'start': NOW},
                             found)['channels'][0] == 'Sky Sports Main Event'


def test_other_matches_stay_apart():
    same = lambda a, b, gap=0: sportshub.same_game(a, NOW, b, NOW + gap)  # noqa: E731
    assert same('Bristol Bears v Newcastle Red Bulls', 'Bristol Bears v Newcastle RB', 900)
    assert same('Spurs v Bournemouth', 'Tottenham Hotspur v AFC Bournemouth') and same('Hearts v Hibs', 'Hearts v Hibs')
    assert not same('Leeds v Man City', 'Leeds v Man City', 5 * 3600)  # the night's repeat
    assert not same('Arsenal v Chelsea', 'Arsenal W v Chelsea W')
    assert not same('Leeds United v Newcastle United', 'Leeds United v Sheffield United')
    assert not same('Darts Final', 'Darts: Final Night') and same('Darts Final', 'Darts Final')


def test_a_shortened_team_is_the_team():
    assert sportshub.words('Sheff Utd') == {'sheffield'} and sportshub.words("Nott'm Forest") == sportshub.words('Nottingham Forest')
    assert sportshub.words('Notts County') & sportshub.words('Nottingham Forest') == set()  # another club
    assert 'manchester' in sportshub.words('Man City') and 'manchester' not in sportshub.words('Isle of Man TT')
    assert sportshub.title_key('Leeds Utd v Sheff Wed') == sportshub.title_key('Leeds United v Sheffield Wednesday')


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


def fixture_event(event_id, when, home, away, league='Premier League', venue='St. James\' Park', completed=False):
    return {'id': event_id, 'date': when, 'league': {'shortName': league},
            'competitions': [{'competitors': [home, away], 'venue': {'fullName': venue},
                              'status': {'type': {'completed': completed}}}]}


NEWCASTLE_LOGO = 'https://a.espncdn.com/i/teamlogos/soccer/500/361.png'


def test_unplayed_fixtures_with_their_sides_and_badges():
    schedule = {'events': [
        fixture_event('1', '2026-12-19T12:30Z', side('home', 'Brentford', team_id='337'),
                      side('away', 'Newcastle United', 'Newcastle', '361', logo=NEWCASTLE_LOGO), venue='Gtech'),
        fixture_event('2', '2026-12-12T15:00Z', side('home', 'Newcastle United', team_id='361'),
                      side('away', 'Chelsea', team_id='363'), completed=True),
        fixture_event('3', '2027-01-11T19:30Z', side('home', 'Blackburn Rovers', 'Blackburn', '365'),
                      side('away', 'Newcastle United', 'Newcastle', '361'), league='English FA Cup')]}
    found = sportshub.unplayed(schedule)
    assert [f['id'] for f in found] == ['1', '3']  # the played one left out
    assert found[0]['away']['name'] == 'Newcastle' and found[0]['venue'] == 'Gtech'
    assert found[0]['away']['badge'].endswith('&h=96&w=96') and found[0]['away']['big_badge'].endswith('&h=256&w=256')
    assert 'newcastle' in found[0]['away']['words'] and 'united' not in found[0]['away']['words']
    assert found[1]['competition'] == 'FA Cup'  # not "English FA Cup"


def test_fixtures_of_every_team_soonest_first_once_each():
    newcastle, england = {'id': '361'}, {'id': '448'}
    shared = fixture_event('9', '2026-12-20T15:00Z', side('home', 'England', team_id='448'),
                           side('away', 'Newcastle United', team_id='361'))
    store = FakeStore({
        'fixtures.361': {'events': [fixture_event('1', '2026-12-26T20:00Z', side('home', 'Newcastle United'),
                                                  side('away', 'Manchester City')), shared,
                                    fixture_event('0', '2026-12-01T20:00Z', side('home', 'Newcastle United'),
                                                  side('away', 'Fulham'))]},
        'fixtures.448': {'events': [shared]}})
    now = calendar.timegm((2026, 12, 13, 17, 0, 0))
    found = sportshub.fixtures(store, [newcastle, england], now)
    # Soonest first, the shared one once, one long past (ESPN not yet marking it played) left out.
    assert [f['id'] for f in found] == ['9', '1']
    assert found[0]['start'] == calendar.timegm((2026, 12, 20, 15, 0, 0))


def a_fixture(start, home='Brentford', away='Newcastle'):
    return {'start': start, 'when': time_stamp(start), 'competition': 'Premier League', 'venue': 'Gtech',
            'home': {'name': home, 'words': sorted(sportshub.words(home)), 'badge': 'h.png', 'big_badge': 'H.png'},
            'away': {'name': away, 'words': sorted(sportshub.words(away)), 'badge': 'a.png', 'big_badge': 'A.png'}}


def time_stamp(seconds):
    import time
    return time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(seconds))


KICK_OFF = calendar.timegm((2026, 12, 19, 12, 30, 0))
CHANNELS = {'Sky Sports Main Event': {'channelid': 11, 'label': 'Sky Sports Main Event', 'icon': 'sky.png'},
            'Sky Sports Premier League': {'channelid': 12, 'label': 'Sky Sports Premier League', 'icon': 'pl.png'}}


def test_a_fixtures_showing_names_both_sides_near_kick_off():
    fixture = a_fixture(KICK_OFF)
    live = {'title': 'Brentford v Newcastle United', 'start': KICK_OFF - 3600, 'channels': ['Sky Sports Main Event']}
    repeat = dict(live, start=KICK_OFF + 10 * 3600)
    other = dict(live, title='Brentford v Everton')
    assert sportshub.showing(fixture, [other, repeat, live]) is live
    assert sportshub.showing(fixture, [other, repeat]) is None


def test_fixture_cards_give_the_channel_and_a_reminder_or_watch():
    now = KICK_OFF - 5 * 86400
    shows = [{'title': 'Brentford v Newcastle', 'start': KICK_OFF - 1800,
              'channels': ['Sky Sports Main Event', 'Sky Sports Premier League', 'Unknown']}]
    card, = sportshub.fixture_cards([a_fixture(KICK_OFF)], shows, CHANNELS, [str(KICK_OFF - 1800)], now)
    assert card['channel'] == 'Sky Sports Main Event' and card['line'].endswith('Premier League  ·  Sky Sports Main Event')
    assert card['reminded'] == '1' and card['live'] == ''
    assert card['play'] == card['remind'] and 'mode=tv_remind&start=%d&ids=11,12&' % KICK_OFF in card['play']
    assert card['foot'] == card['where'] == 'Sky Sports Main Event' and card['top'] == 'Sat 19 Dec  ·  Premier League'
    # A channel named after one of the sides goes by its number.
    ours = [dict(shows[0], channels=['Newcastle United'])]
    own, = sportshub.fixture_cards([a_fixture(KICK_OFF)], ours, {'Newcastle United': {
        'channelid': 13, 'label': 'Newcastle United', 'channelnumber': 50}}, [], now)
    assert (own['foot'], own['where'], own['channel']) == ('Channel 50', 'channel 50', 'Newcastle United')
    assert sportshub.next_match(own, now)['next.channel'] == 'On channel 50'
    # Not in the guide yet: a reminder without channels; on now: watch it.
    later, = sportshub.fixture_cards([a_fixture(KICK_OFF)], [], CHANNELS, [], now)
    assert later['foot'] == 'Not in the guide yet'
    assert later['channel'] == '' and 'ids=&title=Brentford%20v%20Newcastle' in later['play']
    on, = sportshub.fixture_cards([a_fixture(KICK_OFF)], shows, CHANNELS, [str(KICK_OFF)], KICK_OFF + 600)
    assert on['live'] == '1' and on['reminded'] == '' and 'mode=tv_watch&ids=11,12' in on['play']


def test_a_fixtures_day_in_words():
    import datetime
    at = lambda day, hour: int(datetime.datetime(2026, 12, day, hour).timestamp())  # noqa: E731
    assert [sportshub.day_word(at(day, hour), at(26, 9)) for day, hour in ((26, 15), (26, 17), (27, 15), (30, 19))] == [
        'Today', 'Tonight', 'Tomorrow', 'Wed 30 Dec']


def test_on_tv_adds_the_guides_live_sport_to_come_with_reminders():
    now = KICK_OFF - 86400
    shows = [{'title': 'Napoli v AC Milan', 'start': now + 3600, 'stop': now + 3 * 3600, 'picture': 'nap.jpg',
              'channels': ['Sky Sports Main Event']},
             {'title': 'On now already', 'start': now - 60, 'stop': now + 3600, 'channels': ['Sky Sports Main Event']},
             {'title': 'Darts', 'start': now + 7200, 'stop': now + 9000, 'channels': ['Sky Sports Premier League']},
             {'title': 'Nowhere', 'start': now + 7200, 'stop': now + 9000, 'channels': ['Unknown']}]
    cards = sportshub.upcoming_cards(shows, CHANNELS, [str(now + 3600)], now, skip={'darts'})
    assert [c['title'] for c in cards] == ['Napoli v AC Milan']
    card = cards[0]
    assert card['tag'] == 'UPCOMING' and card['reminded'] == '1' and card['logo'] == 'sky.png'
    assert card['sub'].endswith('Sky Sports Main Event  ·  reminder set') and card['picture'] == 'nap.jpg'
    assert 'mode=tv_remind&start=%d&ids=11&' % (now + 3600) in card['play']


def test_the_countdown_to_a_match():
    import time
    noon = int(time.mktime((2026, 12, 13, 12, 0, 0, 0, 0, -1)))
    assert sportshub.countdown(noon, noon) == 'On now'
    assert sportshub.countdown(noon + 40 * 60, noon) == 'In 40 minutes'
    assert sportshub.countdown(noon + 3 * 3600, noon) == 'In 3 hours'
    assert sportshub.countdown(noon + 8 * 3600, noon) == 'Today'
    assert sportshub.countdown(noon + 86400, noon) == 'Tomorrow'
    assert sportshub.countdown(noon + 5 * 86400, noon) == 'In 5 days'


def test_the_next_match_is_the_first_fixtures_card():
    now = KICK_OFF - 5 * 86400
    card, = sportshub.fixture_cards([a_fixture(KICK_OFF)], [], CHANNELS, [], now)
    found = sportshub.next_match(card, now)
    assert found['next.title'] == 'Brentford v Newcastle' and found['next.home_badge'] == 'H.png'
    assert found['next.facts'] == 'Gtech  ·  In 5 days'
    assert found['next.channel'] == "Its channel shows once it's in the guide"
    assert set(sportshub.next_match(None, now).values()) == {''}
    values = sportshub.values({'title': ''}, [], [], '', [], [], [card], found)
    assert values['fx.count'] == '1' and values['fx.1.home'] == 'Brentford' and values['fx.2.home'] == ''
    assert values['next.title'] == 'Brentford v Newcastle'


def test_the_store_keeps_what_it_made(tmp_path):
    made = []

    def make():
        made.append(1)
        return ['show'] if len(made) < 3 else None
    path = str(tmp_path / 'hub.json')
    store = sportshub.Store(path, 1000, get=lambda *a, **k: None)
    assert store.made('guide', 600, make) == ['show'] and len(made) == 1
    assert store.made('guide', 600, make) == ['show'] and len(made) == 1  # kept
    store.now = 2000
    assert store.made('guide', 600, make) == ['show'] and len(made) == 2  # made again
    store.now = 3000
    assert store.made('guide', 600, make) == ['show'] and len(made) == 3  # failed: the kept one
    store.keep()
    offline = sportshub.Store(path, 99999, online=False)
    assert offline.made('guide', 600, make) == ['show'] and len(made) == 3


def test_on_tv_to_come_is_matches_not_the_shows_between(monkeypatch):
    import datetime
    from resources.lib.silokodi import tvrows
    now = calendar.timegm((2026, 12, 13, 18, 0, 0))
    utc = datetime.timezone.utc

    def entry(title, hours, name='Sky Sports Main Event'):
        start = datetime.datetime.fromtimestamp(now + hours * 3600, utc)
        return {'name': name, 'title': title, 'desc': '', 'start': start, 'stop': start + datetime.timedelta(hours=2),
                'icon': ''}
    entries = [entry('Napoli v AC Milan', 1), entry('Ref Watch', 2), entry('NHL: Columbus at NY Rangers', 3),
               entry('NFL Rams @ 49ers', 4), entry('Real Madrid v Osasuna', 60)]
    monkeypatch.setattr(tvrows, 'read', lambda location, timeout=60: b'')
    monkeypatch.setattr(tvrows, 'programmes', lambda data, names, moment: entries)
    shows = sportshub.guide_sport(now, {'Sky Sports Main Event': 'Sky Sports'}, {}, 'guide.xml')
    # Two days ahead: not the one in 60 hours.
    assert [s['title'] for s in shows] == ['Napoli v AC Milan', 'NHL: Columbus at NY Rangers', 'NFL Rams @ 49ers']
    assert shows[0]['start'] == now + 3600 and shows[0]['channels'] == ['Sky Sports Main Event']
