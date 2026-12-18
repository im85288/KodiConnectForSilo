# -*- coding: utf-8 -*-
"""The review's fixes to the TV page's rows, Live TV's banner, the theme tune
and playback (December 2026)."""
import datetime

from resources.lib.silokodi import banner, kodi, tvrows


def utc(hour, minute=0):
    return datetime.datetime(2026, 12, 19, hour, minute, tzinfo=datetime.timezone.utc)


def epoch(hour, minute=0):
    return int(utc(hour, minute).timestamp())


class Home(object):
    """Home's window properties: what set_property wrote, get_property reads."""

    def __init__(self, monkeypatch, values=None):
        self.values = dict(values or {})
        self.writes = []
        monkeypatch.setattr(kodi, 'get_property', lambda key: self.values.get(key, ''))
        monkeypatch.setattr(kodi, 'set_property', self.set)

    def set(self, key, value):
        self.writes.append(key)
        self.values[key] = value


# ----- reminders: the channel's id whole, and one match's not another's -----

def test_a_banner_reminder_keeps_its_channels_id_whole(monkeypatch, tmp_path):
    path = str(tmp_path / 'reminders.json')
    monkeypatch.setattr(tvrows, 'reminders_path', lambda: path)
    Home(monkeypatch, {'banner.when': 'future', 'banner.start': '2000', 'banner.channelid': '123',
                       'banner.title': 'Fulham v Newcastle'})
    assert banner.play() is False
    assert tvrows.load_reminders(path) == {'2000': {'title': 'Fulham v Newcastle', 'ids': ['123']}}


def test_a_reminder_saved_with_its_id_as_a_string_plays_that_channel(monkeypatch, tmp_path):
    path = str(tmp_path / 'reminders.json')
    tvrows.save_reminders({'2000': {'title': 'Match', 'ids': '123'}}, path)  # as the banner saved them
    assert tvrows.due_reminders(2000, path) == [{'title': 'Match', 'ids': ['123'], 'start': '2000'}]
    opened = []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: opened.append((method, params)))
    tvrows.watch('123')
    assert opened == [('Player.Open', {'item': {'channelid': 123}})]  # not a choice of channels 1, 2 and 3


def test_reminders_for_two_matches_near_in_time_are_two(tmp_path):
    path = str(tmp_path / 'reminders.json')
    assert tvrows.toggle_reminder(str(epoch(15)), ['1'], 'Arsenal v Spurs', path) is True
    assert tvrows.toggle_reminder(str(epoch(15, 30)), ['2'], 'Fulham v Newcastle', path) is True
    assert set(tvrows.load_reminders(path)) == {str(epoch(15)), str(epoch(15, 30))}
    assert tvrows.toggle_reminder(str(epoch(15, 30)), ['2'], 'Fulham v Newcastle', path) is False  # only it goes
    assert set(tvrows.load_reminders(path)) == {str(epoch(15))}


def test_two_matches_at_one_kick_off_each_keep_their_reminder(tmp_path):
    path = str(tmp_path / 'reminders.json')
    start = epoch(20)
    assert tvrows.toggle_reminder(str(start), ['5'], 'Real Madrid v Liverpool', path)
    assert tvrows.toggle_reminder(str(start), ['6'], 'Bayern Munich v Arsenal', path)
    reminders = tvrows.load_reminders(path)
    assert sorted(reminders) == [str(start), str(start + 1)]  # the next free second
    assert reminders[str(start + 1)]['title'] == 'Bayern Munich v Arsenal'
    assert tvrows.toggle_reminder(str(start), ['6'], 'Bayern Munich v Arsenal', path) is False
    assert [r['title'] for r in tvrows.due_reminders(start, path)] == ['Real Madrid v Liverpool']


def test_only_the_same_matchs_cards_say_a_reminder_is_set():
    reminded = {str(epoch(15)): {'title': 'Arsenal v Spurs', 'ids': ['1']}}
    assert tvrows.reminded_near(epoch(15), reminded, ['1'], 'Arsenal v Spurs')
    assert tvrows.reminded_near(epoch(14, 45), reminded, ['7'], 'Live: Arsenal v Spurs')  # its other channel
    assert not tvrows.reminded_near(epoch(15, 30), reminded, ['2'], 'Fulham v Newcastle')  # another match near it
    assert not tvrows.reminded_near(epoch(14), reminded, ['3'], 'Six Nations: England v Wales')
    assert not tvrows.reminded_near(epoch(17), reminded, ['1'], 'Arsenal v Spurs')  # too far apart
    assert tvrows.reminded_near(epoch(15, 30), set(reminded))  # given only their times: near is enough, as before


def test_a_fixture_reminder_marks_its_guide_card_and_no_other():
    reminded = {str(epoch(15)): {'title': 'Newcastle United v Chelsea', 'ids': []}}  # set before the guide had it
    channels = {'Main Event': {'channelid': 9, 'label': 'Main Event', 'icon': 'me.png'}}
    match = {'title': 'Newcastle v Chelsea', 'channels': ['Main Event'], 'start': utc(14, 30), 'stop': utc(17)}
    assert tvrows.guide_match_card(match, channels, utc(12), reminded)['card.sub'].endswith('reminder set')
    other = dict(match, title='Fulham v Brentford', start=utc(15, 30), stop=utc(17, 30))
    assert 'reminder' not in tvrows.guide_match_card(other, channels, utc(12), reminded)['card.sub']


def test_the_banner_hint_knows_a_fixtures_reminder_on_its_channels_programme(monkeypatch, tmp_path):
    path = str(tmp_path / 'reminders.json')
    monkeypatch.setattr(tvrows, 'reminders_path', lambda: path)
    tvrows.toggle_reminder(str(epoch(15)), [], 'Newcastle United v Chelsea', path)
    monkeypatch.setattr(banner, '_broadcasts', {})
    guide = [('Football Show', (14, 0), (14, 30)), ('Premier League: Newcastle v Chelsea', (14, 30), (16, 0)),
             ('Fulham v Brentford', (16, 0), (18, 0))]

    def jsonrpc(method, **params):
        if method == 'PVR.GetChannels':
            return {'channels': [{'channelid': 9, 'label': 'Test Kodi', 'icon': '', 'hasarchive': False}]}
        if method == 'PVR.GetBroadcasts':
            return {'broadcasts': [{'title': title, 'starttime': utc(*s).strftime('%Y-%m-%d %H:%M:%S'),
                                    'endtime': utc(*e).strftime('%Y-%m-%d %H:%M:%S')} for title, s, e in guide]}
        return None
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    home = Home(monkeypatch)
    banner.step(1, now=epoch(14, 10))
    assert home.values['banner.title'] == 'Premier League: Newcastle v Chelsea'
    assert home.values['banner.hint'] == 'Reminder set  ·  OK to remove'
    banner.step(1, now=epoch(14, 10))  # another match, near in time
    assert home.values['banner.title'] == 'Fulham v Brentford' and home.values['banner.hint'] == 'OK  Remind me'
