# -*- coding: utf-8 -*-
"""A match's moments in catch-up (moments.py) and the options panel's From
kick-off, Second half and Goals (options.py)."""
import calendar
import json
import time

import xbmc

from resources.lib.silokodi import kodi, matchcentre, moments, options
from resources.lib.silokodi.sportshub import Store, score_text

UTC = lambda *parts: calendar.timegm(parts + (0,) * (6 - len(parts)))  # noqa: E731
KICK_OFF = UTC(2026, 8, 23, 15, 31, 53)
SECOND_HALF = UTC(2026, 8, 23, 16, 33, 44)
ELANGA, OWN_GOAL, PENALTY = UTC(2026, 8, 23, 15, 36, 4), UTC(2026, 8, 23, 16, 42, 46), UTC(2026, 8, 23, 17, 26, 50)
PROGRAMME = UTC(2026, 8, 23, 15, 0)  # Sky Sports Premier League's, 16:00 to 19:00 BST


def stamp(seconds):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(seconds))


def team(team_id, name):
    return {'id': team_id, 'displayName': name, 'shortDisplayName': name.split()[0], 'name': name,
            'location': name.split()[0]}


def key_event(kind, at=0, minute='', side='', who=''):
    found = {'type': {'text': kind}, 'clock': {'displayValue': minute}}
    if at:
        found['wallclock'] = stamp(at)
    if side:
        found['team'] = {'id': side}
    if who:
        found['participants'] = [{'athlete': {'displayName': who}}]
    return found


def summary(state='post'):
    return {'header': {'competitions': [{
        'date': '2026-08-23T15:30Z', 'status': {'type': {'state': state}},
        'competitors': [{'homeAway': 'home', 'team': team('361', 'Newcastle United')},
                        {'homeAway': 'away', 'team': team('364', 'Liverpool')}]}]},
        'keyEvents': [
            key_event('Kickoff', KICK_OFF, "0'"),
            key_event('Goal', ELANGA, "5'", '361', 'Anthony Elanga'),
            key_event('Yellow Card', ELANGA + 1200, "25'", '361', 'Yoane Wissa'),
            key_event('Halftime', SECOND_HALF - 900, "45'+2'"),
            key_event('Start 2nd Half', SECOND_HALF, "46'"),
            # ESPN's team for an own goal is the side it counts for.
            key_event('Own Goal', OWN_GOAL, "55'", '364', 'Dan Burn'),
            key_event('Goal - Header', 0, "57'", '361', 'Joe Willock'),  # no time: counted, not listed
            key_event('Penalty - Scored', PENALTY, "90'+9'", '364', 'Dominik Szoboszlai')]}


def scoreboard(*matches):
    return {'events': [{'id': event_id, 'date': date, 'competitions': [{'date': date, 'competitors': [
        {'homeAway': 'home', 'team': team('1', home)}, {'homeAway': 'away', 'team': team('2', away)}]}]}
        for event_id, home, away, date in matches]}


def test_espns_time_of_a_moment_to_the_second():
    assert matchcentre.wall_seconds('2026-08-23T15:36:04Z') == ELANGA
    assert matchcentre.wall_seconds('2026-08-23T15:36:04.000Z') == ELANGA
    assert matchcentre.wall_seconds('2026-08-23T15:30Z') == UTC(2026, 8, 23, 15, 30)
    assert matchcentre.wall_seconds('') == 0 and matchcentre.wall_seconds('soon') == 0


def test_the_match_centres_timeline_rows_say_when_from_kick_off():
    values = matchcentre.summary_values(summary())
    assert (values['ev.1.text'], values['ev.1.at']) == ('Anthony Elanga', str(ELANGA))
    assert values['ev.4.text'] == 'Joe Willock' and values['ev.4.at'] == ''  # ESPN gave no time
    assert values['ev.6.at'] == ''
    assert matchcentre.summary_values(summary('pre'))['ev.1.at'] == ''  # no catch-up before kick-off


