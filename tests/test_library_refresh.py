# -*- coding: utf-8 -*-
"""After a sync, only a list of the library or of this add-on is refreshed:
another add-on's list would run that add-on again (its spinner, mid-browse)."""
import xbmc

from resources.lib.silokodi import kodi


class Idle(object):
    def isPlaying(self):
        return False


def refresh(monkeypatch, path, update_library=False):
    ran = []
    monkeypatch.setattr(xbmc, 'Player', Idle)
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda condition: condition == 'Window.IsMedia')
    monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: path if label == 'Container.FolderPath' else '')
    monkeypatch.setattr(xbmc, 'executebuiltin', ran.append)
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: None)
    done = kodi.refresh_library_views(update_library=update_library)
    return ran, done


def test_a_library_list_is_refreshed(monkeypatch):
    assert refresh(monkeypatch, 'videodb://tvshows/titles/')[0] == ['Container.Refresh']
    assert refresh(monkeypatch, 'library://video/movies/')[0] == ['Container.Refresh']


def test_this_addons_list_is_refreshed(monkeypatch):
    assert refresh(monkeypatch, 'plugin://plugin.video.kodiconnectforsilo/?mode=row')[0] == ['Container.Refresh']


def test_another_addons_list_is_left_alone(monkeypatch):
    assert refresh(monkeypatch, 'plugin://plugin.video.iplayerwww/?mode=101')[0] == []


def test_a_library_update_still_waits_in_any_list(monkeypatch):
    ran, done = refresh(monkeypatch, 'plugin://plugin.video.youtube/', update_library=True)
    assert ran == [] and done is False
