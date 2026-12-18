# -*- coding: utf-8 -*-
"""The house at a glance (house.py): the camera server's values as the panel's text."""
import time

from resources.lib.silokodi import house

NOW = time.mktime((2026, 12, 17, 15, 46, 0, 0, 0, -1))  # a Thursday, local time

VALUES = {'updated': NOW,
          'battery': {'percent': 59.0, 'power': 1.29},
          'house': {'load': 1.29, 'solar': 0.0, 'grid': 0.0, 'rate': 34.9, 'cost_today': 295.0},
          'car': {'percent': 93.0, 'range': 201.0, 'charging': 'not_plugged', 'target': 100.0, 'ends': None,
                  'power': 0.0, 'updated': NOW - 86400 + 3 * 60, 'zappi': 'Paused', 'plug': 'EV Disconnected',
                  'picture': '/home/car.jpg'},
          'water': {'temp': 43.0, 'low': True, 'none': False},
          'weather': {'temp': 7.0, 'condition': 'cloudy', 'high': 7.0, 'low': 6.0},
          'free_session': None}


def clock(monkeypatch):
    monkeypatch.setattr(house.kodi, 'clock', lambda moment: time.strftime('%H:%M', time.localtime(moment)))


def test_the_panel_s_text(monkeypatch):
    clock(monkeypatch)
    out = house.texts(VALUES, 'http://192.168.1.49:8098', NOW)
    assert (out['battery'], out['battery.sub']) == ('59%', 'Discharging 1.3 kW')
    assert (out['now'], out['now.sub']) == ('1.3 kW', 'Battery · 34.9p/kWh')
    assert (out['today'], out['water'], out['water.sub']) == ('£2.95', '43°', 'Running low')
    assert (out['outside'], out['outside.sub']) == ('7°', 'Cloudy · 7° / 6°')
    assert out['outside.line'] == '7° Cloudy'  # the Cameras page's strip
    assert (out['car'], out['car.sub']) == ('93%', '201 mi · Not plugged in')
    assert out['car.age'] == 'Updated yesterday 15:49'
    assert out['car.picture'] == 'http://192.168.1.49:8098/home/car.jpg'
    assert (out['free'], out['updated']) == ('None', '15:46')


def test_charging_the_car_and_the_battery(monkeypatch):
    clock(monkeypatch)
    values = dict(VALUES, battery={'percent': 40, 'power': -2.5},
                  house=dict(VALUES['house'], grid=3.1),
                  car=dict(VALUES['car'], charging='charging', ends=NOW + 3600 * 14 - 16 * 60, plug='EV Connected'))
    out = house.texts(values, '', NOW)
    assert out['battery.sub'] == 'Charging 2.5 kW' and out['now.sub'].startswith('Grid')
    assert out['car.sub'] == 'Charging to 100% · done 05:30' and out['car.picture'] == ''


def test_a_free_session_on_now_or_later(monkeypatch):
    clock(monkeypatch)
    later = dict(VALUES, free_session={'start': NOW + 2 * 86400 - 2 * 3600 - 46 * 60, 'end': NOW + 2 * 86400 - 3600 - 46 * 60})
    out = house.texts(later, '', NOW)
    assert (out['free'], out['free.sub']) == ('Sat 13:00', 'Until 14:00')
    on = dict(VALUES, free_session={'start': NOW - 600, 'end': NOW + 14 * 60})
    assert house.texts(on, '', NOW)['free'] == 'Now'


def test_what_isn_t_known_is_left_empty(monkeypatch):
    clock(monkeypatch)
    out = house.texts({'battery': {'percent': None}, 'car': {}, 'weather': {'temp': 7.0, 'condition': 'snowy'}}, '', NOW)
    assert out['battery'] == '' and out['car'] == '' and out['outside.sub'] == 'Snow'


def hour(h, m=0, day=0):
    return NOW + day * 86400 + (h - 15) * 3600 + (m - 46) * 60


