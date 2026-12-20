# -*- coding: utf-8 -*-
"""The match centre's Watch highlights: the IPTV playlist server's kept highlights (highlights.py)."""
import calendar
import json

import requests

from resources.lib.silokodi import highlights, matchcentre

KICK_OFF = calendar.timegm((2026, 12, 19, 12, 30, 0))
KEPT = [{'id': '20261226-2230-newcastle-utd-v-arsenal', 'title': 'Newcastle Utd v Arsenal', 'kind': 'highlights',
         'start': KICK_OFF + 7 * 86400 + 36000, 'channel': 'Sky Sports Premier League FHD',
         'url': '/highlights/20261226-2230-newcastle-utd-v-arsenal.ts'},
        {'id': '20261219-2330-brentford-v-newcastle-united', 'title': 'Brentford v Newcastle United', 'kind': 'replay',
         'start': KICK_OFF + 11 * 3600, 'channel': 'TNT Sports 3 FHD (5.1 + Stereo)',
         'url': '/highlights/20261219-2330-brentford-v-newcastle-united.ts'},
        {'id': '20251219-2330-brentford-v-newcastle-united', 'title': 'Brentford v Newcastle United', 'kind': 'replay',
         'start': KICK_OFF - 365 * 86400 + 11 * 3600, 'channel': 'TNT Sports 3 FHD (5.1 + Stereo)',
         'url': '/highlights/20251219-2330-brentford-v-newcastle-united.ts'}]


def summary(home='Brentford', away='Newcastle United', short_away='Newcastle', date='2026-12-19T12:30Z'):
    """ESPN's summary header, as much as the button reads."""
    return {'header': {'competitions': [{'date': date, 'competitors': [
        {'homeAway': 'home', 'team': {'displayName': home, 'shortDisplayName': home, 'name': home}},
        {'homeAway': 'away', 'team': {'displayName': away, 'shortDisplayName': short_away, 'name': away}}]}]}}


def test_a_matchs_highlights_by_its_sides_and_kick_off():
    found = highlights.find(KEPT, {'brentford'}, {'newcastle'}, KICK_OFF)
    assert found['id'] == '20261219-2330-brentford-v-newcastle-united'  # not last season's meeting
    assert highlights.find(KEPT, {'newcastle'}, {'arsenal'}, KICK_OFF + 7 * 86400 + 9000)['kind'] == 'highlights'
    assert highlights.find(KEPT, {'brentford'}, {'newcastle'}, KICK_OFF + 5 * 86400) is None
    assert highlights.find(KEPT, {'liverpool'}, {'newcastle'}, KICK_OFF) is None
    assert highlights.find([], {'brentford'}, {'newcastle'}, KICK_OFF) is None


class Reply(object):
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return json.loads(self.body)


def test_the_servers_list(monkeypatch):
    asked = []
    monkeypatch.setattr(highlights.requests, 'get', lambda url, timeout: asked.append(url) or Reply(json.dumps(
        KEPT + [{'id': 'no-url'}, 'junk'])))
    assert [k['id'] for k in highlights.listing('http://playlist.example:8097')] == [k['id'] for k in KEPT]
    assert asked == ['http://playlist.example:8097/highlights.json']
    assert highlights.listing('') == []  # Live TV's playlist isn't the server's
    monkeypatch.setattr(highlights.requests, 'get', lambda url, timeout: Reply('nope', 404))
    assert highlights.listing('http://playlist.example:8097') == []
    monkeypatch.setattr(highlights.requests, 'get', lambda url, timeout: Reply('{"not": "a list"}'))
    assert highlights.listing('http://playlist.example:8097') == []


def test_a_finished_matchs_centre_offers_them(monkeypatch):
    props = {}
    monkeypatch.setattr(matchcentre.kodi, 'set_property', props.__setitem__)
    assert matchcentre.offer_highlights(summary(), KEPT) is True
    assert props == {'mc.highlights': '20261219-2330-brentford-v-newcastle-united',
                     'mc.play': 'plugin://plugin.video.kodiconnectforsilo/?mode=highlights'
                                '&id=20261219-2330-brentford-v-newcastle-united'}
    props.clear()
    assert matchcentre.offer_highlights(summary(home='Liverpool', away='Tottenham Hotspur', short_away='Spurs'), KEPT) is False
    assert matchcentre.offer_highlights({}, KEPT) is False
    assert props == {}


def test_open_match_offers_them_only_once_its_over_and_with_no_other_button(monkeypatch):
    props = {'hub.fx.1.play': 'plugin://remind'}
    offered = []
    monkeypatch.setattr(matchcentre.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(matchcentre.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(matchcentre, 'offer_highlights', lambda answer: offered.append(answer))

    def publish(state):
        def answered(event_id):
            props['mc.state'] = state
            return summary()
        return answered
    for state, card, offers in (('post', '', 1), ('in', '', 0), ('post', 'fx.1', 0)):
        offered[:] = []
        monkeypatch.setattr(matchcentre, 'publish', publish(state))
        props['mc.highlights'] = 'left over'
        matchcentre.open_match('401879319', card)
        assert len(offered) == offers, (state, card)
        assert props['mc.highlights'] == ''  # set again for each match
    monkeypatch.setattr(matchcentre, 'publish', lambda event_id: None)
    told = []
    monkeypatch.setattr(matchcentre.kodi, 'notify', told.append)
    matchcentre.open_match('401879319')
    assert told and offered == []


class Tag(object):
    def __init__(self):
        self.values = {}

    def setTitle(self, title):
        self.values['title'] = title

    def setPlot(self, plot):
        self.values['plot'] = plot


class ListItem(object):
    made = []

    def __init__(self, label='', offscreen=False):
        self.label, self.tag, self.settings = label, Tag(), {}
        ListItem.made.append(self)

    def setPath(self, path):
        self.settings['path'] = path

    def setMimeType(self, kind):
        self.settings['mime'] = kind

    def setContentLookup(self, lookup):
        self.settings['lookup'] = lookup

    def getVideoInfoTag(self):
        return self.tag


def test_play_the_kept_file(monkeypatch):
    import xbmc
    import xbmcgui
    monkeypatch.setattr(xbmcgui, 'ListItem', ListItem, raising=False)
    played, closed, told = [], [], []
    monkeypatch.setattr(highlights, 'listing', lambda server=None: KEPT)
    monkeypatch.setattr(xbmc, 'executebuiltin', closed.append, raising=False)

    class Player(object):
        def play(self, address, item):
            played.append(address)
    monkeypatch.setattr(xbmc, 'Player', Player, raising=False)
    monkeypatch.setattr(highlights.kodi, 'notify', told.append)
    monkeypatch.setattr(highlights.kodi, 'string', lambda string_id: 'string %d' % string_id)
    assert highlights.play('20261219-2330-brentford-v-newcastle-united', 'http://playlist.example:8097') is True
    assert played == ['http://playlist.example:8097/highlights/20261219-2330-brentford-v-newcastle-united.ts']
    assert closed == ['Dialog.Close(1187)', 'Dialog.Close(1186)', 'Dialog.Close(1184)']
    item = ListItem.made[-1]
    assert item.tag.values['title'] == 'Brentford v Newcastle United: replay'  # TNT's shorter version
    assert item.tag.values['plot'].startswith('TNT Sports 3 FHD (5.1 + Stereo), Sat 19 Dec')
    assert item.settings == {'path': played[0], 'mime': 'video/mp2t', 'lookup': False}
    assert highlights.play('gone', 'http://playlist.example:8097') is False
    assert told == ['string 30312'] and len(played) == 1
