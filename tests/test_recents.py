# -*- coding: utf-8 -*-
"""Skyline's Recents page (recents.py): what plays and which places open,
kept in the profile's recents.json, and the page's three rows."""
import time

from resources.lib.silokodi import commands, highlights, kodi, moments, recents, service, sync, tvrows


def local(*parts):
    return int(time.mktime(tuple(parts) + (0,) * (6 - len(parts)) + (0, 0, -1)))


NOW = local(2026, 12, 20, 21, 0)  # Sunday evening
MOTD = local(2026, 12, 19, 22, 30), local(2026, 12, 19, 23, 50)  # Saturday's Match of the Day


def utc(moment):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(moment))


def broadcast(title, start, end):
    return {'title': title, 'starttime': utc(start), 'endtime': utc(end), 'thumbnail': 'motd.jpg', 'plot': 'Goals.'}


GUIDE = [broadcast('Match of the Day', *MOTD), broadcast('Film: Heat', MOTD[1], MOTD[1] + 3 * 3600),
         broadcast('News', local(2026, 12, 20, 20, 30), local(2026, 12, 20, 21, 30)),
         # Saturday's 22:30 slot on another day: only the title tells them apart
         broadcast('Late Film', local(2026, 12, 18, 22, 30), local(2026, 12, 19, 0, 30))]


class Kodi(object):
    """Kodi's answers for a channel or a file playing."""

    def __init__(self, monkeypatch, item, archive=True, labels=None, times=None, conditions=()):
        import xbmc
        self.item, self.archive, self.times, self.asked = item, archive, times, []
        self.labels = dict({'PVR.TimeShiftCur': '22:45:00', 'VideoPlayer.Title': 'Match of the Day',
                            'VideoPlayer.ChannelName': 'BBC One'}, **(labels or {}))
        self.conditions = set(conditions)
        monkeypatch.setattr(kodi, 'jsonrpc', self.jsonrpc)
        monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: self.labels.get(label, ''), raising=False)
        monkeypatch.setattr(xbmc, 'getCondVisibility', self.visible, raising=False)
        monkeypatch.setattr(tvrows, 'channel_logo', lambda name, now=None: 'logo/%s.png' % name)

    def visible(self, condition):
        return any(part.strip() in self.conditions for part in condition.split('|'))

    def jsonrpc(self, method, **params):
        self.asked.append(method)
        if method == 'Player.GetActivePlayers':
            return [{'playerid': 1, 'type': 'video'}] if self.item else []
        if method == 'Player.GetItem':
            return {'item': self.item}
        if method == 'PVR.GetChannelDetails':
            return {'channeldetails': {'channelid': params['channelid'], 'hasarchive': self.archive}}
        if method == 'PVR.GetBroadcasts':
            return {'broadcasts': GUIDE}
        if method == 'Player.GetProperties':
            return self.times
        raise AssertionError(method)


class Clock(object):
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at


CHANNEL = {'type': 'channel', 'id': 12, 'label': 'BBC One'}


def test_the_programme_a_catch_up_picture_shows(monkeypatch):
    guide = [dict(g, start=tvrows_seconds(g['starttime']), end=tvrows_seconds(g['endtime']),
                  title=g['title']) for g in GUIDE]
    # 22:45 on its day: Saturday's Match of the Day by its title, not Friday's Late Film
    programme, at = recents.programme_at(guide, 22 * 3600 + 45 * 60, 'Match of the Day', NOW)
    assert programme['title'] == 'Match of the Day' and at == local(2026, 12, 19, 22, 45)
    programme, at = recents.programme_at(guide, 22 * 3600 + 45 * 60, 'Late Film', NOW)
    assert programme['title'] == 'Late Film' and at == local(2026, 12, 18, 22, 45)
    # no title (or another): the latest showing then
    assert recents.programme_at(guide, 22 * 3600 + 45 * 60, '', NOW)[0]['title'] == 'Match of the Day'
    # live, seeked back: today's
    assert recents.programme_at(guide, 20 * 3600 + 50 * 60, 'News', NOW)[1] == local(2026, 12, 20, 20, 50)
    assert recents.programme_at(guide, 3 * 3600, 'Nothing', NOW) is None  # nothing in the guide then
    assert recents.programme_at([], 3600, '', NOW) is None


def tvrows_seconds(stamp):
    from resources.lib.silokodi.channels import utc_seconds
    return int(utc_seconds(stamp))


def test_catch_up_counts_after_a_minute_and_keeps_its_place(monkeypatch, tmp_path):
    where, clock = str(tmp_path / 'recents.json'), Clock()
    fake = Kodi(monkeypatch, CHANNEL)
    tracker = recents.Tracker(where, clock)
    tracker.sample()
    assert recents.load(where)['plays'] == {}  # zapping past it: not yet
    clock.at += 50
    fake.labels['PVR.TimeShiftCur'] = '22:45:50'
    tracker.sample()
    assert recents.load(where)['plays'] == {}
    clock.at += 10
    fake.labels['PVR.TimeShiftCur'] = '22:46:00'
    tracker.sample()
    key = 'catchup:12:%d' % MOTD[0]
    play = recents.load(where)['plays'][key]
    assert play == {'kind': 'catchup', 'channel_id': 12, 'channel': 'BBC One', 'logo': 'logo/BBC One.png',
                    'title': 'Match of the Day', 'start': MOTD[0], 'end': MOTD[1], 'position': 16 * 60,
                    'total': 80 * 60, 'art': 'motd.jpg', 'plot': 'Goals.', 'when': NOW + 60}
    assert tracker.changed
    assert fake.asked.count('PVR.GetBroadcasts') == 1  # the guide is kept a while
    # saved again only once it has moved on a minute, and as playback stops
    clock.at += 10
    fake.labels['PVR.TimeShiftCur'] = '22:46:10'
    tracker.sample()
    assert recents.load(where)['plays'][key]['position'] == 16 * 60
    clock.at += 10
    fake.labels['PVR.TimeShiftCur'] = '22:46:20'
    tracker.sample()
    tracker.stopped()
    assert recents.load(where)['plays'][key]['position'] == 16 * 60 + 20
    assert tracker.last is None and tracker.sitting == {}