PLAN = {'status': 'Demand', 'trend': -0.54, 'bill': {'today': 2.55, 'tomorrow': 2.8},
        'lowest': {'percent': 7.0, 'at': hour(23, 30, 1)},
        'chart': {'start': hour(15), 'hours': 27, 'picture': '/home/plan.png?v=1'},
        'steps': [{'kind': 'demand', 'start': hour(15, 35), 'end': hour(23, 30), 'target': None, 'rate': 34.95,
                   'export_rate': 13.97},
                  {'kind': 'charge', 'start': hour(23, 30), 'end': hour(2, 0, 1), 'target': 94.0, 'rate': 6.6,
                   'export_rate': 12.4},
                  {'kind': 'hold', 'start': hour(2, 0, 1), 'end': hour(4, 0, 1), 'target': 94.0, 'rate': 6.6,
                   'export_rate': 12.3},
                  {'kind': 'demand', 'start': hour(4, 0, 1), 'end': hour(18, 0, 1), 'target': None, 'rate': 34.95,
                   'export_rate': 13.0},
                  {'kind': 'export', 'start': hour(18, 0, 1), 'end': hour(18, 30, 1), 'target': 33.0, 'rate': 34.95,
                   'export_rate': 19.9}]}


def test_predbats_plan_on_the_page(monkeypatch):
    clock(monkeypatch)
    values = dict(VALUES, plan=PLAN, energy={'export_rate': 13.97, 'battery_hours': 3.1, 'home': 29.3, 'solar': 2.3,
                                             'solar_forecast': 2.7, 'self_powered': 68.0, 'imported': 35.2,
                                             'exported': 4.4, 'solar_tomorrow': 1.7},
                  heating={'heat_pump': 438.0, 'heat': 2030.0, 'immersion': 0.0, 'bedroom': 21.0, 'garage': 9.0},
                  alerts=['Freezer door open'])
    out = house.texts(values, '', NOW)
    assert (out['plan.now'], out['plan.now.kind'], out['plan.now.sub']) == ('Demand', 'demand', 'Falling · until 23:30')
    assert (out['plan.next'], out['plan.next.sub'], out['plan.next.sub2']) == ('Charge', '23:30 → 02:00', 'To 94% at 6.6p')
    assert out['plan.steps'] == '23:30  Charge to 94%     Fri 02:00  Hold     Fri 18:00  Export to 33%'
    assert (out['bill'], out['bill.sub'], out['bill.sub2']) == ('£2.55', 'Tomorrow £2.80', 'Spent so far £2.95')
    assert out['plan.lowest'] == 'Lowest 7% · Fri 23:30' and out['rates'] == '34.9p in · 13.97p out'
    assert [out['t%d' % n] for n in (0, 3, 9)] == ['15:00', 'Fri', '18:00']
    assert out['battery.sub'] == 'Out 1.3 kW · 3 h left' and out['battery.level'] == '59'
    assert (out['energy'], out['energy.sub'], out['energy.sub2']) == ('29.3 kWh', 'Solar 2.3 of 2.7 kWh', '68% self-powered')
    assert (out['heating'], out['heating.sub']) == ('2.0 kW', 'Heat pump 438 W · ×4.6')
    assert out['heating.sub2'] == 'Hot water 43° · low' and out['alerts'] == 'Freezer door open'


def test_the_next_step_from_a_charge(monkeypatch):
    clock(monkeypatch)
    plan = dict(PLAN, steps=PLAN['steps'][1:])
    out = house.texts(dict(VALUES, plan=plan), '', NOW)
    assert (out['plan.now'], out['plan.now.sub']) == ('Charge', 'To 94% · until 02:00')
    assert (out['plan.next'], out['plan.next.kind'], out['plan.next.sub2']) == ('Hold', 'hold', 'Keep 94%')


