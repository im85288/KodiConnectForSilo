# -*- coding: utf-8 -*-
"""The house at a glance (Skyline's Home page, window 1178): the battery, Predbat's plan with its chart,
the bill, power now, today's energy, heating and hot water, the car and anything needing attention, from
the camera server's /home.json (dmb cameras/home.py, which reads Home Assistant; its token stays there).

The service asks every ACTIVE seconds while the page shows, else every IDLE (so the bar's button knows
whether there is a page), and publishes the values as text (silokodi.house.*): the skin only shows them.
The plan's chart is a picture the camera server draws; it's kept as a file of its own per version
(CHART_DIR), as Kodi keeps a picture it fetched from an address however it changes.
"""
import os
import time

from . import kodi

PANEL = 1178
CAMERAS_PAGE = 1185  # its strip shows the weather and the front door's lock: asked as often while it shows
ACTIVE, IDLE = 30, 600
TIMEOUT = 5
FIELDS = ('battery', 'battery.sub', 'battery.level', 'now', 'now.sub', 'today', 'today.sub', 'water', 'water.sub',
          'outside', 'outside.sub', 'free', 'free.sub', 'car', 'car.sub', 'car.age', 'car.picture',
          'updated', 'plan.now', 'plan.now.kind', 'plan.now.sub', 'rates', 'plan.next', 'plan.next.kind',
          'plan.next.sub', 'plan.next.sub2', 'bill', 'bill.sub', 'bill.sub2', 'plan.lowest', 'plan.steps',
          'plan.on', 'power', 'power.sub', 'power.sub2', 'power.sub3', 'energy', 'energy.sub', 'energy.sub2',
          'energy.sub3', 'energy.sub4', 'heating', 'heating.sub', 'heating.sub2', 'heating.sub3', 'heating.sub4',
          'alerts', 'outside.icon', 'sky', 'solar', 'solar.sub', 'solar.sub2', 'home', 'home.sub', 'home.sub2',
          'outside.line', 'door', 'door.ok', 'grid', 'grid.sub', 'grid.sub2', 'flow.solar', 'flow.battery', 'flow.grid', 'flow.heat', 'flow.car') + tuple('%s%d' % (kind, n) for n in range(10) for kind in ('t', 'w', 'wt'))
CHART_DIR = 'house'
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
# Predbat's plan kinds (dmb home.py's kind_of), in Predbat's words.
KINDS = {'charge': 'Charge', 'hold': 'Hold', 'export': 'Export', 'demand': 'Demand'}
SMALL = 0.05  # kW below which a flow counts as none
HEAT_PUMP_ON = 50  # W the heat pump draws when it's running
# Home Assistant's weather conditions, in words.
CONDITIONS = {'clear-night': 'Clear', 'cloudy': 'Cloudy', 'fog': 'Fog', 'hail': 'Hail', 'lightning': 'Thunder',
              'lightning-rainy': 'Thunderstorms', 'partlycloudy': 'Partly cloudy', 'pouring': 'Heavy rain',
              'rainy': 'Rain', 'snowy': 'Snow', 'snowy-rainy': 'Sleet', 'sunny': 'Sunny', 'windy': 'Windy',
              'windy-variant': 'Windy', 'exceptional': 'Unusual weather'}


def at(moment):
    """A time of day as Kodi shows times."""
    return kodi.clock(moment)


def day_and_time(moment, now):
    """'15:49', 'yesterday 15:49', 'Sat 13:00' (this week), '14 Dec'."""
    day, today = time.localtime(moment)[:3], time.localtime(now)[:3]
    if day == today:
        return at(moment)
    if day == time.localtime(now - 86400)[:3]:
        return 'yesterday %s' % at(moment)
    if 0 < moment - now < 6 * 86400:
        return '%s %s' % (time.strftime('%a', time.localtime(moment)), at(moment))
    return '%d %s' % (time.localtime(moment).tm_mday, time.strftime('%b', time.localtime(moment)))


def kw(value):
    return '%.1f kW' % value


def degrees(value):
    return '%d°' % value if value is not None else ''


def day_time(moment, now):
    """'23:30' today, else 'Fri 23:30'."""
    if time.localtime(moment)[:3] == time.localtime(now)[:3]:
        return at(moment)
    return '%s %s' % (time.strftime('%a', time.localtime(moment)), at(moment))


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