def test_watched_to_its_end_it_leaves_the_row(monkeypatch, tmp_path):
    where, clock = str(tmp_path / 'recents.json'), Clock()
    fake = Kodi(monkeypatch, CHANNEL)
    tracker = recents.Tracker(where, clock)
    tracker.sample()
    clock.at += 60
    tracker.sample()
    assert recents.load(where)['plays']
    clock.at += 60
    fake.labels['PVR.TimeShiftCur'] = '23:48:30'  # 90 s left of 80 min
    tracker.sample()
    assert recents.load(where)['plays'] == {}


def test_live_and_channels_without_catch_up_are_left_out(monkeypatch, tmp_path):
    where, clock = str(tmp_path / 'recents.json'), Clock()
    fake = Kodi(monkeypatch, CHANNEL, labels={'PVR.TimeShiftCur': '20:59:30', 'VideoPlayer.Title': 'News'})
    tracker = recents.Tracker(where, clock)
    for _ in range(8):
        tracker.sample()
        clock.at += 10
    assert tracker.last is None  # live (30 s behind): not catch-up
    fake.labels['PVR.TimeShiftCur'] = ''
    tracker.sample()
    assert tracker.last is None  # Kodi gives no picture time
    fake = Kodi(monkeypatch, CHANNEL, archive=False)
    tracker = recents.Tracker(where, clock)
    tracker.sample()
    assert tracker.last is None and 'PVR.GetBroadcasts' not in fake.asked  # Resume couldn't play it
    Kodi(monkeypatch, {'type': 'episode', 'id': 4, 'file': 'plugin://x'})
    tracker.sample()
    assert tracker.last is None
    Kodi(monkeypatch, None)
    tracker.sample()
    assert tracker.last is None and recents.load(where)['plays'] == {}


KEPT = {'id': '20261219-2330-brentford-v-newcastle-united', 'title': 'Brentford v Newcastle United',
        'channel': 'TNT Sports 3', 'start': local(2026, 12, 19, 23, 30), 'kind': 'highlights'}


def test_kept_highlights_and_not_goals_in_a_row(monkeypatch, tmp_path):
    where, clock = str(tmp_path / 'recents.json'), Clock()
    item = {'type': 'unknown', 'file': 'http://playlist.example:8097/highlights/%s.ts' % KEPT['id'], 'title': 'x'}
    fake = Kodi(monkeypatch, item, times={'time': {'minutes': 4, 'seconds': 10}, 'totaltime': {'minutes': 30}})
    listed = []
    monkeypatch.setattr(highlights, 'listing', lambda server=None: listed.append(1) or [KEPT])
    tracker = recents.Tracker(where, clock)
    tracker.sample()
    clock.at += 60
    tracker.sample()
    play = recents.load(where)['plays']['highlights:' + KEPT['id']]
    assert play == {'kind': 'highlights', 'id': KEPT['id'], 'title': 'Brentford v Newcastle United',
                    'channel': 'TNT Sports 3', 'logo': 'logo/TNT Sports 3.png', 'aired': KEPT['start'],
                    'replay': False, 'position': 250, 'total': 1800, 'when': NOW + 60}
    assert listed == [1]  # the server asked once for its details
    tracker.stopped(ended=True)  # played out: gone
    assert recents.load(where)['plays'] == {}
    fake.item = dict(item, file='http://playlist.example:8097/highlights/%s-goal-2.ts' % KEPT['id'])
    tracker.sample()
    assert tracker.last is None


def test_places_count_once_open_a_few_seconds(monkeypatch, tmp_path):
    where, clock = str(tmp_path / 'recents.json'), Clock()
    fake = Kodi(monkeypatch, None, conditions={'Window.IsVisible(1187)', 'Window.IsVisible(1186)'})
    props = {'mc.home': 'Brentford', 'mc.away': 'Newcastle', 'mc.event': '401879203', 'mc.home_badge': 'b.png',
             'mc.away_badge': 'n.png', 'mc.score': '1 – 2', 'mc.status': 'Full time',
             'mv.1.name': 'Sky Sports Main Event', 'mv.2.name': 'TNT Sports 1', 'mv.3.name': 'Sky Sports F1'}
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    tracker = recents.Tracker(where, clock)
    tracker.tick_places()
    clock.at += 2
    tracker.tick_places()
    assert recents.load(where)['places'] == {}
    clock.at += 1
    tracker.tick_places()  # the match centre, over Sports
    assert recents.load(where)['places'] == {'match_centre': {
        'detail': 'Brentford v Newcastle', 'event': '401879203', 'logo': 'b.png', 'away_logo': 'n.png',
        'score': '1 – 2', 'status': 'Full time', 'when': NOW + 3}}
    clock.at += 60
    tracker.tick_places()  # once a visit
    assert recents.load(where)['places']['match_centre']['when'] == NOW + 3
    fake.conditions = {'Window.IsVisible(1179)'}
    tracker.tick_places()
    clock.at += 3
    tracker.tick_places()
    assert recents.load(where)['places']['multiview'] == {
        'detail': 'Sky Sports Main Event + 2', 'when': NOW + 66,
        'channels': ['Sky Sports Main Event', 'TNT Sports 1', 'Sky Sports F1']}
    fake.conditions = set()
    tracker.tick_places()
    assert tracker.place is None and tracker.changed


