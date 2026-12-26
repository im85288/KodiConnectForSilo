# -*- coding: utf-8 -*-
"""The house at a glance (Skyline's Home page, window 1178): the house picture's solar, home and grid
tiles with the way power flows, the battery and its plan, heating and hot water, the car, the weather
and anything needing attention; the Cameras page's strip has the weather and the front door's lock. From
the camera server's /home.json (the server reads Home Assistant; its token stays there).

The service asks every ACTIVE seconds while either page shows, else every IDLE (so the bar's button knows
whether there is a page), and publishes the values as text (silokodi.house.*): the skin only shows them.
"""
import os
import time

from . import kodi
from .dates import clock as at, day_and_time, time_or_day as day_time

PANEL = 1178
CAMERAS_PAGE = 1185  # its strip shows the weather and the front door's lock: asked as often while it shows
ACTIVE, IDLE = 30, 600
TIMEOUT = 5
# What Skyline shows (its build_house.py and the Cameras page's strip; house.on and house.error are ask()'s).
FIELDS = ('battery', 'battery.power', 'battery.level', 'outside', 'outside.sub', 'outside.line', 'outside.icon', 'sky',
          'free', 'car', 'car.picture', 'car.plugged', 'heat_pump', 'today.line', 'updated',
          'plan.now', 'plan.now.kind', 'plan.now.sub', 'plan.next', 'plan.next.kind', 'plan.next.sub', 'plan.next.sub2',
          'alerts', 'solar', 'home', 'grid', 'grid.sub', 'door', 'door.ok',
          'flow.solar', 'flow.battery', 'flow.grid', 'flow.heat', 'flow.car')
# The profile's folder of the plan's chart pictures, which earlier versions kept (Skyline 0.63 dropped the chart).
OLD_CHARTS = 'house'
# Home Assistant's conditions as the skin's weather icons (Kodi's weather codes: media/weather/small/N.png),
# (day, night) where they differ.
ICONS = {'clear-night': '31', 'cloudy': '26', 'fog': '20', 'hail': '18', 'lightning': '4', 'lightning-rainy': '4',
         'partlycloudy': ('30', '29'), 'pouring': '12', 'rainy': '11', 'snowy': '16', 'snowy-rainy': '5',
         'sunny': ('32', '31'), 'windy': '24', 'windy-variant': '24', 'exceptional': 'na'}
# Home Assistant's conditions as Skyline's weather backgrounds (media/silo/sky/<sky>-day|night.jpg,
# tools/make_sky.py); anything else, cloud.
SKIES = {'sunny': 'clear', 'clear-night': 'clear', 'partlycloudy': 'partly', 'windy': 'partly',
         'windy-variant': 'partly', 'cloudy': 'cloudy', 'exceptional': 'cloudy', 'rainy': 'rain',
         'pouring': 'pouring', 'lightning': 'storm', 'lightning-rainy': 'storm', 'hail': 'storm',
         'snowy': 'snow', 'snowy-rainy': 'snow', 'fog': 'fog'}
# The battery plan's kinds as the camera server names them, in words.
KINDS = {'charge': 'Charge', 'hold': 'Hold', 'export': 'Export', 'demand': 'Demand'}
SMALL = 0.05  # kW below which a flow counts as none
HEAT_PUMP_ON = 50  # W the heat pump draws when it's running
# Home Assistant's weather conditions, in words.
CONDITIONS = {'clear-night': 'Clear', 'cloudy': 'Cloudy', 'fog': 'Fog', 'hail': 'Hail', 'lightning': 'Thunder',
              'lightning-rainy': 'Thunderstorms', 'partlycloudy': 'Partly cloudy', 'pouring': 'Heavy rain',
              'rainy': 'Rain', 'snowy': 'Snow', 'snowy-rainy': 'Sleet', 'sunny': 'Sunny', 'windy': 'Windy',
              'windy-variant': 'Windy', 'exceptional': 'Unusual weather'}