def step_line(step, now):
    """A coming step in the plan's line: 'Fri 23:30  Charge to 94%', 'Fri 02:00  Hold'."""
    words = KINDS[step['kind']]
    if step.get('target') is not None and step['kind'] != 'hold':
        words += ' to %d%%' % step['target']
    return '%s  %s' % (day_time(step['start'], now), words)


def plan_texts(out, plan, now, weather=None):
    """The plan's fields: now, next, the coming steps, the lowest point, the chart's times."""
    steps = plan.get('steps') or []
    if not steps:
        return
    out['plan.on'] = '1'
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
    out['plan.steps'] = '     '.join(step_line(s, now) for s in coming[:5])
    bill = plan.get('bill')
    if bill:
        out['bill'] = '£%.2f' % bill['today']
        out['bill.sub'] = 'Tomorrow £%.2f' % bill['tomorrow']
    lowest = plan.get('lowest')
    if lowest:
        out['plan.lowest'] = 'Lowest %d%% · %s' % (lowest['percent'], day_time(lowest['at'], now))
    chart = plan.get('chart') or {}
    if chart.get('start'):
        for n in range(10):
            moment = chart['start'] + n * 3 * 3600
            out['t%d' % n] = (time.strftime('%a', time.localtime(moment))
                              if time.localtime(moment).tm_hour == 0 else at(moment))
        weather_marks(out, weather or {}, chart, now)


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


def weather_marks(out, weather, chart, now):
    """The forecast at each of the chart's times (w0..w9 the icon, wt0..wt9 the temperature): the hour's
    nearest forecast, the weather now for a time already gone."""
    hours = weather.get('hourly') or []
    for n in range(10):
        moment = chart['start'] + n * 3 * 3600
        if moment <= now:
            condition, temp = weather.get('condition'), weather.get('temp')
        else:
            near = min(hours, key=lambda hour: abs(hour['at'] - moment)) if hours else None
            if not near or abs(near['at'] - moment) > 5400:
                continue
            condition, temp = near.get('condition'), near.get('temp')
        out['w%d' % n] = icon(condition, moment, weather)
        out['wt%d' % n] = degrees(temp) if temp is not None else ''


def car_line(car, now):
    status = (car.get('charging') or '').lower()
    distance = '%d mi' % car['range'] if car.get('range') is not None else ''
    if status == 'charging':
        state = 'Charging to %d%%' % car['target'] if car.get('target') else 'Charging'
        if car.get('ends'):
            state += ' · done %s' % at(car['ends'])
        return state
    if status.startswith('not') and (car.get('plug') or '').lower() in ('', 'ev disconnected'):
        state = 'Not plugged in'
    elif status in ('completed', 'charging_completed', 'complete') or (car.get('percent') or 0) >= (car.get('target') or 101):
        state = 'Charged'
    else:
        state = 'Plugged in'
    return ' · '.join(p for p in (distance, state) if p)


DOOR_STATES = {'locked': 'locked', 'unlocked': 'unlocked', 'open': 'open', 'opening': 'opening',
               'locking': 'locking', 'unlocking': 'unlocking', 'jammed': 'jammed'}


def door_line(door):
    """The front door's lock for the Cameras page's strip: 'Front door locked', '... · battery low'."""
    state = DOOR_STATES.get(((door or {}).get('lock') or '').lower())
    if not state:
        return ''
    return 'Front door %s%s' % (state, ' · battery low' if door.get('battery_low') else '')