def test_the_rows(monkeypatch):
    monkeypatch.setattr(kodi, 'time_format', lambda: '%H:%M')
    data = {'plays': {'catchup:12:%d' % MOTD[0]: {
        'kind': 'catchup', 'channel_id': 12, 'channel': 'BBC One', 'logo': 'one.png', 'title': 'Match of the Day',
        'start': MOTD[0], 'end': MOTD[1], 'position': 45 * 60, 'total': 80 * 60, 'art': 'motd.jpg', 'plot': 'Goals.',
        'when': NOW - 86400},
        'highlights:h1': {'kind': 'highlights', 'id': 'h1', 'title': 'Brentford v Newcastle United',
                          'channel': 'TNT Sports 3', 'logo': 'tnt.png', 'aired': KEPT['start'], 'replay': True,
                          'position': 600, 'total': 1800, 'when': NOW - 600},
        'highlights:done': {'kind': 'highlights', 'id': 'done', 'title': 'x', 'position': 1790, 'total': 1800,
                            'when': NOW}},
        'places': {'cameras': {'when': local(2026, 12, 20, 9, 15)}, 'sports': {'when': NOW - 86400},
                   'match_centre': {'detail': 'Brentford v Newcastle', 'event': '401879203', 'logo': 'b.png',
                                    'when': NOW - 120},
                   'gone': {'when': NOW}},
        'hidden': {}}
    silo = [(NOW - 3600, {'card.title': 'Slow Horses'})]
    channels = [{'card.title': 'BBC One', 'tv.play': 'p'}]
    rows = recents.rows(data, silo, channels, NOW)
    assert [c['card.title'] for c in rows['continue']] == [
        'Brentford v Newcastle United (replay)', 'Slow Horses', 'Match of the Day']
    highlight, _, catchup = rows['continue']
    assert catchup == {
        'type': 'tv', 'label': 'Match of the Day', 'card.title': 'Match of the Day', 'card.sub': 'BBC One',
        'card.wide_sub': 'BBC One', 'hero.title': 'Match of the Day', 'hero.meta': 'BBC One',
        'hero.facts': 'BBC One  ·  Yesterday 22:30 – 23:50  ·  35 min left', 'hero.detail': 'Last watched yesterday',
        'plot': 'Goals.', 'percent': '56', 'left': '35 min left', 'art.landscape': 'motd.jpg', 'art.fanart': 'motd.jpg',
        'tv.logo': 'one.png', 'tv.tag': 'CATCH UP',
        'tv.play': 'plugin://plugin.video.kodiconnectforsilo/?mode=recents_play&key=catchup:12:%d' % MOTD[0],
        'recents.verb': 'Resume',
        'recents.start': 'plugin://plugin.video.kodiconnectforsilo/?mode=recents_play&key=catchup:12:%d&from=start'
                         % MOTD[0],
        'recents.remove': 'plugin://plugin.video.kodiconnectforsilo/?mode=recents_remove&key=catchup:12:%d' % MOTD[0]}
    assert highlight['tv.tag'] == 'HIGHLIGHTS' and highlight['hero.facts'] == \
        'TNT Sports 3  ·  Yesterday 23:30  ·  20 min left' and highlight['hero.detail'] == 'Last watched 10 min ago'
    assert rows['channels'] == channels
    assert [(c['card.title'], c['card.sub']) for c in rows['places']] == [
        ('Match Centre', 'Brentford v Newcastle · 2 min ago'), ('Cameras', 'this morning'), ('Sports', 'yesterday')]
    centre, cameras, sports = rows['places']
    assert centre['tv.play'] == 'plugin://plugin.video.kodiconnectforsilo/?mode=match_centre&event=401879203'
    assert centre['tv.logo'] == 'b.png' and centre['hero.title'] == 'Brentford v Newcastle'
    assert centre['recents.verb'] == 'Open' and not centre.get('recents.start')
    assert centre['recents.remove'].endswith('mode=recents_remove&key=place:match_centre')
    assert cameras['tv.play'].endswith('mode=recents_open&place=cameras') and cameras['tv.logo'] == 'silo/camera_icon.png'
    assert sports['tv.play'].endswith('mode=sports_hub&full=1') and sports['hero.detail'] == 'Opened yesterday'
    # nothing of its own to show: its icon on a tile of its colour
    assert (cameras['art.landscape'], cameras['tv.icon'], cameras['tint']) == ('', 'silo/camera_icon.png', 'FF1C7F88')


def test_when_words():
    assert recents.ago(NOW - 30, NOW) == 'just now'
    assert recents.ago(NOW - 25 * 60, NOW) == '25 min ago'
    assert recents.ago(local(2026, 12, 20, 9), NOW) == 'this morning'
    assert recents.ago(local(2026, 12, 20, 14), NOW) == 'this afternoon'
    assert recents.ago(local(2026, 12, 20, 18, 30), NOW) == 'this evening'
    assert recents.ago(local(2026, 12, 19, 23), NOW) == 'yesterday'
    assert recents.ago(local(2026, 12, 16, 20), NOW) == 'Wednesday'
    assert recents.ago(local(2026, 12, 5, 20), NOW) == '5 Dec'
    assert recents.ago(0, NOW) == ''


