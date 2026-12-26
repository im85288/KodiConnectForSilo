# -*- coding: utf-8 -*-
"""Goals in a row: the IPTV playlist server's kept goals (its goals.py), played one
after another from the match centre or the options panel, then the match live again."""
import json

import pytest

from resources.lib.silokodi import highlights, matchcentre, options, service

from test_highlights import ListItem, Reply

SERVER = 'http://playlist.example:8097'
MATCH = '20261219-1230-brentford-v-newcastle'
SETS = [{'id': '20261226-1500-newcastle-v-arsenal', 'event': '401879300', 'title': 'Newcastle v Arsenal',
         'scored': 1, 'complete': False, 'goals': [{'minute': "12'", 'text': 'Saka', 'score': '0-1', 'url': ''}]},
        {'id': MATCH, 'event': '401879203', 'title': 'Brentford v Newcastle', 'scored': 3, 'complete': True,
         'goals': [{'minute': "4'", 'text': 'Ouattara', 'score': '1-0', 'url': '/highlights/%s-goal-1.ts' % MATCH},
                   {'minute': "34'", 'text': 'Barnes', 'score': '1-1', 'url': '/highlights/%s-goal-2.ts' % MATCH},
                   {'minute': "40'", 'text': 'Isak', 'score': '1-2', 'url': ''}]}]  # not kept (yet)


def test_the_servers_goals(monkeypatch):
    asked = []
    monkeypatch.setattr(highlights.requests, 'get', lambda url, timeout: asked.append(url) or Reply(json.dumps(
        SETS + [{'id': 'no event'}, 'junk'])))
    found = highlights.goal_sets(SERVER)
    assert [s['id'] for s in found] == [s['id'] for s in SETS] and asked == [SERVER + '/goals.json']
    assert [g['text'] for g in highlights.kept_goals('401879203', found)] == ['Ouattara', 'Barnes']
    assert highlights.kept_goals('401879300', found) == []  # listed, none kept yet
    assert highlights.kept_goals('', found) == [] and highlights.kept_goals('1', found) == []
    assert highlights.goal_sets('') == []
    monkeypatch.setattr(highlights.requests, 'get', lambda url, timeout: Reply('nope', 500))
    assert highlights.goal_sets(SERVER) == []
    assert highlights.goals_url('401879203') == 'plugin://plugin.video.kodiconnectforsilo/?mode=goals&event=401879203'
    assert highlights.goals_url('401879203', 361).endswith('&event=401879203&back=361')


class PlayList(object):
    def __init__(self, kind):
        self.kind, self.items, self.position = kind, [], -1

    def clear(self):
        self.items[:] = []

    def add(self, address, item):
        self.items.append((address, item))

    def size(self):
        return len(self.items)

    def getposition(self):
        return self.position

    def __getitem__(self, n):
        address = self.items[n][0]
        return type('Item', (), {'getPath': lambda self: address})()


@pytest.fixture(autouse=True)
def queue(monkeypatch):
    """Kodi's video queue, empty."""
    import xbmc
    queue = PlayList(1)
    monkeypatch.setattr(xbmc, 'PLAYLIST_VIDEO', 1, raising=False)
    monkeypatch.setattr(xbmc, 'PlayList', lambda kind: queue, raising=False)
    return queue


