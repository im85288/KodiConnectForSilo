# -*- coding: utf-8 -*-
import os

import pytest

from conftest import ROOT
from resources.lib.silokodi import keymap


@pytest.fixture
def kodi_home(tmp_path, monkeypatch):
    """Kodi's userdata in tmp_path, the Skyline skin, the setting on; a
    Skyline without the info page's Back window (infoback)."""
    state = {'skin': keymap.SKIN, 'on': True, 'infoback': False}
    monkeypatch.setattr(keymap, 'skin_has', lambda window_file: state['infoback'])
    monkeypatch.setattr(keymap.xbmcvfs, 'translatePath',
                        lambda path: path.replace('special://profile/', str(tmp_path) + '/'))
    monkeypatch.setattr(keymap.xbmcvfs, 'mkdirs', lambda path: os.makedirs(path, exist_ok=True))
    monkeypatch.setattr(keymap.xbmc, 'getSkinDir', lambda: state['skin'], raising=False)
    monkeypatch.setattr(keymap.kodi, 'setting_bool', lambda key: state['on'])
    monkeypatch.setattr(keymap.kodi, 'addon', lambda: type('A', (), {'getAddonInfo': lambda self, key: ROOT})())
    return tmp_path / 'keymaps' / keymap.NAME, state


def test_the_keymaps_follow_the_skin_and_setting(kodi_home):
    target, state = kodi_home
    player, home = target.parent / keymap.PLAYER_NAME, target.parent / keymap.HOME_NAME
    assert keymap.sync() == {keymap.NAME: 'installed', keymap.PLAYER_NAME: 'installed', keymap.HOME_NAME: 'installed'}
    assert keymap.MARK in target.read_bytes() and keymap.PLAYER_MARK in player.read_bytes()
    assert keymap.HOME_MARK in home.read_bytes()
    assert keymap.sync() == {}                        # already there
    state['skin'] = 'skin.estuary'
    assert keymap.sync() == {keymap.NAME: 'removed', keymap.PLAYER_NAME: 'removed', keymap.HOME_NAME: 'removed'}
    assert not target.exists() and not player.exists() and not home.exists()
    # The Live TV setting off: only the player's keys.
    state['skin'], state['on'] = keymap.SKIN, False
    assert keymap.sync() == {keymap.PLAYER_NAME: 'installed', keymap.HOME_NAME: 'installed'} and not target.exists()


def test_someone_elses_keymap_of_that_name_is_left_alone(kodi_home):
    target, state = kodi_home
    target.parent.mkdir()
    target.write_bytes(b'<keymap/>')
    state['on'] = False
    keymap.sync()
    assert target.read_bytes() == b'<keymap/>'


def test_the_info_pages_back_comes_with_a_skyline_that_has_its_window(kodi_home):
    target, state = kodi_home
    back = target.parent / keymap.INFO_BACK_NAME
    keymap.sync()
    assert not back.exists()                          # an older Skyline: Kodi's own Back
    state['infoback'] = True
    assert keymap.sync() == {keymap.INFO_BACK_NAME: 'installed'}
    assert keymap.INFO_BACK_MARK in back.read_bytes() and b'ActivateWindow(1194)' in back.read_bytes()
    state['infoback'] = False                         # the skin went back to one without it
    assert keymap.sync() == {keymap.INFO_BACK_NAME: 'removed'} and not back.exists()