def test_a_silo_title_and_hiding_it():
    card = {'label': 'Signs', 'card.title': 'Slow Horses', 'card.sub': 'S4 E2', 'card.wide_sub': 'S4 E2 · Signs',
            'hero.title': '', 'hero.facts': 'S4 E2 · Signs', 'hero.detail': 'Aired 2 Oct 2024 · Gary Oldman',
            'plot': 'Lamb.', 'tint': 'FF112233', 'percent': '40', 'left': '32 min left', 'art.fanart': 'show.jpg',
            'art.landscape': 'still.jpg', 'art.clearlogo': 'logo.png', 'mpaa': 'TV-MA', 'badge1': '4K',
            'badge2': 'ATMOS', 'dv': '8.1', 'rating.imdb': ''}
    out = recents.silo_card(card, 'episode', 77, NOW - 3600, NOW)
    assert out['type'] == 'episode' and out['dbid'] == '77' and out['dismiss'] == '1'
    # As Home's Continue Watching card: the episode, then the time left on the caption's last line.
    assert out['card.sub'] == out['card.wide_sub'] == 'S4 E2 · Signs' and out['left'] == '32 min left'
    assert out['hero.facts'] == 'S4 E2 · Signs  ·  32 min left'
    assert out['art.landscape'] == out['art.fanart'] == 'show.jpg'  # the show's picture, as Continue Watching
    assert out['tv.play'].endswith('mode=recents_play&key=episode:77') and out['recents.verb'] == 'Resume'
    assert out['recents.start'].endswith('key=episode:77&from=start')
    # Home's hero: the logo stands in for the title, with Home's detail line, rating, badges and colour.
    assert out['hero.title'] == '' and out['art.clearlogo'] == 'logo.png' and out['tint'] == 'FF112233'
    assert out['hero.detail'] == 'Aired 2 Oct 2024 · Gary Oldman'
    assert (out['mpaa'], out['badge1'], out['badge2'], out['badge3'], out['dv']) == ('TV-MA', '4K', 'ATMOS', '', '8.1')
    assert out['rating.imdb'] == out['rating.tmdb'] == '' and set(recents.HOME_HERO) <= set(recents.CARD_FIELDS)
    # A card without Home's detail line or a logo: when it was last watched, and its title.
    bare = recents.silo_card({'card.title': 'Slow Horses'}, 'episode', 77, NOW - 3600, NOW)
    assert bare['hero.detail'].startswith('Last watched ') and bare['hero.title'] == 'Slow Horses'
    data = {'hidden': {'episode:77': NOW}}
    assert recents.hidden(data, 'episode', 77, NOW - 5)  # removed after it was last played
    assert not recents.hidden(data, 'episode', 77, NOW + 5)  # played again since
    assert not recents.hidden(data, 'movie', 77, NOW - 5)


def test_a_titles_colour_is_its_card_on_silos_pages_homes_first():
    values = {
        # Series' row 1 has the episode too, in another colour: Home's card wins.
        'silo.series.1.1.type': 'episode', 'silo.series.1.1.dbid': '77', 'silo.series.1.1.tint': 'FF000001',
        # Home's row 2 before its row 1 in the dictionary: row 1 still wins.
        'silo.home.2.1.type': 'episode', 'silo.home.2.1.dbid': '77', 'silo.home.2.1.tint': 'FF000002',
        'silo.home.1.3.type': 'episode', 'silo.home.1.3.dbid': '77', 'silo.home.1.3.tint': 'FF49342A',
        'silo.home.1.4.type': 'movie', 'silo.home.1.4.dbid': '77', 'silo.home.1.4.tint': 'FF0A0B0C',
        'silo.home.1.5.type': 'movie', 'silo.home.1.5.dbid': '5', 'silo.home.1.5.tint': '',  # no colour: none
        'silo.home.1.title': 'Continue Watching', 'silo.tv.1.1.dbid': '77', 'silo.tv.1.1.tint': 'FF999999',
    }
    assert recents.home_tints(values) == {('episode', '77'): 'FF49342A', ('movie', '77'): 'FF0A0B0C'}
    assert recents.home_tints({}) == {}


def test_kodis_part_watched_titles_newest_first(monkeypatch):
    def jsonrpc(method, **params):
        assert params['filter'] == {'field': 'inprogress', 'operator': 'true', 'value': ''}
        if method == 'VideoLibrary.GetMovies':
            return {'movies': [{'movieid': 3, 'lastplayed': '2026-12-20 19:00:00'}]}
        return {'episodes': [{'episodeid': 9, 'lastplayed': '2026-12-20 20:00:00'},
                             {'episodeid': 8, 'lastplayed': ''}]}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    assert recents.silo_plays() == [('episode', 9, local(2026, 12, 20, 20)), ('movie', 3, local(2026, 12, 20, 19)),
                                    ('episode', 8, 0)]
    assert recents.kodi_time('nonsense') == 0


def test_the_tv_pages_recent_channels():
    values = {'silo.tv.1.1.card.title': 'BBC One', 'silo.tv.1.1.tv.play': 'play1', 'silo.tv.1.1.tv.recent': '12',
              'silo.tv.1.2.card.title': 'ITV1', 'silo.tv.1.2.tv.play': 'play2',
              'silo.tv.1.4.tv.play': 'after a gap'}
    cards = recents.channel_cards(values)
    assert [(c['card.title'], c['recents.verb']) for c in cards] == [('BBC One', 'Watch'), ('ITV1', 'Watch')]
    assert cards[0]['recents.remove'].endswith('mode=recents_remove&key=channel:12') and cards[1]['recents.remove'] == ''
    assert set(cards[0]) >= set(tvrows.CARD_FIELDS)


