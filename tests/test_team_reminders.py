# -*- coding: utf-8 -*-
"""Reminders that set themselves for the team's matches (sportshub.remind_team,
tvrows.set_reminder): Sky's team pages do it."""
import time

import pytest

from resources.lib.silokodi import kodi, sportshub, tvrows

SOON = int(time.time()) + 3 * 86400  # a kick-off to come: removals are kept two days past theirs


def test_a_reminder_sets_itself_once(tmp_path):
    path = str(tmp_path / 'tv_reminders.json')
    assert tvrows.set_reminder(SOON, ['7'], 'Newcastle v Chelsea', path) is True
    assert tvrows.set_reminder(SOON, ['7'], 'Newcastle v Chelsea', path) is False
    assert tvrows.load_reminders(path) == {str(SOON): {'title': 'Newcastle v Chelsea', 'ids': ['7'], 'auto': 1}}


def test_one_set_by_hand_isnt_set_twice(tmp_path):
    path = str(tmp_path / 'tv_reminders.json')
    tvrows.toggle_reminder(str(SOON - 300), ['7'], 'Newcastle v Chelsea', path)  # the guide's card: its channel's start
    assert tvrows.set_reminder(SOON, ['7', '8'], 'Newcastle v Chelsea', path) is False
    assert list(tvrows.load_reminders(path)) == [str(SOON - 300)]


def test_a_removed_one_stays_removed_until_set_by_hand(tmp_path):
    path = str(tmp_path / 'tv_reminders.json')
    tvrows.set_reminder(SOON, ['7'], 'Newcastle v Chelsea', path)
    assert tvrows.toggle_reminder(str(SOON), ['7'], 'Newcastle v Chelsea', path) is False  # removed
    assert tvrows.set_reminder(SOON, ['7'], 'Newcastle v Chelsea', path) is False         # the next pass
    assert tvrows.load_reminders(path) == {}
    assert tvrows.toggle_reminder(str(SOON), ['7'], 'Newcastle v Chelsea', path) is True   # set again by hand
    tvrows.toggle_reminder(str(SOON), ['7'], 'Newcastle v Chelsea', path)
    assert tvrows.load_reminders(tvrows.removed_path(path)) != {}                         # removed again
    assert tvrows.set_reminder(SOON + 7 * 86400, ['7'], 'Chelsea v Newcastle', path) is True  # the return match


def test_removals_long_past_are_forgotten(tmp_path):
    path = str(tmp_path / 'tv_reminders.json')
    tvrows.save_removed({str(int(time.time()) - 3 * 86400): {'title': 'Old', 'ids': ['1']},
                         str(SOON): {'title': 'New', 'ids': ['1']}}, path)
    assert list(tvrows.load_reminders(tvrows.removed_path(path))) == [str(SOON)]


@pytest.fixture
def team(monkeypatch, tmp_path):
    """remind_team's surroundings: Newcastle the main team, a fixture listed on TNT Sports 1 and
    one the guide doesn't list yet; the reminders kept in tmp_path."""
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(kodi, 'setting', lambda key: '')
    settings = {'remind_team': True}
    monkeypatch.setattr(kodi, 'setting_bool', lambda key: settings.get(key, False))
    monkeypatch.setattr(kodi, 'log', lambda text: None)
    teams = {'Newcastle United': {'id': '361', 'league': 'eng.1'}, 'England': {'id': '448', 'league': 'uefa.nations'}}
    monkeypatch.setattr(sportshub, 'with_chosen', lambda chosen, names: list(teams))
    monkeypatch.setattr(sportshub.Store, 'team', lambda self, name: teams.get(name))

    def side(name):
        return {'id': '', 'name': name, 'words': sorted(sportshub.words(name)), 'badge': '', 'big_badge': ''}
    asked = []
    found = [{'id': '1', 'start': SOON, 'home': side('Newcastle'), 'away': side('Chelsea')},
             {'id': '2', 'start': SOON + 7 * 86400, 'home': side('Arsenal'), 'away': side('Newcastle')},
             {'id': '3', 'start': int(time.time()) + 30, 'home': side('Newcastle'), 'away': side('Spurs')}]
    monkeypatch.setattr(sportshub, 'fixtures', lambda store, given, now, most=0: asked.append(
        [t['id'] for t in given]) or found)
    shows = [{'title': 'Live PL: Newcastle v Chelsea', 'start': SOON - 1800, 'channels': ['TNT Sports 1']},
             {'title': 'Live PL: Newcastle v Spurs', 'start': int(time.time()), 'channels': ['TNT Sports 1']}]
    monkeypatch.setattr(sportshub, 'guide_shows', lambda store, now: ({}, shows))
    monkeypatch.setattr(sportshub, 'tv_channels', lambda: [{'label': 'TNT Sports 1', 'channelid': 7},
                                                           {'label': 'BBC One', 'channelid': 1}])
    return settings, asked, str(tmp_path / tvrows.REMINDERS)


def test_the_main_teams_listed_matches_get_reminders(team):
    settings, asked, path = team
    assert sportshub.remind_team() == [(SOON, 'Newcastle v Chelsea')]
    assert asked == [['361']]  # Newcastle's alone: not England's
    assert tvrows.load_reminders(path) == {str(SOON): {'title': 'Newcastle v Chelsea', 'ids': ['7'], 'auto': 1}}
    assert sportshub.remind_team() == []  # half an hour on: set already


def test_none_set_with_the_setting_off(team):
    settings, asked, path = team
    settings['remind_team'] = False
    assert sportshub.remind_team() == [] and asked == []