def test_the_weather_on_the_page_and_the_chart(monkeypatch):
    clock(monkeypatch)
    weather = dict(VALUES['weather'], condition='partlycloudy', sunrise=hour(8, 28, 1), sunset=hour(15, 39, 1),
                   hourly=[{'at': hour(18), 'condition': 'rainy', 'temp': 6.0},
                           {'at': hour(12, 0, 1), 'condition': 'partlycloudy', 'temp': 9.0},
                           {'at': hour(21, 0, 1), 'condition': 'partlycloudy', 'temp': 4.0}])
    out = house.texts(dict(VALUES, weather=weather, plan=PLAN), '', NOW)
    assert out['outside.icon'] == '29'  # 15:46: after sunset, the moon
    assert out['sky'] == 'partly-night'
    assert (out['w0'], out['wt0']) == ('30', '7°')  # 15:00, gone: now's weather, before sunset
    assert (out['w1'], out['wt1']) == ('11', '6°')  # 18:00, rain
    assert (out['w7'], out['wt7']) == ('30', '9°')  # Fri 12:00, the sun
    assert (out['w9'], out['w4']) == ('', '')       # no forecast within 1.5 h


def test_the_sky_behind_the_page():
    weather = {'sunrise': None, 'sunset': None}
    noon = time.mktime((2026, 12, 18, 12, 0, 0, 0, 0, -1))
    assert house.sky('rainy', noon, weather) == 'rain-day'
    assert house.sky('clear-night', noon, weather) == 'clear-night'
    assert house.sky('lightning-rainy', noon + 8 * 3600, weather) == 'storm-night'
    assert house.sky('something-new', noon, weather) == 'cloudy-day'
    assert house.sky('', noon, weather) == ''


def test_the_house_picture_s_tiles_and_flows(monkeypatch):
    clock(monkeypatch)
    values = dict(VALUES, energy={'solar': 1.9, 'solar_forecast': 3.1, 'solar_tomorrow': 1.3, 'home': 19.3,
                                  'self_powered': 55.0, 'imported': 30.7, 'export_rate': 15.84},
                  heating={'heat_pump': 474.0, 'heat': 1991.0})
    out = house.texts(values, '', NOW)
    assert (out['solar'], out['solar.sub'], out['solar.sub2']) == ('0.0 kW', 'Today 1.9 of 3.1 kWh', 'Tomorrow 1.3 kWh')
    assert (out['home'], out['home.sub'], out['home.sub2']) == ('1.3 kW', 'Today 19.3 kWh', '55% self-powered')
    assert (out['grid'], out['grid.sub'], out['grid.sub2']) == ('0.0 kW', '34.9p in · 15.84p out',
                                                                 'Today £2.95 · 30.7 kWh in')
    # The battery runs the house and the heat pump is on; no sun, no grid, the car isn't charging.
    assert [out['flow.' + k] for k in ('solar', 'battery', 'grid', 'heat', 'car')] == ['', 'in', '', 'in', '']


def test_flows_the_other_way(monkeypatch):
    clock(monkeypatch)
    values = dict(VALUES, battery={'percent': 40, 'power': -2.5},
                  house=dict(VALUES['house'], solar=3.2, grid=-1.4),
                  energy={'export_rate': 15.84}, heating={'heat_pump': 10.0},
                  car=dict(VALUES['car'], charging='charging', power=7.2))
    out = house.texts(values, '', NOW)
    assert (out['grid'], out['grid.sub']) == ('1.4 kW', 'Exporting at 15.84p')
    assert [out['flow.' + k] for k in ('solar', 'battery', 'grid', 'heat', 'car')] == ['in', 'out', 'out', '', 'in']
    values['house'] = dict(VALUES['house'], grid=2.0)
    assert house.texts(values, '', NOW)['grid.sub'] == 'Importing at 34.9p'


def test_the_front_door_s_lock():
    assert house.door_line({'lock': 'locked', 'battery_low': False}) == 'Front door locked'
    assert house.door_line({'lock': 'unlocked', 'battery_low': True}) == 'Front door unlocked · battery low'
    assert house.door_line({'lock': None}) == house.door_line(None) == house.door_line({'lock': 'gone'}) == ''
    out = house.texts(dict(VALUES, door={'lock': 'jammed'}), '', NOW)
    assert (out['door'], out['door.ok']) == ('Front door jammed', '')
    assert house.texts(dict(VALUES, door={'lock': 'locked', 'battery_low': False}), '', NOW)['door.ok'] == '1'