def test_resume_and_from_the_beginning(monkeypatch, tmp_path):
    import xbmc
    where = str(tmp_path / 'recents.json')
    recents.save({'plays': {'catchup:12:%d' % MOTD[0]: {'kind': 'catchup', 'channel_id': 12, 'start': MOTD[0],
                                                        'position': 45 * 60 + 30},
                            'highlights:h1': {'kind': 'highlights', 'id': 'h1', 'position': 600}}}, where)
    asked, opened = [], []
    monkeypatch.setattr(moments, 'play', lambda channel, start, at=None: asked.append((channel, start, at)) or True)
    monkeypatch.setattr(highlights, 'play', lambda item_id, server=None, start=0: asked.append((item_id, start)))
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: opened.append((method, params)))
    monkeypatch.setattr(xbmc, 'executebuiltin', lambda action: None, raising=False)
    assert recents.play('catchup:12:%d' % MOTD[0], where=where)
    assert recents.play('catchup:12:%d' % MOTD[0], from_start=True, where=where)
    assert recents.play('highlights:h1', where=where)
    assert recents.play('highlights:h1', from_start=True, where=where)
    # a whole minute (catch-up starts on one) at least BACK before where it stopped
    assert asked == [(12, MOTD[0], MOTD[0] + 45 * 60), (12, MOTD[0], None), ('h1', 590), ('h1', 0)]
    assert recents.play('episode:77') and recents.play('movie:3', from_start=True)
    assert opened == [('Player.Open', {'item': {'episodeid': 77}, 'options': {'resume': True}}),
                      ('Player.Open', {'item': {'movieid': 3}, 'options': {'resume': False}})]
    assert not recents.play('highlights:gone', where=where) and not recents.play('episode:x')


def test_remove_through_the_service(monkeypatch, tmp_path):
    where = str(tmp_path / 'recents.json')
    monkeypatch.setattr(recents, 'path', lambda: where)
    recents.save({'plays': {'highlights:h1': {'kind': 'highlights'}}, 'places': {'cameras': {'when': NOW}}}, where)
    svc = service.Service.__new__(service.Service)
    dismissed, forgotten, props = [], [], {}
    svc.dismiss = lambda kind, dbid: dismissed.append((kind, dbid)) or {'dismissed': 'c1'}
    monkeypatch.setattr(service.channels, 'forget', forgotten.append)
    monkeypatch.setattr(kodi, 'set_property', props.__setitem__)
    assert commands.COMMANDS['recents_remove'](svc, {'key': 'highlights:h1'}) == {'removed': 'highlights:h1'}
    assert svc.recents_due
    assert svc.recents_remove('place:cameras') == {'removed': 'place:cameras'}
    assert recents.load(where)['plays'] == {} and recents.load(where)['places'] == {}
    assert svc.recents_remove('place:cameras') == {'error': 'Not in Recents'}
    assert svc.recents_remove('episode:77') == {'removed': 'episode:77'}
    assert dismissed == [('episode', '77')] and 'episode:77' in recents.load(where)['hidden']
    assert svc.recents_remove('channel:12') == {'removed': 'channel:12'}
    assert forgotten == ['12'] and props == {'tv.refresh': '1'}


def test_opening_recents_builds_it_and_the_tv_pages_channels(monkeypatch):
    import xbmc
    svc = service.Service.__new__(service.Service)
    svc.recents_tracker = recents.Tracker(clock=Clock())
    shown, started, tv = [True], [], []
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda condition: shown[0], raising=False)
    monkeypatch.setattr(kodi, 'background', lambda name, work: started.append(name))
    svc.publish_tv_cards_soon = lambda: tv.append(1)
    svc.only_live_tv = lambda: True
    clock = [NOW]
    monkeypatch.setattr(service.time, 'time', lambda: clock[0])
    svc.tv_rows_at = NOW - 50  # the TV page's rows are fresh: Channels as they are
    svc.tick_recents()  # opened: its places' pictures asked for (fill_places), the rows built
    assert started == ['recents-places', 'recents'] and tv == []
    svc.recents_publishing = False
    clock[0] += 10
    svc.tick_recents()  # still showing, built 10 s ago, nothing new
    assert started == ['recents-places', 'recents'] and tv == []
    shown[0] = False
    svc.tick_recents()
    shown[0], clock[0] = True, clock[0] + 10
    svc.tick_recents()  # opened again 20 s after the build, nothing new: as it was
    assert started[2:] == ['recents-places'] and tv == [1]  # but the TV page's rows are over a minute old now
    svc.tv_rows_at = clock[0]
    clock[0] += service.RECENTS_REFRESH
    svc.tick_recents()  # a minute on: '5 min ago' moves on
    assert started[2:] == ['recents-places', 'recents'] and tv == [1]
    svc.recents_publishing = False
    clock[0] += service.TV_REFRESH
    svc.tick_recents()  # five minutes on, the TV page's rows again too
    assert started[2:] == ['recents-places', 'recents', 'recents'] and tv == [1, 1]