def test_a_matchs_moments_with_the_score_after_each_goal():
    found = moments.match_moments(summary())
    assert (found['state'], found['kick_off'], found['second_half']) == ('post', KICK_OFF, SECOND_HALF)
    assert (found['home_words'], found['away_words']) == (['newcastle'], ['liverpool'])
    assert found['kickoff'] == UTC(2026, 8, 23, 15, 30)
    assert [(g['minute'], g['text'], g['score'], g['at']) for g in found['goals']] == [
        ("5'", 'Elanga', score_text(1, 0), ELANGA),
        ("55'", 'Burn (og)', score_text(1, 1), OWN_GOAL),
        ("90'+9'", 'Szoboszlai (pen)', score_text(2, 2), PENALTY)]
    first_half = summary('in')
    first_half['keyEvents'] = first_half['keyEvents'][:2]
    assert moments.match_moments(first_half)['second_half'] == 0


def test_a_scorers_name_short_enough_for_the_panel():
    assert moments.scorer({'who': 'Virgil van Dijk', 'text': 'Virgil van Dijk'}) == 'van Dijk'
    assert moments.scorer({'who': 'Rodri', 'text': 'Rodri (penalty)'}) == 'Rodri (pen)'
    assert moments.scorer({'who': '', 'text': 'Goal'}) == 'Goal'


def store_answering(tmp_path, answers, asked):
    def get(url, **params):
        asked.append((url.split('/soccer/')[1], params))
        return answers.get(url.split('/soccer/')[1].split('/')[0])
    return Store(str(tmp_path / 'moments.json'), PROGRAMME, get=get)


def test_a_programmes_match_from_the_premier_leagues_day_first(tmp_path):
    asked = []
    store = store_answering(tmp_path, {'eng.1': scoreboard(('401879319', 'Newcastle United', 'Liverpool',
                                                            '2026-08-23T15:30Z'))}, asked)
    assert moments.event(store, 'Live: Newcastle v Liverpool', PROGRAMME, PROGRAMME + 3 * 3600) == '401879319'
    assert asked == [('eng.1/scoreboard', {'dates': '20260823'})]
    # Kept: asked once a day.
    assert moments.event(store, 'Live: Newcastle v Liverpool', PROGRAMME, PROGRAMME + 3 * 3600) == '401879319'
    assert len(asked) == 1


def test_other_football_from_all_of_the_days_matches(tmp_path):
    asked = []
    store = store_answering(tmp_path, {'eng.1': scoreboard(), 'all': scoreboard(
        ('7', 'Celtic', 'Rangers', '2026-08-23T15:30Z'), ('8', 'Celtic', 'Rangers', '2026-08-30T15:30Z'))}, asked)
    assert moments.event(store, 'Live: Celtic v Rangers', PROGRAMME, PROGRAMME + 3 * 3600) == '7'
    assert asked[1] == ('all/scoreboard', {'dates': '20260823', 'limit': 400})


def test_no_match_for_a_programme_that_isnt_one(tmp_path):
    asked = []
    store = store_answering(tmp_path, {'eng.1': scoreboard(('1', 'Arsenal', 'Chelsea', '2026-08-23T15:30Z'),
                                                           ('2', 'Arsenal', 'Chelsea', '2026-08-23T16:00Z'))}, asked)
    assert moments.event(store, 'Soccer Saturday', PROGRAMME, PROGRAMME + 3 * 3600) == '' and not asked
    assert moments.event(store, 'Live: Spurs v Leeds', PROGRAMME, PROGRAMME + 3 * 3600) == ''
    # Two matches between the sides in the programme: not sure which.
    assert moments.event(store, 'Live: Arsenal v Chelsea', PROGRAMME, PROGRAMME + 3 * 3600) == ''
    # A match kicking off after the programme isn't its.
    assert moments.event(store, 'Live: Arsenal v Chelsea', PROGRAMME - 4 * 3600, PROGRAMME - 3600) == ''


