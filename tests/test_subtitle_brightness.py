# -*- coding: utf-8 -*-
"""Silo's subtitle brightness by dynamic range (playback.subtitle_brightness)
on Kodi's subtitle colour."""
import pytest
import xbmc

from resources.lib.silokodi import kodi, subtitlebrightness as sb


def test_kodis_hdr_types_map_to_silos_ranges():
    assert [sb.dynamic_range(t) for t in ('', 'hdr10', 'hdr10plus', 'hlg', 'dolbyvision')] == \
        ['sdr', 'hdr', 'hdr', 'hdr', 'dolbyVision']


def test_the_colour_is_scaled_and_keeps_its_opacity():
    assert sb.dimmed('FFFFFFFF', 70) == 'FFB3B3B3'
    assert sb.dimmed('80FFFF00', 50) == '80808000'
    assert sb.dimmed('FFFFFFFF', 100) == 'FFFFFFFF'


def test_unset_or_out_of_bounds_is_full_brightness():
    values = {'hdr': 70, 'dolbyVision': 5}
    assert (sb.percent(values, 'hdr'), sb.percent(values, 'sdr'), sb.percent(values, 'dolbyVision')) == (70, 100, 100)


class FakeClient(object):
    def __init__(self, values):
        self.values = values

    def get(self, path, **params):
        assert (path, params) == ('/settings/values/effective', {'keys': sb.SETTING})
        return {'items': [{'key': sb.SETTING, 'value': self.values}]}


@pytest.fixture
def player(monkeypatch, tmp_path):
    state = {'colour': 'FFFFFFFF', 'hdr': 'dolbyvision', 'playing': True}
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))
    monkeypatch.setattr(sb, 'kodi_colour', lambda: state['colour'])
    monkeypatch.setattr(sb, 'set_kodi_colour', lambda colour: state.__setitem__('colour', colour))
    monkeypatch.setattr(xbmc, 'getCondVisibility', lambda condition: state['playing'])
    monkeypatch.setattr(xbmc, 'getInfoLabel', lambda label: state['hdr'] if label == 'VideoPlayer.HdrType' else '2160')
    return state


def test_a_dolby_vision_title_dims_and_the_stop_puts_it_back(player):
    sb.apply(FakeClient({'sdr': 100, 'hdr': 70, 'dolbyVision': 60}), wait=0.5).join()
    assert player['colour'] == 'FF999999'
    assert sb.restore() and player['colour'] == 'FFFFFFFF'
    assert not sb.restore()  # nothing kept any more


def test_the_next_title_scales_the_viewers_colour_not_the_dimmed_one(player):
    client = FakeClient({'hdr': 50, 'dolbyVision': 60})
    sb.apply(client, wait=0.5).join()
    player['hdr'] = 'hdr10'
    sb.apply(client, wait=0.5).join()  # no stop between (a playlist's next item)
    assert player['colour'] == 'FF808080'
    sb.restore()
    assert player['colour'] == 'FFFFFFFF'


def test_full_brightness_leaves_kodis_colour_alone(player):
    sb.apply(FakeClient({'sdr': 100, 'hdr': 100, 'dolbyVision': 100}), wait=0.5).join()
    assert player['colour'] == 'FFFFFFFF' and not sb.restore()


def test_stopped_before_it_lands_leaves_the_colour(player):
    player['playing'] = False
    sb.apply(FakeClient({'sdr': 50}), wait=0.5).join()
    assert player['colour'] == 'FFFFFFFF'


def test_silo_unreachable_changes_nothing(player):
    class Down(object):
        def get(self, *args, **kwargs):
            raise IOError('down')
    sb.apply(Down(), wait=0.5).join()
    assert player['colour'] == 'FFFFFFFF'


def test_a_stop_while_silo_is_asked_keeps_the_viewers_colour(player):
    class Slow(FakeClient):
        def get(self, path, **params):
            sb.restore()  # playback stops while the setting is on its way
            return FakeClient.get(self, path, **params)
    sb.apply(Slow({'dolbyVision': 60}), wait=0.5).join()
    assert player['colour'] == 'FFFFFFFF' and not sb.restore()


def test_no_dimming_when_the_viewers_colour_cannot_be_kept(player, monkeypatch):
    monkeypatch.setattr(sb, '_save', lambda colour: False)
    sb.apply(FakeClient({'dolbyVision': 60}), wait=0.5).join()
    assert player['colour'] == 'FFFFFFFF'