def test_opening_recents_fills_its_places_pictures(monkeypatch):
    from resources.lib.silokodi import sportshub
    svc = service.Service.__new__(service.Service)
    props, done = {}, []
    monkeypatch.setattr(kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(recents, 'load', lambda where=None: {'places': {'sports': {}, 'cameras': {}}})
    monkeypatch.setattr(recents, 'refresh_youtube', lambda: done.append('youtube') or False)

    class Cameras(object):
        def kept_stills(self):
            done.append('stills')
            return False
    svc.cameras = Cameras()

    def publish(online=True):
        done.append(('hub', online))
        props['hub.backdrop'] = 'team.jpg'
    monkeypatch.setattr(sportshub, 'publish', publish)
    svc.fill_places()
    assert done == ['youtube', 'stills', ('hub', False)] and svc.recents_due  # the Sports page's, from its cache
    svc.recents_due, done[:] = False, []
    svc.fill_places()  # its backdrop there now: not again
    assert done == ['youtube', 'stills'] and not svc.recents_due


def test_the_layout_has_recents_rows():
    props = sync.skin_layout([], {}, [], {})
    assert [props['silo.recents.%d.title' % n] for n in (1, 2, 3)] == [
        'Pick Up Where You Left Off', 'Channels', 'Places']
    assert props['silo.recents.1.path'] == 'recents:continue' and props['silo.recents.4.path'] == ''
    assert props['silo.recents.count'] == '3' and props['silo.recents.2.landscape'] == 'recents:channels'


def test_one_episode_a_show_and_none_it_has_moved_past(monkeypatch):
    furthest = {445: (2, 1), 488: (1, 10), 290: (1, 3)}
    asked = []

    def jsonrpc(method, **params):
        if method == 'VideoLibrary.GetMovies':
            return {'movies': []}
        if 'tvshowid' in params:  # a show's furthest watched episode
            asked.append(params['tvshowid'])
            assert params['filter'] == {'and': [{'field': 'playcount', 'operator': 'greaterthan', 'value': '0'},
                                                {'field': 'season', 'operator': 'greaterthan', 'value': '0'}]}
            assert params['sort'] == {'method': 'episode', 'order': 'descending'} and params['limits']['end'] == 1
            season, episode = furthest.get(params['tvshowid'], (0, 0))
            return {'episodes': [{'season': season, 'episode': episode}] if season else []}
        assert params['filter'] == {'field': 'inprogress', 'operator': 'true', 'value': ''}
        return {'episodes': [
            {'episodeid': 1, 'tvshowid': 195, 'season': 1, 'episode': 1, 'lastplayed': '2026-12-18 08:17:51'},
            {'episodeid': 2, 'tvshowid': 445, 'season': 2, 'episode': 2, 'lastplayed': '2026-12-11 22:29:56'},
            {'episodeid': 3, 'tvshowid': 445, 'season': 1, 'episode': 1, 'lastplayed': '2026-12-04 22:09:46'},
            # Silo's history marked the rest of its series watched, in another app
            {'episodeid': 4, 'tvshowid': 488, 'season': 1, 'episode': 1, 'lastplayed': '2026-11-22 19:47:41'},
            {'episodeid': 5, 'tvshowid': 488, 'season': 0, 'episode': 2, 'lastplayed': '2026-11-20 20:00:00'},
            {'episodeid': 6, 'tvshowid': 290, 'season': 1, 'episode': 4, 'lastplayed': '2026-09-13 07:52:35'}]}

    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    # The Hunting Wives' older one and Yellowjackets' first are gone; a special stays.
    assert [dbid for _, dbid, _ in recents.silo_plays()] == [1, 2, 5, 6]
    assert sorted(asked) == [195, 290, 445, 488]  # each show asked once


def test_places_on_their_own_colours_and_the_house(monkeypatch):
    import xbmc
    data = {'plays': {}, 'places': {'cameras': {'when': NOW - 60}, 'house': {'when': NOW - 30}}, 'hidden': {}}
    places = recents.rows(data, [], [], NOW)
    house, cameras = places['places']
    assert (house['card.title'], house['tv.play']) == (
        'Home', 'plugin://plugin.video.kodiconnectforsilo/?mode=recents_open&place=house')
    assert cameras['art.landscape'] == house['art.landscape'] == ''  # no weather's sky any more
    # with no stills yet, the cameras keep their icon; the house its icon too, the hero showing the Home
    # page's sky (read live by Skyline)
    assert (cameras['tv.icon'], house['tv.icon'], house['hero.kind'], house.get('place.kind')) == (
        'silo/camera_icon.png', 'silo/house_icon.png', 'house', None)
    assert not cameras.get('art.fanart')
    recents.plain_tints(places)  # each keeps its own colour, the page's wash too
    assert [card['tint'] for card in places['places']] == ['FFA4692A', 'FF1C7F88']
    assert sorted(recents.PLACE_TINTS) == sorted(recents.PLACE)
    opened = []
    monkeypatch.setattr(xbmc, 'executebuiltin', opened.append, raising=False)
    recents.open_place('house')
    assert opened == ['ActivateWindow(1178)'] and recents.PLACE['house'][1] == 'Window.IsVisible(1178)'


def test_iplayers_continue_watching_joins_pick_up():
    from resources.lib.silokodi import iplayer
    row = 13

    def published(n, pid, title, programme, percent=''):
        return {'silo.tv.%d.%d.tv.play' % (row, n): iplayer.play_command(iplayer.episode_path(pid, title)),
                'silo.tv.%d.%d.card.title' % (row, n): title, 'silo.tv.%d.%d.tv.iplayer' % (row, n): programme,
                'silo.tv.%d.%d.left' % (row, n): '45 min left' if percent else 'Next episode',
                'silo.tv.%d.%d.percent' % (row, n): percent}

    values = dict(published(1, 'm002zl67', 'Blue Planet III', 'm002zl60', '22'), **published(2, 'm0035aa', 'Kin', ''))
    values.update(published(3, 'm0035bb', 'Gone', 'b0gone', '40'))
    data = {'plays': {}, 'places': {}, 'hidden': {'iplayer:m0035bb': NOW}}  # removed since its last play
    played = {'m002zl67': '2026-12-17 17:45:01', 'm0035bb': '2026-12-01 20:00:00'}
    cards = recents.iplayer_cards(values, data, played, row, NOW)
    assert [(when, c['card.title']) for when, c in cards] == [
        (local(2026, 12, 17, 17, 45, 1), 'Blue Planet III'), (0, 'Kin')]  # Kin was watched elsewhere
    planet = cards[0][1]
    assert planet['tv.tag'] == 'iPLAYER' and planet['recents.verb'] == 'Resume' and not planet.get('recents.start')
    assert planet['recents.remove'] == ('plugin://plugin.video.kodiconnectforsilo/?mode=recents_remove'
                                        '&key=iplayer:m002zl67&programme=m002zl60')
    assert planet['hero.detail'] == 'Last watched Thursday'
    assert cards[1][1]['recents.verb'] == 'Watch'  # iPlayer's next episode of a series: from its start
    silo = [(NOW - 3600, {'card.title': 'Slow Horses', 'tint': 'FF112233'})]
    rows = recents.rows(data, silo, [{'card.title': 'BBC One'}], NOW, cards)
    recents.plain_tints(rows)
    assert [(c['card.title'], c['tint']) for c in rows['continue']] == [
        ('Slow Horses', 'FF112233'), ('Blue Planet III', recents.PLAIN_TINT), ('Kin', recents.PLAIN_TINT)]
    assert rows['channels'][0]['tint'] == recents.PLAIN_TINT


def test_removing_an_iplayer_programme(monkeypatch, tmp_path):
    from resources.lib.silokodi import serviceclient
    import xbmc
    where = str(tmp_path / 'recents.json')
    monkeypatch.setattr(recents, 'path', lambda: where)
    svc = service.Service.__new__(service.Service)
    removed = []
    monkeypatch.setattr(service.iplayer, 'remove_watching', removed.append)
    assert commands.COMMANDS['recents_remove'](svc, {'key': 'iplayer:m002zl67', 'programme': 'm002zl60'}) == \
        {'removed': 'iplayer:m002zl67'}
    assert removed == ['m002zl60'] and 'iplayer:m002zl67' in recents.load(where)['hidden'] and svc.recents_due
    assert svc.recents_remove('iplayer:m0035aa') == {'removed': 'iplayer:m0035aa'} and removed == ['m002zl60']
    # The plugin's half: the TV page's rows asked again once iPlayer WWW has told the BBC.
    asked, props, slept = [], {}, []
    monkeypatch.setattr(serviceclient, 'ask_service',
                        lambda path, **query: asked.append((path, query)) or {'removed': query['key']})
    monkeypatch.setattr(xbmc, 'sleep', slept.append, raising=False)
    monkeypatch.setattr(kodi, 'set_property', props.__setitem__)
    assert recents.remove('iplayer:m002zl67', 'm002zl60')
    assert asked == [('command/recents_remove', {'key': 'iplayer:m002zl67', 'programme': 'm002zl60'})]
    assert slept == [3000] and props == {'tv.refresh': '1'}
    assert recents.remove('place:cameras') and slept == [3000]


def test_each_place_shows_its_own_preview_and_a_live_line(monkeypatch, tmp_path):
    still = tmp_path / 'front-3.jpg'
    still.write_bytes(b'jpg')
    monkeypatch.setattr(recents, 'channel_picture', lambda name: {'One': 'one.jpg', 'Two': ''}.get(name, 'pic.jpg'))
    live = {'house.battery': '82%', 'house.grid.sub': 'Importing at 6.6p', 'house.door': 'Front door locked',
            'cam.recent.ring': 'Doorbell rang 2h ago', 'cam.count': '3', 'cam.1.image': str(still),
            'cam.2.image': str(tmp_path / 'gone.jpg'), 'cam.3.image': '',
            'hub.backdrop': 'team.jpg', 'hub.next.heading': 'Next match',
            'hub.next.title': 'Rovers v United'}
    places = {
        'youtube': {'when': NOW - 60, 'recommended': {'title': 'Grand Prix highlights', 'thumb': 'yt.jpg', 'at': NOW}},
        'house': {'when': NOW - 120}, 'cameras': {'when': NOW - 180},
        'multiview': {'when': NOW - 240, 'detail': 'One + 2', 'channels': ['One', 'Two', 'Three']},
        'match_centre': {'when': NOW - 300, 'detail': 'Rovers v United', 'event': '9', 'logo': 'r.png',
                         'away_logo': 'u.png', 'score': '2 – 1', 'status': 'Full time'},
        'sports': {'when': NOW - 360}}
    data = {'plays': {}, 'places': places, 'hidden': {}}
    cards = {c['recents.remove'].split('place:')[1]: c for c in recents.rows(data, [], [], NOW, live=live)['places']}
    youtube = cards['youtube']  # its mark on its red tile, as it was opened; its first recommended video behind
    assert (youtube['art.landscape'], youtube['tv.icon'], youtube['tint'], youtube['card.sub'], youtube['art.fanart']) == (
        '', 'silo/youtube_mark.png', 'FFB0282C', 'just now', 'yt.jpg')
    assert recents.place_preview('youtube', {'when': NOW}, live) == {}  # none asked for yet: its tile alone
    house = cards['house']
    assert (house['hero.kind'], house['tv.icon'], house['art.landscape'], house['card.sub']) == (
        'house', 'silo/house_icon.png', '', 'Battery 82% · Importing at 6.6p')
    # Cameras and Multiview: their icon on their colour, the hero's picture their first (a still on disk, a
    # channel's picture now)
    cameras, multiview = cards['cameras'], cards['multiview']
    assert (cameras['tv.icon'], cameras['art.landscape'], cameras['art.fanart']) == (
        'silo/camera_icon.png', '', str(still))
    assert cameras['card.sub'] == 'Door locked · Rang 2h ago' and not cameras.get('place.kind')
    assert (multiview['tv.icon'], multiview['art.landscape'], multiview['art.fanart']) == (
        'silo/multiview.png', '', 'one.jpg')
    assert multiview['card.sub'] == 'One + 2 · 4 min ago'  # no live line: as before
    # the playlist server's channels (mv.last) before the ones it had when opened; none with a picture: nothing
    assert recents.place_preview('multiview', {'channels': ['One']}, {'mv.last': 'Three|One'}) == {'art.fanart': 'pic.jpg'}
    assert recents.place_preview('multiview', {'channels': ['Two']}, {}) == {}
    assert recents.place_preview('cameras', {}, {'cam.count': '2', 'cam.1.image': str(tmp_path / 'gone.jpg')}) == {}
    match = cards['match_centre']
    assert (match['place.kind'], match['place.badge1'], match['place.badge2'], match['place.score']) == (
        'match', 'r.png', 'u.png', '2 – 1')
    assert match['card.sub'] == 'Full time' and match['hero.title'] == 'Rovers v United'
    assert match['art.fanart'] == 'team.jpg'  # the hero: the Sports page's backdrop, as the match centre's page
    sports = cards['sports']
    assert (sports['art.landscape'], sports['tv.icon'], sports['art.fanart'], sports['card.sub']) == (
        '', 'silo/sports_hub.png', 'team.jpg', 'Next: Rovers v United')
    idle = recents.place_preview('house', {}, dict(live, **{'house.grid.sub': '34.95p in · 14.55p out'}))
    assert idle['line'] == 'Battery 82%'  # the grid idle: no rates
    assert recents.next_line('Live now', 'A 1 – 0 B') == 'Live: A 1 – 0 B' and recents.next_line('', '') == ''
    # nothing to show: its icon on its colour
    plain = recents.place_card('youtube', {'when': NOW}, NOW)
    assert (plain['tv.icon'], plain['art.landscape'], plain['tint']) == ('silo/youtube_mark.png', '', 'FFB0282C')
    assert all(field in recents.CARD_FIELDS for field in recents.PLACE_FIELDS)


def test_the_youtube_place_has_its_first_recommended_video_behind(monkeypatch, tmp_path):
    asked = []
    shelf = 'plugin://plugin.video.youtube/shelf/?src=x'

    def jsonrpc(method, **params):
        asked.append(params['directory'])
        if params['directory'] == recents.RECOMMENDED:
            return {'files': [{'filetype': 'directory', 'label': 'Recommended', 'file': shelf}]}
        return {'files': [{'filetype': 'directory', 'label': 'More', 'file': 'x', 'art': {'thumb': 'm.jpg'}},
                          {'filetype': 'file', 'title': 'Grand Prix highlights', 'file': 'plugin://v',
                           'art': {'thumb': 't.jpg', 'landscape': 'l.jpg'}}]}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    assert recents.youtube_recommended() == {'title': 'Grand Prix highlights', 'thumb': 'l.jpg'}
    assert asked == [recents.RECOMMENDED, shelf]

    where = str(tmp_path / 'recents.json')
    recents.save({'plays': {}, 'places': {}, 'hidden': {}}, where)
    calls, video = [], [{'title': 'A', 'thumb': 'a.jpg'}]

    def ask():
        calls.append(1)
        return video[0]
    assert not recents.refresh_youtube(NOW, where, ask) and not calls  # no YouTube place yet: not asked
    tracker = recents.Tracker(where, Clock())
    tracker.note_place('youtube', {}, NOW - 600)
    assert recents.refresh_youtube(NOW, where, ask) and len(calls) == 1
    assert recents.load(where)['places']['youtube'] == {
        'when': NOW - 600, 'recommended': {'title': 'A', 'thumb': 'a.jpg', 'at': NOW}}
    assert not recents.refresh_youtube(NOW + 60, where, ask) and len(calls) == 1  # still fresh: not asked
    tracker.note_place('youtube', {}, NOW + 120)  # opened again: the video stays
    assert recents.load(where)['places']['youtube']['recommended']['title'] == 'A'
    later = NOW + recents.YOUTUBE_FRESH
    video[0] = None  # none came (YouTube signed out, offline): the last one kept, asked again later
    assert not recents.refresh_youtube(later, where, ask) and len(calls) == 2
    assert recents.load(where)['places']['youtube']['recommended'] == {'title': 'A', 'thumb': 'a.jpg', 'at': later}
    video[0] = {'title': 'B', 'thumb': 'b.jpg'}
    assert recents.refresh_youtube(later + recents.YOUTUBE_FRESH, where, ask)


def test_a_youtube_video_playing_is_not_a_pick_up_card(monkeypatch, tmp_path):
    where = str(tmp_path / 'recents.json')
    Kodi(monkeypatch, {'type': 'unknown', 'title': 'Grand Prix highlights',
                       'file': 'plugin://plugin.video.youtube/play/?video_id=x'}, times={'percentage': 10.4})
    tracker = recents.Tracker(where, Clock())
    tracker.sample()
    assert tracker.last is None and recents.load(where)['plays'] == {} and recents.load(where)['places'] == {}
