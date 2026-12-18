# -*- coding: utf-8 -*-
"""The plugin's fixes from the December 2026 review: one rule for a show's
next episode, the guide read once per programme for the restart row, and
the rest (each test says which)."""
import time

from resources.lib.silokodi import kodi, plugin, shuffle


def episode(episodeid, season, number, playcount=0, **extra):
    return dict({'episodeid': episodeid, 'season': season, 'episode': number, 'playcount': playcount,
                 'file': 'plugin://x/?id=e%d' % episodeid}, **extra)


def guide_time(epoch):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(epoch))


def test_a_shows_play_starts_its_first_unwatched_episode_specials_aside():
    episodes = [episode(1, 1, 1, 1), episode(2, 1, 2), episode(3, 0, 1), episode(4, 2, 1)]
    assert shuffle.show_next(episodes)['episodeid'] == 2
    assert shuffle.show_next([dict(e, playcount=1) for e in episodes])['episodeid'] == 1  # all watched: the first
    assert shuffle.show_next([episode(3, 0, 1)]) is None  # only specials


def test_audio_and_subtitles_read_the_episode_play_starts(monkeypatch):
    """Not one being watched again, nor a part-watched special: Play starts
    the first unwatched episode (play_item, Skyline's Play button)."""
    episodes = [episode(1, 1, 1, 1, resume={'position': 300}), episode(2, 1, 2),
                episode(3, 0, 1, resume={'position': 60})]
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: {'episodes': [dict(e) for e in episodes]})
    assert plugin.next_episode_file(7) == 'plugin://x/?id=e2'
    episodes = [episode(1, 1, 1, 1), episode(2, 1, 2, 1)]
    assert plugin.next_episode_file(7) == 'plugin://x/?id=e1'  # all watched: its first
    episodes = [episode(3, 0, 1)]
    assert plugin.next_episode_file(7) == 'plugin://x/?id=e3'  # only specials: still a file to read
    episodes = []
    assert plugin.next_episode_file(7) == ''


def test_the_playing_channel_is_tvrows_own(monkeypatch):
    from resources.lib.silokodi import tvrows
    monkeypatch.setattr(tvrows, 'playing_channel', lambda: 42)
    assert plugin.playing_channel() == 42


def test_the_programme_just_ended_comes_from_the_channels_guide(monkeypatch):
    start = 1_800_000_000
    monkeypatch.setattr(plugin, '_ended', {})
    guide = [{'title': 'Earlier', 'starttime': guide_time(start - 7200), 'endtime': guide_time(start - 3600)},
             {'title': 'Just ended', 'starttime': guide_time(start - 3600), 'endtime': guide_time(start + 30)},
             {'title': 'On now', 'starttime': guide_time(start), 'endtime': guide_time(start + 3600)}]
    asked = []

    def jsonrpc(method, **params):
        asked.append((method, params['channelid']))
        return {'broadcasts': [dict(b) for b in guide]}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    assert plugin.ended_before({'channelid': 9}, start)['title'] == 'Just ended'
    assert asked == [('PVR.GetBroadcasts', 9)]
    assert plugin.ended_before({'channelid': 9}, start + 600) is None  # a gap in the guide


def test_the_restart_row_reads_a_channels_guide_once_per_programme(monkeypatch):
    """The service rebuilds the row each minute; the programme that ended as
    the one on now started can't change, so its guide is read once."""
    start = 1_800_000_000
    monkeypatch.setattr(plugin, '_ended', {})
    reads = []

    def jsonrpc(method, **params):
        if method == 'PVR.GetBroadcasts':
            reads.append(params['channelid'])
            return {'broadcasts': [{'title': 'Before', 'starttime': guide_time(start - 3600),
                                    'endtime': guide_time(start)}]}
        if method == 'PVR.GetChannels':
            return {'channels': [{'channelid': 9, 'label': 'Sky Sports', 'hasarchive': True, 'channelnumber': 1,
                                  'broadcastnow': {'title': 'Now', 'starttime': guide_time(start),
                                                   'endtime': guide_time(start + 3600)}}]}
        return {}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    monkeypatch.setattr(kodi, 'get_property', lambda key: '')
    monkeypatch.setattr(plugin.channels, 'last_watched', lambda: {})
    for minute in range(5):
        cards = plugin.restart_cards(now=start + 60 * minute + 1)
        assert [card['title'] for card in cards] == ['Before']
    assert reads == [9]
    assert 'minutes' not in cards[0]  # Skyline no longer shows it
    assert [card['title'] for card in plugin.restart_cards(now=start + plugin.RESTART_AFTER + 1)] == ['Now']
    assert plugin._ended == {}  # past the programme's first minutes: forgotten


def test_marking_a_show_writes_only_the_episodes_that_change_and_clears_resume_points(monkeypatch):
    episodes = [{'episodeid': 1, 'playcount': 2, 'resume': {'position': 0}},
                {'episodeid': 2, 'playcount': 0, 'resume': {'position': 600}},
                {'episodeid': 3, 'playcount': 0, 'resume': {'position': 0}},
                {'episodeid': 4, 'playcount': 1, 'resume': {'position': 120}}]
    written = []

    def jsonrpc(method, **params):
        if method == 'VideoLibrary.GetEpisodes':
            assert params == {'tvshowid': 5, 'properties': ['playcount', 'resume']}
            return {'episodes': episodes}
        written.append((params['episodeid'], params['playcount'], params['resume']))
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    plugin.mark('tvshow', '5', 'watched')
    assert written == [(2, 1, {'position': 0, 'total': 0}), (3, 1, {'position': 0, 'total': 0}),
                       (4, 1, {'position': 0, 'total': 0})]  # the first was watched already: its count stays
    del written[:]
    plugin.mark('tvshow', '5', 'unwatched')
    assert [w[:2] for w in written] == [(1, 0), (2, 0), (4, 0)]


def test_a_shows_page_finds_its_silo_id_in_the_details_it_already_has(monkeypatch):
    """No second GetTVShowDetails for the show's folder."""
    from resources.lib.silokodi import infotrail
    show = {'tvshowid': 268, 'title': 'Slow Horses', 'cast': [], 'episode': 24, 'watchedepisodes': 6,
            'file': 'plugin://plugin.video.kodiconnectforsilo/tvshows/series-9/'}
    item, asked, calls = Item(), [], []
    monkeypatch.setattr(plugin, 'details_of', lambda kind, dbid: (dict(show), None))
    monkeypatch.setattr(plugin, 'library_item', lambda kind, dbid, cached=None: (
        'videodb://tvshows/titles/268/', item, True))
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: asked.append(query['id']) or {})
    monkeypatch.setattr(plugin.kodi, 'jsonrpc', lambda method, **params: calls.append(method))
    monkeypatch.setattr(plugin, 'info_lists', lambda *args: None)
    monkeypatch.setattr(plugin.xbmcgui, 'Window', Window)
    monkeypatch.setattr(infotrail, 'shown', lambda *args: None)
    monkeypatch.setattr(plugin.xbmcgui, 'Dialog', lambda: type('D', (), {'info': lambda self, li: None})())
    plugin.info('tvshow', '268')
    assert asked == ['series-9'] and item.props['silo.content_id'] == 'series-9'
    assert 'VideoLibrary.GetTVShowDetails' not in calls


class Item(object):
    def __init__(self):
        self.props = {}

    def setProperty(self, key, value):
        self.props[key] = value

    def setProperties(self, values):
        self.props.update(values)

    def setPath(self, path):
        pass


class Window(object):
    def __init__(self, *args):
        pass

    def clearProperty(self, key):
        pass