def test_play_them_one_after_another(monkeypatch):
    import xbmc
    import xbmcgui
    playlists, played, closed, told, props = [], [], [], [], {'reel.back': 'old'}
    monkeypatch.setattr(xbmcgui, 'ListItem', ListItem, raising=False)
    monkeypatch.setattr(xbmc, 'PLAYLIST_VIDEO', 1, raising=False)
    monkeypatch.setattr(xbmc, 'PlayList', lambda kind: playlists.append(PlayList(kind)) or playlists[-1], raising=False)
    monkeypatch.setattr(xbmc, 'executebuiltin', closed.append, raising=False)

    class Player(object):
        def play(self, item):
            played.append(item)
    monkeypatch.setattr(xbmc, 'Player', Player, raising=False)
    monkeypatch.setattr(highlights, 'goal_sets', lambda server=None: SETS)
    monkeypatch.setattr(highlights.kodi, 'notify', told.append)
    monkeypatch.setattr(highlights.kodi, 'string', lambda string_id: {30316: 'Goal %d of %d'}.get(string_id, str(string_id)))
    monkeypatch.setattr(highlights.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(highlights.kodi, 'clear_property', lambda key: props.pop(key, None))
    assert highlights.play_goals('401879203', back='361', server=SERVER) is True
    playlist, = playlists
    assert played == [playlist] and playlist.kind == 1
    assert [address for address, _ in playlist.items] == [SERVER + '/highlights/%s-goal-1.ts' % MATCH,
                                                          SERVER + '/highlights/%s-goal-2.ts' % MATCH]
    first = playlist.items[0][1]
    assert first.tag.values == {'title': "Goal 1 of 2: 4' Ouattara", 'plot': 'Brentford v Newcastle  ·  1-0'}
    assert first.settings['mime'] == 'video/mp2t' and first.settings['lookup'] is False
    assert closed == ['Dialog.Close(1187)', 'Dialog.Close(1186)', 'Dialog.Close(1184)']
    assert props == {'reel.back': '361'}
    assert highlights.play_goals('401879203', server=SERVER) is True
    assert props == {}  # nothing to go back to: a finished match
    assert highlights.play_goals('401879300', server=SERVER) is False
    assert told == ['30317'] and len(played) == 2


def test_one_goal_by_itself(monkeypatch, queue):
    import xbmc
    import xbmcgui
    played, closed, told, props = [], [], [], {'reel.back': 'old'}
    monkeypatch.setattr(xbmcgui, 'ListItem', ListItem, raising=False)
    monkeypatch.setattr(xbmc, 'executebuiltin', closed.append, raising=False)
    monkeypatch.setattr(xbmc, 'Player', lambda: type('Player', (), {'play': lambda self, item: played.append(item)})(),
                        raising=False)
    timed = json.loads(json.dumps(SETS))
    for goal, at in zip(timed[1]['goals'], (1000, 1200, 1400)):
        goal['at'] = at
    monkeypatch.setattr(highlights, 'goal_sets', lambda server=None: timed)
    monkeypatch.setattr(highlights.kodi, 'notify', told.append)
    monkeypatch.setattr(highlights.kodi, 'string', lambda string_id: {30316: 'Goal %d of %d'}.get(string_id, str(string_id)))
    monkeypatch.setattr(highlights.kodi, 'clear_property', lambda key: props.pop(key, None))
    assert highlights.play_goal('401879203', 1190, SERVER) is True  # ESPN put its time right since
    (address, item), = queue.items
    assert played == [queue] and address == SERVER + '/highlights/%s-goal-2.ts' % MATCH
    assert item.tag.values['title'] == "Goal 2 of 2: 34' Barnes"  # its number among the match's
    assert closed == ['Dialog.Close(1187)', 'Dialog.Close(1186)', 'Dialog.Close(1184)']
    assert props == {}  # nothing to go back to
    # Not kept, too far off, another match, no server: nothing plays, nothing's said (the catch-up is tried).
    for event_id, at, server in (('401879203', 1400, SERVER), ('401879203', 5000, SERVER), ('401879300', 1000, SERVER),
                                 ('', 1000, SERVER), ('401879203', 0, SERVER), ('401879203', 1000, '')):
        assert highlights.play_goal(event_id, at, server) is False, (event_id, at, server)
    assert not told and len(played) == 1


def test_after_each_goal():
    goal = SERVER + '/highlights/%s-goal-2.ts' % MATCH
    assert highlights.reel_next(True, goal) == 'wait'  # the next one's on
    assert highlights.reel_next(False, goal) == 'wait'  # Next pressed
    assert highlights.reel_next(True, '') == 'live'  # the last one ended
    assert highlights.reel_next(False, '') == 'done'  # stopped
    assert highlights.reel_next(True, 'pvr://channels/tv/All/1.pvr') == 'done'  # something else started


class FakeService(object):
    def __init__(self):
        self.timers = []

    def later(self, delay, func, *args):
        self.timers.append((delay, func, args))


def test_the_service_goes_back_to_the_match_live(monkeypatch):
    from resources.lib.silokodi import moments
    props, live = {'reel.back': '361'}, []
    monkeypatch.setattr(service.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(service.kodi, 'clear_property', lambda key: props.pop(key, None))
    monkeypatch.setattr(moments, 'play_live', live.append)
    fake = FakeService()
    player = service.Player(fake)
    playing = ['']
    player.isPlaying = lambda: bool(playing[0])
    player.getPlayingFile = lambda: playing[0]
    player.reel_check(True)
    (delay, func, args), = fake.timers
    assert delay == highlights.REEL_WAIT
    playing[0] = SERVER + '/highlights/%s-goal-2.ts' % MATCH
    func(*args)
    assert live == [] and props == {'reel.back': '361'}  # the next goal
    playing[0] = ''
    func(*args)
    assert live == ['361'] and props == {}
    fake.timers[:] = []
    player.reel_check(True)
    assert fake.timers == []  # no reel


def test_stopped_stays_stopped(monkeypatch):
    from resources.lib.silokodi import moments
    props, live = {'reel.back': '361'}, []
    monkeypatch.setattr(service.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(service.kodi, 'clear_property', lambda key: props.pop(key, None))
    monkeypatch.setattr(moments, 'play_live', live.append)
    player = service.Player(FakeService())
    player.isPlaying = lambda: False
    player.reel_after(False)
    assert live == [] and props == {}


GOAL = SERVER + '/highlights/%s-goal-%%d.ts' % MATCH


@pytest.mark.parametrize('ended', [True, False])
def test_the_goals_leave_kodis_queue_once_they_are_over(monkeypatch, queue, ended):
    """A finished match's goals (no channel to go back to), played or stopped."""
    monkeypatch.setattr(service.kodi, 'get_property', lambda key: '')
    monkeypatch.setattr(service.kodi, 'clear_property', lambda key: None)
    for n in (1, 2):
        queue.add(GOAL % n, None)
    queue.position = 1
    fake, playing = FakeService(), [GOAL % 2]
    player = service.Player(fake)
    player.isPlaying = lambda: bool(playing[0])
    player.getPlayingFile = lambda: playing[0]
    player.reel_check(ended)
    (delay, func, args), = fake.timers
    func(*args)
    assert queue.size() == 2  # the next goal's on
    playing[0] = ''
    func(*args)
    assert queue.size() == 2  # or still loading
    queue.position = -1
    func(*args)
    assert queue.size() == 0
    fake.timers[:] = []
    player.reel_check(ended)
    assert fake.timers == []


def test_something_else_started_over_a_goal_empties_the_queue(queue):
    queue.add(GOAL % 1, None)
    queue.position = 0
    highlights.clear_reel('plugin://plugin.video.example/?id=1')
    assert queue.size() == 0


def test_a_queue_that_changes_as_it_is_read_counts_as_none(monkeypatch, queue):
    queue.add(GOAL % 1, None)

    def gone(self, n):
        raise RuntimeError('out of range')
    monkeypatch.setattr(PlayList, '__getitem__', gone)
    assert highlights.reel_queue() is None


@pytest.mark.parametrize('others', [['plugin://plugin.video.example/?id=1'], [GOAL % 1, 'plugin://plugin.video.example/?id=1']])
def test_a_queue_with_anything_else_in_it_is_left_alone(monkeypatch, queue, others):
    monkeypatch.setattr(service.kodi, 'get_property', lambda key: '')
    for address in others:
        queue.add(address, None)
    fake = FakeService()
    service.Player(fake).reel_check(True)
    highlights.clear_reel('')
    assert fake.timers == [] and queue.size() == len(others)


def centre(monkeypatch, **values):
    props = dict({'mc.event': '401879203'}, **values)
    monkeypatch.setattr(matchcentre.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(matchcentre.kodi, 'set_property', props.__setitem__)
    return props


def test_the_centre_offers_them_and_the_match_live_after(monkeypatch):
    props = centre(monkeypatch, **{'mc.state': 'in', 'mc.live': '1',
                                   'mc.play': 'plugin://plugin.video.kodiconnectforsilo/?mode=play_channel&id=361'})
    assert matchcentre.offer_goals(SETS) is True
    assert props['mc.goals'] == '2'
    assert props['mc.goals_play'] == highlights.goals_url('401879203', '361')
    props.update({'mc.play': 'plugin://plugin.video.kodiconnectforsilo/?mode=tv_watch&ids=362,361'})
    matchcentre.offer_goals(SETS)
    assert props['mc.goals_play'].endswith('&back=362')  # the first of its channels
    props.update({'mc.state': 'post', 'mc.live': ''})
    matchcentre.offer_goals(SETS)
    assert props['mc.goals_play'] == highlights.goals_url('401879203')  # over: nothing to go back to
    props['mc.event'] = '401879300'
    assert matchcentre.offer_goals(SETS) is False
    assert props['mc.goals'] == props['mc.goals_play'] == ''


def test_open_match_asks_once_its_kicked_off(monkeypatch):
    props = centre(monkeypatch)
    asked = []
    monkeypatch.setattr(matchcentre, 'offer_goals', lambda: asked.append(props['mc.state']))
    monkeypatch.setattr(matchcentre, 'offer_highlights', lambda answer: None)

    def publish(state):
        def answered(event_id):
            props['mc.state'] = state
            return {'header': {}}
        return answered
    for state in ('pre', 'in', 'post'):
        props['mc.goals'] = 'left over'
        monkeypatch.setattr(matchcentre, 'publish', publish(state))
        matchcentre.open_match('401879203')
        assert props['mc.goals'] == ''
    assert asked == ['in', 'post']


def test_the_panels_goals_start_with_them(monkeypatch):
    props, played = {}, []
    monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(options.kodi, 'string', lambda string_id: 'string %d' % string_id)
    monkeypatch.setattr(highlights, 'goal_sets', lambda server=None: SETS)
    target = {'channelid': 361, 'when': 'now', 'moments': {'event': '401879203', 'goals': [
        {'at': 1, 'minute': "4'", 'text': 'Ouattara', 'score': '1-0'},
        {'at': 2, 'minute': "34'", 'text': 'Barnes', 'score': '1-1'},
        {'at': 3, 'minute': "40'", 'text': 'Isak', 'score': '1-2'}]}}
    options.show_goals(target)
    assert [props['opt.%d.key' % n] for n in range(1, 6)] == ['reel', 'goal.1', 'goal.2', 'goal.3', 'back']
    assert (props['opt.1.label'], props['opt.1.label2'], props['opt.1.icon']) == ('string 30315', '2', 'silo/goal_net.png')
    target['moments']['event'] = '401879300'  # none kept
    options.show_goals(target)
    assert props['opt.1.key'] == 'goal.1'
    # OK on it: the match's goals, then the channel live while it's on
    monkeypatch.setattr(highlights, 'play_goals', lambda event_id, back='': played.append((event_id, back)))
    for when, back in (('now', 361), ('past', '')):
        target.update(when=when, moments=dict(target['moments'], event='401879203'))
        props.update({'opt.target': json.dumps(target), 'opt.1.key': 'reel'})
        monkeypatch.setattr(options.kodi, 'get_property', lambda key: props.get(key, ''))
        options.run('1')
        assert played[-1] == ('401879203', back)


def test_a_match_has_more_goals_than_rows(monkeypatch):
    props = {}
    monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(options.kodi, 'string', lambda string_id: '')
    monkeypatch.setattr(highlights, 'goal_sets', lambda server=None: SETS)
    goals = [{'at': n, 'minute': "%d'" % n, 'text': 'x', 'score': ''} for n in range(options.SLOTS - 1)]
    options.show_goals({'moments': {'event': '401879203', 'goals': goals}})
    keys = [props['opt.%d.key' % n] for n in range(1, options.SLOTS + 1)]
    assert keys[0] == 'reel' and keys[-1] == 'back' and len(keys) == options.SLOTS