def kw(value):
    return '%.1f kW' % value


def degrees(value):
    return '%d°' % value if value is not None else ''


def pence(value):
    return '%gp' % value


def step_until(step, trend=None):
    """A plan step's line: 'Falling · until 23:30', 'To 94% · until 02:00'..."""
    until = 'until %s' % at(step['end'])
    if step['kind'] == 'charge':
        return 'To %d%% · %s' % (step['target'], until) if step.get('target') is not None else until.capitalize()
    if step['kind'] == 'hold':
        return 'At %d%% · %s' % (step['target'], until) if step.get('target') is not None else until.capitalize()
    if step['kind'] == 'export':
        return 'Down to %d%% · %s' % (step['target'], until) if step.get('target') is not None else until.capitalize()
    if trend is not None and abs(trend) > 0.01:
        return '%s · %s' % ('Rising' if trend > 0 else 'Falling', until)
    return until.capitalize()


def step_detail(step):
    """What a coming step does: 'To 94% at 6.6p', 'Keep 94%', 'At 19.9p, to 33%'."""
    target = '%d%%' % step['target'] if step.get('target') is not None else ''
    if step['kind'] == 'charge':
        return ' at '.join(p for p in ('To %s' % target if target else 'Charge',
                                         pence(step['rate']) if step.get('rate') is not None else '') if p)
    if step['kind'] == 'hold':
        return 'Keep %s' % target if target else 'Hold'
    if step['kind'] == 'export':
        rate = 'At %s' % pence(step['export_rate']) if step.get('export_rate') is not None else 'Export'
        return '%s, to %s' % (rate, target) if target else rate
    return ''


def plan_texts(out, plan, now):
    """The plan's fields: the step now and the next one."""
    steps = plan.get('steps') or []
    if not steps:
        return
    current = steps[0]
    out['plan.now'], out['plan.now.kind'] = KINDS[current['kind']], current['kind']
    out['plan.now.sub'] = step_until(current, plan.get('trend'))
    coming = [s for s in steps[1:] if s['kind'] != 'demand']
    if coming:
        following = coming[0]
        out['plan.next'], out['plan.next.kind'] = KINDS[following['kind']], following['kind']
        out['plan.next.sub'] = '%s → %s' % (day_time(following['start'], now), at(following['end']))
        out['plan.next.sub2'] = step_detail(following)
    else:
        out['plan.next'], out['plan.next.kind'], out['plan.next.sub'] = 'Demand', 'demand', 'Nothing else planned'


def daytime(moment, sunrise, sunset):
    """Whether a moment is between sunrise and sunset (by time of day, from the next ones)."""
    if not sunrise or not sunset:
        return 7 <= time.localtime(moment).tm_hour < 17

    def of_day(when):
        local = time.localtime(when)
        return local.tm_hour * 3600 + local.tm_min * 60
    return of_day(sunrise) <= of_day(moment) < of_day(sunset)


def sky(condition, moment, weather):
    """The Home page's background for the weather now: its sky by day or by night
    ("rain-day", "clear-night"); '' without a condition (the page's plain dark)."""
    if not condition:
        return ''
    night = condition == 'clear-night' or not daytime(moment, weather.get('sunrise'), weather.get('sunset'))
    return '%s-%s' % (SKIES.get(condition, 'cloudy'), 'night' if night else 'day')


def icon(condition, moment, weather):
    found = ICONS.get(condition or '')
    if isinstance(found, tuple):
        found = found[0] if daytime(moment, weather.get('sunrise'), weather.get('sunset')) else found[1]
    return found or ''


def plugged(car):
    """Whether the home's charger is in the car: as the charger says (the car may be charging elsewhere), else the car."""
    plug, status = (car.get('plug') or '').lower(), (car.get('charging') or '').lower()
    return plug != 'ev disconnected' if plug else bool(status) and not status.startswith('not')


