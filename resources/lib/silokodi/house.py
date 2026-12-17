# -*- coding: utf-8 -*-
"""The house at a glance (Skyline's Home panel, window 1178, and a line on
the screensaver): battery, power and price, the car, hot water and the
weather, from the camera server's /home.json (dmb cameras/home.py, which
reads Home Assistant; its token stays there).

The service asks every ACTIVE seconds while the panel or the screensaver
shows, else every IDLE (so the bar's button knows whether there is a panel),
and publishes the values as text (silokodi.house.*): the skin only shows them.
"""
import time

from . import kodi

PANEL = 1178
ACTIVE, IDLE = 30, 600
TIMEOUT = 5
FIELDS = ('battery', 'battery.sub', 'now', 'now.sub', 'today', 'today.sub', 'water', 'water.sub',
          'outside', 'outside.sub', 'free', 'free.sub', 'car', 'car.sub', 'car.age', 'car.picture',
          'updated', 'strip')
SMALL = 0.05  # kW below which a flow counts as none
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
    if water.get('temp') is not None:
        out['water'] = degrees(water['temp'])
        out['water.sub'] = 'Empty' if water.get('none') else 'Running low' if water.get('low') else 'Hot'
    if weather.get('temp') is not None:
        out['outside'] = degrees(weather['temp'])
        condition = CONDITIONS.get(weather.get('condition') or '', (weather.get('condition') or '').capitalize())
        span = '%s / %s' % (degrees(weather['high']), degrees(weather['low'])) \
            if weather.get('high') is not None and weather.get('low') is not None else ''
        out['outside.sub'] = ' · '.join(p for p in (condition, span) if p)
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
        if car.get('picture') and server:
            out['car.picture'] = server + car['picture']
    out['updated'] = at(values.get('updated') or now)
    out['strip'] = '   ·   '.join(p for p in (
        'Battery %s' % out['battery'] if out['battery'] else '', 'Car %s' % out['car'] if out['car'] else '',
        out['outside']) if p)
    return out


class House(object):
    """Asks the camera server for the values when due (tick, from the service's
    loop) and publishes them."""

    def __init__(self):
        self.asked_at = 0
        self.asking = False
        self.shown = {}

    def server(self):
        # Its own server when set (house_server: internal), else the camera server.
        return (kodi.setting('house_server') or kodi.setting('cameras_server') or '').strip().rstrip('/')

    def tick(self, now=None):
        import xbmc
        now = now or time.time()
        if self.asking or not self.server():
            return
        active = xbmc.getCondVisibility('Window.IsVisible(%d) | System.ScreenSaverActive' % PANEL)
        if now - self.asked_at >= (ACTIVE if active else IDLE):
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

    def publish(self, values):
        for key, value in values.items():
            if self.shown.get(key) != value:
                kodi.set_property('house.' + key, value)
        self.shown = values

    def refresh(self):
        """Ask at the next tick (the panel opening)."""
        self.asked_at = 0