def test_kept_answers_older_than_catch_up_are_forgotten(tmp_path):
    store = Store(str(tmp_path / 'moments.json'), PROGRAMME)
    store.data['answers'] = {'old': {'at': PROGRAMME - 9 * 86400, 'value': 1}, 'new': {'at': PROGRAMME - 86400, 'value': 2}}
    moments.keep(store)
    assert list(json.loads((tmp_path / 'moments.json').read_text())['answers']) == ['new']


def test_a_moment_plays_from_a_whole_minute_just_before_it():
    for moment in (ELANGA, KICK_OFF, SECOND_HALF, UTC(2026, 8, 23, 15, 36, 0)):
        start = moments.start_at(moment)
        assert start % 60 == 0 and moment - moments.BUILD_UP + moments.BEHIND - 60 < start
        assert start <= moment - moments.BUILD_UP + moments.BEHIND


def test_the_pictures_time_of_day():
    assert moments.clock_seconds('16:03:13') == 16 * 3600 + 3 * 60 + 13
    assert moments.clock_seconds('4:03:13 PM') == 16 * 3600 + 3 * 60 + 13
    assert moments.clock_seconds('12:00:05 AM') == 5 and moments.clock_seconds('12:30:00 PM') == 45000
    assert moments.clock_seconds('8:03') == 8 * 3600 + 180
    assert moments.clock_seconds('') is None and moments.clock_seconds('Live') is None


def test_the_pictures_time_is_on_the_day_nearest_the_moment(monkeypatch):
    monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: '23:59:30', raising=False)
    midnight = time.mktime((2026, 12, 19, 0, 0, 0, 0, 0, -1))
    assert moments.picture_time(midnight + 10) == midnight - 30
    assert moments.picture_time(midnight + 23 * 3600) == midnight + 86400 - 30
    monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: '', raising=False)
    assert moments.picture_time(midnight) is None


def guide_time(seconds):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(seconds))


def channel(channel_id, label, archive=True, number=1, now=None, hidden=False):
    return {'channelid': channel_id, 'label': label, 'hasarchive': archive, 'channelnumber': number,
            'hidden': hidden, 'broadcastnow': now or {}}


MATCH = {'kick_off': KICK_OFF, 'kickoff': UTC(2026, 8, 23, 15, 30), 'home_words': ['newcastle'],
         'away_words': ['liverpool']}


def test_catch_up_showing_the_match_on_now(monkeypatch):
    asked = []
    monkeypatch.setattr(moments.kodi, 'jsonrpc', lambda method, **params: asked.append(method))
    on_now = {'title': 'Live: Newcastle v Liverpool', 'starttime': guide_time(PROGRAMME)}
    found = moments.search(MATCH, [channel(1, 'Sky Sports Main Event', archive=False, now=on_now),
                                   channel(2, 'Sky Sports Premier League', number=2, now=on_now),
                                   channel(9, 'Sky Sports News', number=9, now={'title': 'Sky Sports News',
                                                                                'starttime': guide_time(PROGRAMME)})])
    assert found == [{'channelid': 2, 'name': 'Sky Sports Premier League', 'start': PROGRAMME}] and not asked


def test_catch_up_showing_a_past_match_from_each_channels_guide(monkeypatch):
    guides = {2: [{'title': 'Premier League Darts', 'starttime': guide_time(PROGRAMME - 86400)},
                  {'title': 'Newcastle v Liverpool', 'starttime': guide_time(PROGRAMME)}],
              22: [{'title': 'Live: Newcastle United v Liverpool', 'starttime': guide_time(PROGRAMME + 1800)}],
              23: [{'title': 'Newcastle v Liverpool', 'starttime': guide_time(PROGRAMME - 5 * 3600)}]}  # too early
    asked = []

    def jsonrpc(method, channelid=None, **params):
        asked.append(channelid)
        return {'broadcasts': guides.get(channelid, [])}
    monkeypatch.setattr(moments.kodi, 'jsonrpc', jsonrpc)
    found = moments.search(MATCH, [channel(23, 'TNT Sports 2', number=23), channel(22, 'TNT Sports 1', number=22),
                                   channel(2, 'Sky Sports Premier League', number=2),
                                   channel(1, 'Sky Sports Main Event', archive=False),
                                   channel(5, 'Hidden', hidden=True)])
    assert [(f['name'], f['start']) for f in found] == [('Sky Sports Premier League', PROGRAMME),
                                                        ('TNT Sports 1', PROGRAMME + 1800)]
    assert asked == [2, 22, 23]


