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