def today_line(house, energy):
    """Today so far: 'Solar 3.1 kWh · 58% self-powered · £2.76'."""
    solar, own, cost = energy.get('solar'), energy.get('self_powered'), house.get('cost_today')
    return ' · '.join(p for p in (
        '' if solar is None else 'Solar %.1f kWh' % solar,
        '' if own is None else '%d%% self-powered' % own,
        '' if cost is None else '%s£%.2f' % ('-' if cost < 0 else '', abs(cost) / 100.0)) if p)


DOOR_STATES = {'locked': 'locked', 'unlocked': 'unlocked', 'open': 'open', 'opening': 'opening',
               'locking': 'locking', 'unlocking': 'unlocking', 'jammed': 'jammed'}


def door_line(door):
    """The front door's lock for the Cameras page's strip: 'Door unlocked', 'Door locked'; locked with a battery
    that's low, 'Door battery low'. One thing at a time: the strip is one row."""
    state = DOOR_STATES.get(((door or {}).get('lock') or '').lower())
    if not state:
        return ''
    return 'Door %s' % ('battery low' if state == 'locked' and door.get('battery_low') else state)


def flows(out, values):
    """The house picture's tiles and moving lines: solar, the home, the grid, and which way power flows now
    ('in' is into the house: from the panels, the battery or the grid; to the heat pump or the car, its only
    way, also 'in')."""
    battery, house = values.get('battery') or {}, values.get('house') or {}
    energy, heating, car = values.get('energy') or {}, values.get('heating') or {}, values.get('car') or {}
    if house.get('solar') is not None:
        out['solar'] = kw(house['solar'])
        out['flow.solar'] = 'in' if house['solar'] > SMALL else ''
    if house.get('load') is not None:
        out['home'] = kw(house['load'])
    grid = house.get('grid')
    if grid is not None:
        out['grid'] = kw(abs(grid))
        out['flow.grid'] = 'in' if grid > SMALL else 'out' if grid < -SMALL else ''
        rate_in = pence(house['rate']) if house.get('rate') is not None else ''
        rate_out = pence(energy['export_rate']) if energy.get('export_rate') is not None else ''
        if out['flow.grid'] == 'in' and rate_in:
            out['grid.sub'] = 'Importing at %s' % rate_in
        elif out['flow.grid'] == 'out' and rate_out:
            out['grid.sub'] = 'Exporting at %s' % rate_out
        else:
            out['grid.sub'] = ' · '.join(p for p in ('%s in' % rate_in if rate_in else '',
                                                      '%s out' % rate_out if rate_out else '') if p)
    out['today.line'] = today_line(house, energy)
    power = battery.get('power') or 0
    out['flow.battery'] = 'in' if power > SMALL else 'out' if power < -SMALL else ''
    out['flow.heat'] = 'in' if (heating.get('heat_pump') or 0) > HEAT_PUMP_ON else ''
    out['flow.car'] = 'in' if ((car.get('charging') or '').lower() == 'charging'
                               or (car.get('power') or 0) > SMALL) else ''