def flows(out, values):
    """The house picture's tiles and moving lines: solar, the home, the grid, and which way power flows now
    ('in' is into the house: from the panels, the battery or the grid; to the heat pump or the car, its only
    way, also 'in')."""
    battery, house = values.get('battery') or {}, values.get('house') or {}
    energy, heating, car = values.get('energy') or {}, values.get('heating') or {}, values.get('car') or {}
    if house.get('solar') is not None:
        out['solar'] = kw(house['solar'])
        out['flow.solar'] = 'in' if house['solar'] > SMALL else ''
    if energy.get('solar') is not None:
        out['solar.sub'] = ('Today %.1f of %.1f kWh' % (energy['solar'], energy['solar_forecast'])
                            if energy.get('solar_forecast') else 'Today %.1f kWh' % energy['solar'])
    if energy.get('solar_tomorrow') is not None:
        out['solar.sub2'] = 'Tomorrow %.1f kWh' % energy['solar_tomorrow']
    if house.get('load') is not None:
        out['home'] = kw(house['load'])
    if energy.get('home') is not None:
        out['home.sub'] = 'Today %.1f kWh' % energy['home']
    if energy.get('self_powered') is not None:
        out['home.sub2'] = '%d%% self-powered' % energy['self_powered']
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
    if house.get('cost_today') is not None:
        out['grid.sub2'] = ' · '.join(p for p in ('Today £%.2f' % (house['cost_today'] / 100.0),
                                                   '%.1f kWh in' % energy['imported']
                                                   if energy.get('imported') is not None else '') if p)
    power = battery.get('power') or 0
    out['flow.battery'] = 'in' if power > SMALL else 'out' if power < -SMALL else ''
    out['flow.heat'] = 'in' if (heating.get('heat_pump') or 0) > HEAT_PUMP_ON else ''
    out['flow.car'] = 'in' if ((car.get('charging') or '').lower() == 'charging'
                               or (car.get('power') or 0) > SMALL) else ''