def test_a_programmes_moments_and_its_catch_up(monkeypatch, tmp_path):
    monkeypatch.setattr(moments.kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(moments, 'event', lambda store, title, start, stop: '401879319')
    monkeypatch.setattr(moments, 'moments', lambda store, event_id: moments.match_moments(summary('in')))
    searched = []
    monkeypatch.setattr(moments, 'search', lambda found: searched.append(1) or [
        {'channelid': 2, 'name': 'Sky Sports Premier League', 'start': PROGRAMME}])
    show = {'start': PROGRAMME, 'end': PROGRAMME + 3 * 3600}
    found, showing = moments.for_programme(channel(2, 'Sky Sports Premier League'), show, 'Newcastle v Liverpool',
                                           PENALTY + 60)
    assert found['kick_off'] == KICK_OFF and showing['channelid'] == 2 and not searched  # its own catch-up
    found, showing = moments.for_programme(channel(1, 'Sky Sports Main Event', archive=False), show,
                                           'Newcastle v Liverpool', PENALTY + 60)
    assert showing['name'] == 'Sky Sports Premier League' and searched
    # Before kick-off, or not a match: nothing.
    assert moments.for_programme(channel(2, 'x'), show, 'Newcastle v Liverpool', KICK_OFF - 60) == (None, None)
    assert moments.for_programme(channel(2, 'x'), show, 'Soccer Saturday', PENALTY) == (None, None)


class Picture(object):
    """Kodi playing catch-up: the picture's time, moved by Player.Open and Player.Seek."""

    def __init__(self, monkeypatch, playing, position):
        self.playing, self.position, self.calls = playing, position, []
        monkeypatch.setattr(moments.kodi, 'jsonrpc', self.jsonrpc)
        monkeypatch.setattr(moments, 'picture_time', lambda near: self.position)
        monkeypatch.setattr(moments, 'wait', lambda seconds, done: done())
        from resources.lib.silokodi import tvrows
        monkeypatch.setattr(tvrows, 'playing_channel', lambda: self.playing)

        class Started(object):
            def __init__(self):
                self.began = True
        monkeypatch.setattr(xbmc, 'Player', Started, raising=False)

    def jsonrpc(self, method, **params):
        self.calls.append((method, params))
        if method == 'PVR.GetBroadcasts':
            return {'broadcasts': [{'broadcastid': 77, 'starttime': guide_time(PROGRAMME)}]}
        if method == 'Player.Open':
            self.playing, self.position = 2, PROGRAMME
        if method == 'Player.Seek':
            self.position += params['value']['seconds']
        return {}


def test_the_channel_playing_seeks_once(monkeypatch):
    picture = Picture(monkeypatch, playing=2, position=PENALTY + 600)
    at = moments.start_at(ELANGA)
    assert moments.play(2, PROGRAMME, at) and picture.position == at
    assert [c[0] for c in picture.calls] == ['Player.Seek']


def test_another_channel_opens_the_catch_up_then_seeks(monkeypatch):
    picture = Picture(monkeypatch, playing=9, position=None)
    at = moments.start_at(SECOND_HALF)
    assert moments.play(2, PROGRAMME, at) and picture.position == at
    assert picture.calls[1:] == [('Player.Open', {'item': {'broadcastid': 77}}),
                                 ('Player.Seek', {'playerid': 1, 'value': {'seconds': at - PROGRAMME}})]


def test_start_over_through_another_channel_opens_its_programme(monkeypatch):
    picture = Picture(monkeypatch, playing=None, position=None)
    assert moments.play(2, PROGRAMME)
    assert [c[0] for c in picture.calls] == ['PVR.GetBroadcasts', 'Player.Open']


def test_a_programme_gone_from_the_guide_says_so(monkeypatch):
    picture = Picture(monkeypatch, playing=None, position=None)
    told = []
    monkeypatch.setattr(moments.kodi, 'notify', told.append)
    assert not moments.play(2, PROGRAMME + 60, moments.start_at(ELANGA)) and told
    assert 'Player.Open' not in [c[0] for c in picture.calls]


def centre(monkeypatch, tmp_path, props, shown):
    monkeypatch.setattr(moments.kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(moments.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(moments, 'moments', lambda store, event_id: dict(MATCH, goals=[]))
    monkeypatch.setattr(moments, 'showings', lambda store, event_id, found: shown)
    played, closed, told = [], [], []
    monkeypatch.setattr(moments, 'play', lambda *args: played.append(args) or True)
    monkeypatch.setattr(xbmc, 'executebuiltin', closed.append, raising=False)
    monkeypatch.setattr(moments.kodi, 'notify', told.append)
    return played, closed, told


def test_ok_on_a_match_centre_row_plays_its_moment(monkeypatch, tmp_path):
    shown = [{'channelid': 2, 'name': 'Sky Sports Premier League', 'start': PROGRAMME}]
    played, closed, _ = centre(monkeypatch, tmp_path, {'mc.event': '401879319', 'mc.ev.1.at': str(ELANGA)}, shown)
    assert moments.from_centre('1', now=PENALTY)
    assert played == [(2, PROGRAMME, moments.start_at(ELANGA))]
    assert closed == ['Dialog.Close(1187)', 'Dialog.Close(1186)', 'Dialog.Close(1184)']


def test_a_match_centre_row_without_catch_up_says_so(monkeypatch, tmp_path):
    played, closed, told = centre(monkeypatch, tmp_path, {'mc.event': '401879319', 'mc.ev.1.at': str(ELANGA)}, [])
    assert not moments.from_centre('1', now=PENALTY) and told and not played and not closed
    played, _, told = centre(monkeypatch, tmp_path, {'mc.event': '401879319'}, [])
    assert not moments.from_centre('2', now=PENALTY) and not told and not played  # a row ESPN gave no time


def test_a_goal_of_a_match_that_s_over_plays_its_kept_clip(monkeypatch, tmp_path):
    from resources.lib.silokodi import highlights
    shown = [{'channelid': 2, 'name': 'Sky Sports Premier League', 'start': PROGRAMME}]
    row = {'mc.event': '401879319', 'mc.ev.1.at': str(ELANGA), 'mc.ev.1.kind': 'goal'}
    kept, clips = [True], []
    monkeypatch.setattr(highlights, 'play_goal', lambda event_id, at: clips.append((event_id, at)) or kept[0])

    def press(state, shown, **changed):
        clips[:] = []
        played, _, told = centre(monkeypatch, tmp_path, dict(row, **dict({'mc.state': state}, **changed)), shown)
        return moments.from_centre('1', now=PENALTY), len(clips), len(played), len(told)
    assert press('post', shown) == (True, 1, 0, 0)  # at once, not from the catch-up
    assert press('post', []) == (True, 1, 0, 0)  # a week later: the catch-up is gone
    assert press('in', shown) == (True, 0, 1, 0)  # on now: the match goes on from the goal
    assert press('in', []) == (True, 1, 0, 0)  # on now, on no channel with catch-up
    assert press('post', shown, **{'mc.ev.1.kind': 'yellow'}) == (True, 0, 1, 0)  # only goals have clips
    kept[0] = False
    assert press('post', shown) == (True, 1, 1, 0)
    assert press('post', []) == (False, 1, 0, 1)
    assert clips == [('401879319', ELANGA)]


# ----- the options panel -----

def test_a_matchs_moments_come_first_in_the_options():
    found = moments.match_moments(summary())
    assert options.actions('now', True, True, False, False, False, found) == [
        'kick_off', 'second_half', 'goals', 'from_start', 'live']
    first_half = dict(found, second_half=0, goals=[])
    assert options.actions('past', True, False, True, False, True, first_half) == [
        'kick_off', 'iplayer', 'catchup', 'remove_recent']
    assert options.actions('future', True, False, False, False, False, found) == ['remind']


def panel(monkeypatch, target):
    props = {'opt.target': json.dumps(target)}
    for n, key in enumerate(target['keys'], 1):
        props['opt.%d.key' % n] = key
    monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(options.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(options.kodi, 'string', lambda n: {30307: 'Back', 30304: 'From kick-off'}.get(n, str(n)))
    ran = []
    monkeypatch.setattr(xbmc, 'executebuiltin', ran.append, raising=False)
    return props, ran


TARGET = {'channel': 'Sky Sports Main Event', 'channelid': 1, 'start': PROGRAMME, 'title': 'Newcastle v Liverpool',
          'keys': ['kick_off', 'second_half', 'goals', 'from_start', 'live'],
          'label2s': {'kick_off': '16:31', 'second_half': '17:33', 'goals': '3', 'from_start': '16:00'},
          'showing': {'channelid': 2, 'name': 'Sky Sports Premier League', 'start': PROGRAMME}, 'simulcast': True,
          'moments': options.moment_target(moments.match_moments(summary()))}


def test_goals_lists_them_in_the_panel_and_back_returns(monkeypatch):
    props, ran = panel(monkeypatch, TARGET)
    options.run('3')
    assert 'Dialog.Close(1181)' not in ran and ran[-1] == 'SetFocus(5690,0,absolute)'
    assert [props['opt.%d.key' % n] for n in range(1, 6)] == ['goal.1', 'goal.2', 'goal.3', 'back', '']
    assert (props['opt.1.label'], props['opt.1.label2'], props['opt.1.icon']) == (
        "5'  Elanga", score_text(1, 0), 'silo/sports_hub.png')
    assert (props['opt.4.label'], props['opt.4.icon'], props['opt.list']) == ('Back', 'silo/arrow_left.png', 'goals')
    options.run('back')  # Back on the remote (Skyline's list, while opt.list is goals)
    assert [props['opt.%d.key' % n] for n in range(1, 7)] == TARGET['keys'] + ['']
    assert (props['opt.1.label'], props['opt.1.label2'], props['opt.4.label2']) == ('From kick-off', '16:31', '16:00')
    assert props['opt.list'] == '' and ran[-1] == 'SetFocus(5690,2,absolute)'
    assert 'Dialog.Close(1181)' not in ran


def test_a_goal_plays_from_just_before_it(monkeypatch):
    props, ran = panel(monkeypatch, TARGET)
    options.run('3')
    played = []
    monkeypatch.setattr(moments, 'play', lambda *args: played.append(args) or True)
    options.run('2')  # 55' Dan Burn (own goal)
    assert ran[-2:] == ['Dialog.Close(1181)', 'Dialog.Close(1183)']  # the panel, then Live TV's banner
    assert played == [(2, PROGRAMME, moments.start_at(OWN_GOAL))]


def test_a_goal_in_the_panel_plays_its_kept_clip_once_its_programme_is_over(monkeypatch):
    from resources.lib.silokodi import highlights
    played, clips, kept = [], [], [True]
    monkeypatch.setattr(moments, 'play', lambda *args: played.append(args) or True)
    monkeypatch.setattr(highlights, 'kept_goals', lambda event_id, sets=None: [])
    monkeypatch.setattr(highlights, 'play_goal', lambda event_id, at: clips.append(at) or kept[0])
    for when, has_clip, wanted in (('past', True, (1, 0)), ('past', False, (1, 1)), ('now', True, (0, 1))):
        played[:], clips[:], kept[0] = [], [], has_clip
        panel(monkeypatch, dict(TARGET, when=when))
        options.run('3')
        options.run('2')
        assert (len(clips), len(played)) == wanted, (when, has_clip)


def test_from_kick_off_and_start_over_through_the_channel_showing_it(monkeypatch):
    props, ran = panel(monkeypatch, TARGET)
    played = []
    monkeypatch.setattr(moments, 'play', lambda *args: played.append(args) or True)
    options.run('1')
    options.run('4')  # Start over: Sky Sports Main Event keeps no catch-up
    assert played == [(2, PROGRAMME, moments.start_at(KICK_OFF)), (2, PROGRAMME)]


def test_menu_on_a_match_on_a_channel_without_catch_up(monkeypatch):
    from resources.lib.silokodi import banner, iplayer, tvrows
    main_event = channel(1, 'Sky Sports Main Event', archive=False)
    shows = [{'start': PROGRAMME, 'end': PROGRAMME + 3 * 3600, 'title': 'Live: Newcastle v Liverpool',
              'broadcastid': 5}]
    monkeypatch.setattr(banner, 'shown_channel', lambda name: main_event)
    monkeypatch.setattr(banner, 'broadcasts', lambda ch, now=None: shows)
    monkeypatch.setattr(iplayer, 'on_iplayer', lambda name: False)
    monkeypatch.setattr(tvrows, 'load_reminders', lambda: {})
    showing = {'channelid': 2, 'name': 'Sky Sports Premier League', 'start': PROGRAMME}
    monkeypatch.setattr(moments, 'for_programme', lambda ch, show, title, now: (moments.match_moments(summary('in')),
                                                                               showing))
    props = {}
    monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(options.kodi, 'string', lambda n: {30271: 'From catch-up'}.get(n, str(n)))
    monkeypatch.setattr(xbmc, 'executebuiltin', lambda command: None, raising=False)
    monkeypatch.setattr(options, 'home_tint', lambda: '')
    assert options.open_for('Sky Sports Main Event', now=PENALTY + 60)
    assert [props['opt.%d.key' % n] for n in range(1, 6)] == ['kick_off', 'second_half', 'goals', 'from_start', 'live']
    assert props['opt.3.label2'] == '3' and props['opt.1.label2'] == kodi.clock(KICK_OFF)
    assert props['opt.4.label2'] == kodi.clock(PROGRAMME)
    assert props['opt.note'] == 'From catch-up  ·  Sky Sports Premier League'
    target = json.loads(props['opt.target'])
    assert target['showing'] == showing and target['simulcast'] and len(target['moments']['goals']) == 3


def test_a_catch_up_is_seeked_from_its_start_not_kodis_first_answer(monkeypatch):
    # Until the stream's first timestamps Kodi says the catch-up's live end: on
    # 2026-12-19 a seek from it landed hours early and took a second seek.
    picture = Picture(monkeypatch, playing=9, position=None)
    live_end, answered = PROGRAMME + 3 * 3600, []

    def picture_time(near):
        if picture.playing == 2 and len(answered) < 2:
            answered.append(live_end)
            return live_end
        return picture.position
    monkeypatch.setattr(moments, 'picture_time', picture_time)
    monkeypatch.setattr(moments, 'wait', lambda seconds, done: any(done() for _ in range(5)))
    at = moments.start_at(SECOND_HALF)
    assert moments.play(2, PROGRAMME, at) and picture.position == at
    assert [c for c in picture.calls if c[0] == 'Player.Seek'] == [
        ('Player.Seek', {'playerid': 1, 'value': {'seconds': at - PROGRAMME}})]


def live_picture(monkeypatch, playing, behind):
    """Kodi playing channel playing, its picture behind seconds behind now (None: no time)."""
    calls = []

    def jsonrpc(method, **params):
        calls.append((method, params))
        if method == 'Player.GetActivePlayers':
            return [] if any(c[0] == 'Player.Stop' for c in calls) else [{'playerid': 1}]
        return {}
    monkeypatch.setattr(moments.kodi, 'jsonrpc', jsonrpc)
    from resources.lib.silokodi import tvrows
    monkeypatch.setattr(tvrows, 'playing_channel', lambda: playing)
    now = time.time()
    monkeypatch.setattr(moments, 'picture_time', lambda near: None if behind is None else now - behind)
    monkeypatch.setattr(moments, 'wait', lambda seconds, done: done())
    return calls


def test_watch_live_from_the_channels_catch_up_stops_it_first(monkeypatch):
    # Kodi takes Player.Open for the channel it plays as 'full screen', its
    # catch-up too: Watch live from a goal's catch-up did nothing (2026-12-19).
    calls = live_picture(monkeypatch, playing=2, behind=900)
    moments.play_live(2)
    assert [c[0] for c in calls] == ['Player.Stop', 'Player.GetActivePlayers', 'Player.Open']
    assert calls[-1] == ('Player.Open', {'item': {'channelid': 2}})


def test_watch_live_on_the_channel_live_already_or_on_another_only_opens_it(monkeypatch):
    for playing, behind in ((2, 6), (2, None), (9, 900), (None, None)):
        calls = live_picture(monkeypatch, playing, behind)
        moments.play_live(2)
        assert calls == [('Player.Open', {'item': {'channelid': 2}})], (playing, behind)


def test_watch_in_multiview_follows_watch_live_while_the_server_has_it():
    assert options.actions('now', True, True, False, False, False, None, multiview=True) == [
        'from_start', 'live', 'multiview']
    assert options.actions('past', True, False, False, False, False, None, multiview=True) == ['catchup']
    assert options.actions('future', True, False, False, False, False, None, multiview=True) == ['remind']


def test_the_menu_offers_multiview_only_while_the_server_has_it(monkeypatch):
    from resources.lib.silokodi import banner, iplayer, tvrows
    news = channel(41, 'Sky News')
    shows = [{'start': PROGRAMME, 'end': PROGRAMME + 3 * 3600, 'title': 'Sky News Today', 'broadcastid': 5}]
    monkeypatch.setattr(banner, 'shown_channel', lambda name: news)
    monkeypatch.setattr(banner, 'broadcasts', lambda ch, now=None: shows)
    monkeypatch.setattr(iplayer, 'on_iplayer', lambda name: False)
    monkeypatch.setattr(tvrows, 'load_reminders', lambda: {})
    monkeypatch.setattr(moments, 'for_programme', lambda ch, show, title, now: (None, None))
    monkeypatch.setattr(xbmc, 'executebuiltin', lambda command: None, raising=False)
    monkeypatch.setattr(options, 'home_tint', lambda: '')
    for on, keys in (('1', ['from_start', 'live', 'multiview']), ('', ['from_start', 'live', ''])):
        props = {'mv.on': on}
        monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
        monkeypatch.setattr(options.kodi, 'get_property', lambda key: props.get(key, ''))
        assert options.open_for('Sky News', now=PROGRAMME + 60)
        assert [props['opt.%d.key' % n] for n in range(1, 4)] == keys


def test_watch_in_multiview_in_the_panel(monkeypatch):
    from resources.lib.silokodi import serviceclient
    props, ran = panel(monkeypatch, dict(TARGET, keys=TARGET['keys'] + ['multiview']))
    asked = []
    monkeypatch.setattr(serviceclient, 'ask_service', lambda path, **query: asked.append((path, query)) or {})
    options.run('6')  # Watch in Multiview
    assert ran[-2:] == ['Dialog.Close(1181)', 'Dialog.Close(1183)']
    assert asked == [('command/multiview', {'timeout': 15, 'action': 'start', 'channel': 'Sky Sports Main Event'})]


def test_watch_live_in_the_panel(monkeypatch):
    props, ran = panel(monkeypatch, TARGET)
    live = []
    monkeypatch.setattr(moments, 'play_live', live.append)
    options.run('5')  # Watch live
    assert ran[-2:] == ['Dialog.Close(1181)', 'Dialog.Close(1183)'] and live == [1]