def texts(values, server='', now=None):
    """{field: text} for the pages (FIELDS); '' for what isn't known."""
    now = now or time.time()
    out = dict.fromkeys(FIELDS, '')
    battery, car = values.get('battery') or {}, values.get('car') or {}
    weather, heating = values.get('weather') or {}, values.get('heating') or {}
    if battery.get('percent') is not None:
        out['battery'] = '%d%%' % battery['percent']
        power = battery.get('power') or 0
        out['battery.power'] = kw(abs(power)) if abs(power) > SMALL else ''
        out['battery.level'] = str(int(battery['percent']))
    if heating.get('heat_pump') is not None:
        out['heat_pump'] = kw(heating['heat_pump'] / 1000.0) if heating['heat_pump'] > HEAT_PUMP_ON else 'Off'
    if weather.get('temp') is not None:
        out['outside'] = degrees(weather['temp'])
        condition = CONDITIONS.get(weather.get('condition') or '', (weather.get('condition') or '').capitalize())
        span = '%s / %s' % (degrees(weather['high']), degrees(weather['low'])) \
            if weather.get('high') is not None and weather.get('low') is not None else ''
        out['outside.sub'] = ' · '.join(p for p in (condition, span) if p)
        out['outside.line'] = ' '.join(p for p in (out['outside'], condition) if p)  # the Cameras page's strip
        out['outside.icon'] = icon(weather.get('condition'), now, weather)
        out['sky'] = sky(weather.get('condition'), now, weather)
    session = values.get('free_session')
    if session:
        out['free'] = 'Now' if session['start'] <= now else day_and_time(session['start'], now)
    else:
        out['free'] = 'None'
    if car.get('percent') is not None:
        out['car'] = '%d%%' % car['percent']
        out['car.plugged'] = '1' if plugged(car) else ''
        if car.get('picture') and server:
            out['car.picture'] = server + car['picture']
    if values.get('plan'):
        plan_texts(out, values['plan'], now)
    flows(out, values)
    out['door'] = door_line(values.get('door'))
    door = values.get('door') or {}
    out['door.ok'] = '1' if door.get('lock') == 'locked' and not door.get('battery_low') else ''
    out['alerts'] = '  ·  '.join(values.get('alerts') or [])
    out['updated'] = at(values.get('updated') or now)
    return out


class House(object):
    """Asks the camera server for the values when due (tick, from the service's
    loop) and publishes them."""

    def __init__(self):
        self.asked_at = 0
        self.asking = False
        self.shown = {}
        self.tidied = False  # the old chart pictures removed (the first ask)

    def server(self):
        # Its own server when set (house_server: internal), else the camera server.
        return (kodi.setting('house_server') or kodi.setting('cameras_server') or '').strip().rstrip('/')

    def tick(self, now=None):
        """Each second: the settings are read only once an ask is due (each read loads the
        add-on's settings again)."""
        import xbmc
        now = now or time.time()
        if self.asking:
            return
        every = ACTIVE if xbmc.getCondVisibility(
            'Window.IsVisible(%d) | Window.IsVisible(%d)' % (PANEL, CAMERAS_PAGE)) else IDLE
        if now - self.asked_at < every:
            return
        if not self.server():
            # None set: looked for again in ACTIVE seconds, so one set now soon shows the bar's button.
            self.asked_at = now - every + ACTIVE
            return
        self.asked_at, self.asking = now, True
        kodi.background('house', self.ask)

    def ask(self):
        import requests
        server = self.server()
        try:
            response = requests.get(server + '/home.json', timeout=TIMEOUT)
            if response.status_code != 200:
                raise ValueError('%s: %s' % (response.status_code, response.text[:120]))
            self.publish(texts(response.json(), server))
            kodi.set_property('house.on', '1')
            kodi.set_property('house.error', '')
        except Exception as error:  # the panel says so; the bar's button goes once it never answered
            kodi.log_warning('Home panel: %s' % error)
            kodi.set_property('house.error', '1')
            if not self.shown:
                kodi.set_property('house.on', '')
        finally:
            self.asking = False
        if not self.tidied:
            self.tidied = True
            remove_old_charts(kodi.profile_dir())

    def publish(self, values):
        for key, value in values.items():
            if self.shown.get(key) != value:
                kodi.set_property('house.' + key, value)
        self.shown = values


def remove_old_charts(profile):
    """The plan's chart pictures earlier versions kept in the profile (OLD_CHARTS): only those
    files, then the folder if that leaves it empty."""
    folder = os.path.join(profile, OLD_CHARTS)
    try:
        names = os.listdir(folder)
    except OSError:
        return  # gone already
    for name in names:
        if name.startswith('plan-') and name.endswith(('.png', '.png.part')):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
    try:
        os.rmdir(folder)
    except OSError:
        pass  # something else is in it: left alone