def texts(values, server='', now=None):
    """{field: text} for the panel and the screensaver's line (FIELDS); '' for what isn't known."""
    now = now or time.time()
    out = dict.fromkeys(FIELDS, '')
    battery, house = values.get('battery') or {}, values.get('house') or {}
    car, water, weather = values.get('car') or {}, values.get('water') or {}, values.get('weather') or {}
    if battery.get('percent') is not None:
        out['battery'] = '%d%%' % battery['percent']
        power = battery.get('power') or 0
        out['battery.sub'] = ('Discharging %s' % kw(power) if power > SMALL else
                              'Charging %s' % kw(-power) if power < -SMALL else 'Idle')
        out['battery.level'] = str(int(battery['percent']))
    if house.get('load') is not None:
        out['now'] = kw(house['load'])
        grid, solar = house.get('grid') or 0, house.get('solar') or 0
        source = ('Grid' if grid > SMALL else 'Solar' if solar > SMALL else
                  'Battery' if (battery.get('power') or 0) > SMALL else '')
        rate = '%gp/kWh' % house['rate'] if house.get('rate') is not None else ''
        out['now.sub'] = ' · '.join(p for p in (source, rate) if p)
    if house.get('cost_today') is not None:
        out['today'] = '£%.2f' % (house['cost_today'] / 100.0)
        out['today.sub'] = 'Electricity so far'
        out['bill.sub2'] = 'Spent so far %s' % out['today']
    energy, heating = values.get('energy') or {}, values.get('heating') or {}
    if house.get('rate') is not None:
        out['rates'] = ' · '.join(p for p in ('%s in' % pence(house['rate']),
                                               '%s out' % pence(energy['export_rate'])
                                               if energy.get('export_rate') is not None else '') if p)
    if energy.get('battery_hours') is not None and (battery.get('power') or 0) > SMALL:
        out['battery.sub'] = 'Out %s · %d h left' % (kw(battery['power']), round(energy['battery_hours']))
    if house.get('load') is not None:
        out['power'] = kw(house['load'])
        out['power.sub'] = 'Solar %.1f · grid %.1f kW' % (house.get('solar') or 0, house.get('grid') or 0)
        power = battery.get('power') or 0
        out['power.sub2'] = ('Battery %s out' % kw(power) if power > SMALL else
                             'Battery %s in' % kw(-power) if power < -SMALL else 'Battery idle')
    if heating.get('heat_pump') is not None:
        out['power.sub3'] = 'Heat pump %s' % kw(heating['heat_pump'] / 1000.0)
    if energy.get('home') is not None:
        out['energy'] = '%.1f kWh' % energy['home']
        if energy.get('solar') is not None:
            out['energy.sub'] = ('Solar %.1f of %.1f kWh' % (energy['solar'], energy['solar_forecast'])
                                 if energy.get('solar_forecast') else 'Solar %.1f kWh' % energy['solar'])
        if energy.get('self_powered') is not None:
            out['energy.sub2'] = '%d%% self-powered' % energy['self_powered']
        if energy.get('imported') is not None and energy.get('exported') is not None:
            out['energy.sub3'] = 'Grid %.1f in · %.1f out' % (energy['imported'], energy['exported'])
        if energy.get('solar_tomorrow') is not None:
            out['energy.sub4'] = 'Solar tomorrow %.1f kWh' % energy['solar_tomorrow']
    if heating.get('heat') is not None:
        out['heating'] = kw(heating['heat'] / 1000.0)
        if heating.get('heat_pump'):
            out['heating.sub'] = 'Heat pump %d W · ×%.1f' % (heating['heat_pump'],
                                                              heating['heat'] / float(heating['heat_pump']))
        elif heating.get('heat_pump') is not None:
            out['heating.sub'] = 'Heat pump off'
    if water.get('temp') is not None:
        state = 'empty' if water.get('none') else 'low' if water.get('low') else 'hot'
        immersion = ' · immersion on' if (heating.get('immersion') or 0) > 50 else ''
        out['heating.sub2'] = 'Hot water %s · %s%s' % (degrees(water['temp']), state, immersion)
    rooms = ' · '.join(p for p in ('Bedroom %s' % degrees(heating['bedroom']) if heating.get('bedroom') is not None else '',
                                    'garage %s' % degrees(heating['garage']) if heating.get('garage') is not None else '')
                       if p)
    out['heating.sub3'] = rooms
    if water.get('temp') is not None:
        out['water'] = degrees(water['temp'])
        out['water.sub'] = 'Empty' if water.get('none') else 'Running low' if water.get('low') else 'Hot'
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
        if session['start'] <= now:
            out['free'], out['free.sub'] = 'Now', 'Until %s' % at(session['end'])
        else:
            out['free'] = day_and_time(session['start'], now)
            out['free.sub'] = 'Until %s' % at(session['end'])
    else:
        out['free'], out['free.sub'] = 'None', 'No session booked'
    if car.get('percent') is not None:
        out['car'] = '%d%%' % car['percent']
        out['car.sub'] = car_line(car, now)
        if car.get('updated'):
            out['car.age'] = 'Updated %s' % day_and_time(car['updated'], now)
        if car.get('locked') in ('locked', 'unlocked'):
            out['car.age'] = ' · '.join(p for p in (car['locked'].capitalize(), out['car.age']) if p)
        if car.get('picture') and server:
            out['car.picture'] = server + car['picture']
    if values.get('plan'):
        plan_texts(out, values['plan'], now, weather)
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
        self.chart = ''  # the chart's address on the camera server, as last kept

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
            values = response.json()
            shown = texts(values, server)
            shown['plan.picture'] = self.keep_chart(server, ((values.get('plan') or {}).get('chart') or {}).get('picture'))
            self.publish(shown)
            kodi.set_property('house.on', '1')
            kodi.set_property('house.error', '')
        except Exception as error:  # the panel says so; the bar's button goes once it never answered
            kodi.log_warning('Home panel: %s' % error)
            kodi.set_property('house.error', '1')
            if not self.shown:
                kodi.set_property('house.on', '')
        finally:
            self.asking = False

    def keep_chart(self, server, address):
        """The plan's chart as a file of its own per version (the page shows that file), the older ones
        deleted; the last one kept when the server has none."""
        import requests
        folder = os.path.join(kodi.profile_dir(), CHART_DIR)
        if not address:
            return self.shown.get('plan.picture', '')
        name = 'plan-%s.png' % ''.join(c for c in address.rsplit('=', 1)[-1] if c.isalnum())
        path = os.path.join(folder, name)
        if address != self.chart or not os.path.exists(path):
            response = requests.get(server + address, timeout=TIMEOUT)
            if response.status_code != 200:
                return self.shown.get('plan.picture', '')
            if not os.path.isdir(folder):
                os.makedirs(folder)
            with open(path + '.part', 'wb') as handle:
                handle.write(response.content)
            os.replace(path + '.part', path)
            self.chart = address
            for old in os.listdir(folder):
                if old != name and old.startswith('plan-'):
                    try:
                        os.remove(os.path.join(folder, old))
                    except OSError:
                        pass
        return path

    def publish(self, values):
        for key, value in values.items():
            if self.shown.get(key) != value:
                kodi.set_property('house.' + key, value)
        self.shown = values

    def refresh(self):
        """Ask at the next tick (the panel opening)."""
        self.asked_at = 0
