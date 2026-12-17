# -*- coding: utf-8 -*-
"""Missing and upcoming episodes in a show's episode row, as Silo's Apple TV
app shows them. Silo lists a season's episodes that have no file
(GET /catalog/items/{season}/unavailable-episodes): those airing today or
later are upcoming, earlier ones missing. They sit among the library's
episodes by number; a run of more than three missing ones with nothing
between becomes one card. A missing card requests its season as the season's
request state offers (GET /catalog/items/{season}/request-state, whose
`request` is the body to send).

Silo's air dates are the network's (a US show's Sunday 20:00); the cards say
the day where Kodi is (Monday 01:00 in the UK, as Sonarr and the poster sync
say), from the show's air time and its network's zone: Silo's when it knows
it, else its country's."""
import datetime
import time

from . import mapping

STACK_AFTER = 3            # a run longer than this many missing episodes is one card
GAPS_SECONDS = 600         # how long a season's answer is kept
SEASONS_SECONDS = 3600     # and a show's seasons
# A show's country (Silo gives codes, sometimes names) -> where its air time is.
COUNTRY_ZONES = {'us': 'America/New_York', 'united states': 'America/New_York', 'ca': 'America/Toronto',
                 'canada': 'America/Toronto', 'gb': 'Europe/London', 'uk': 'Europe/London',
                 'united kingdom': 'Europe/London', 'ie': 'Europe/Dublin', 'au': 'Australia/Sydney',
                 'australia': 'Australia/Sydney', 'nz': 'Pacific/Auckland', 'fr': 'Europe/Paris', 'france': 'Europe/Paris',
                 'de': 'Europe/Berlin', 'germany': 'Europe/Berlin', 'es': 'Europe/Madrid', 'it': 'Europe/Rome',
                 'nl': 'Europe/Amsterdam', 'be': 'Europe/Brussels', 'se': 'Europe/Stockholm', 'no': 'Europe/Oslo',
                 'dk': 'Europe/Copenhagen', 'fi': 'Europe/Helsinki', 'jp': 'Asia/Tokyo', 'japan': 'Asia/Tokyo',
                 'kr': 'Asia/Seoul', 'south korea': 'Asia/Seoul', 'in': 'Asia/Kolkata', 'br': 'America/Sao_Paulo',
                 'mx': 'America/Mexico_City'}
WEEKDAY_NAMES = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

_cache = {}


def _kept(key, seconds, fetch, now=None):
    now = time.time() if now is None else now
    found = _cache.get(key)
    if found and now - found[0] < seconds:
        return found[1]
    value = fetch()
    _cache[key] = (now, value)
    return value


def forget(series_id, season):
    _cache.pop(('gaps', series_id, int(season)), None)


def season_id(client, series_id, season):
    """Silo's id for a show's season (its number), or ''."""
    seasons = _kept(('seasons', series_id), SEASONS_SECONDS, lambda: client.seasons(series_id))
    for entry in seasons:
        if entry.get('season_number') == int(season):
            return entry.get('content_id') or ''
    return ''


def request_state(client, season_item):
    """The season's request state: {'state': requestable|requested|none,
    'body': what to send, 'by_viewer': bool}."""
    answer = client.get('/catalog/items/%s/request-state' % season_item) or {}
    return {'state': answer.get('state') or 'none', 'body': answer.get('request'),
            'by_viewer': answer.get('requested_by_viewer') is not False}


def schedule(client, series_id):
    """When a show airs: {'time': 'HH:MM', 'zone': IANA zone}, either may be ''."""
    def fetch():
        show = client.item(series_id) or {}
        zone = show.get('air_timezone') or ''
        for country in show.get('countries') or []:
            zone = zone or COUNTRY_ZONES.get(str(country).strip().lower(), '')
        return {'time': show.get('air_time') or '', 'zone': zone}
    return _kept(('schedule', series_id), SEASONS_SECONDS, fetch)


def local_date(air_date, air_time, zone, here=None):
    """The day an airing (the network's date, time and zone) falls on where
    Kodi is (here: a tzinfo, else the system's): YYYY-MM-DD. The date as given
    when the time or zone is unknown."""
    day = _date(air_date)
    try:
        hours, minutes = (int(part) for part in (air_time or '').split(':')[:2])
        import zoneinfo
        at = datetime.datetime(day.year, day.month, day.day, hours, minutes, tzinfo=zoneinfo.ZoneInfo(zone))
    except Exception:  # no time, no zone, or no zone data: the network's date
        return air_date
    return (at.astimezone(here) if here else at.astimezone()).date().isoformat()


def season_gaps(client, series_id, season):
    """A season's episodes Silo has no file for, with its request state when
    any is missing: {'episodes': [...], 'request': state or None}. Kept a while."""
    def fetch():
        item = season_id(client, series_id, season)
        if not item:
            return {'episodes': [], 'request': None}
        episodes = (client.get('/catalog/items/%s/unavailable-episodes' % item) or {}).get('items') or []
        when = {}
        try:
            when = schedule(client, series_id) if episodes else {}
        except Exception:  # the network's dates, then
            pass
        episodes = [dict({field: episode.get(field) for field in ('episode_number', 'title', 'overview', 'runtime',
                                                                  'still_url', 'still_is_episode_still')},
                         air_date=local_date(episode.get('air_date'), when.get('time'), when.get('zone')))
                    for episode in episodes]
        missing = any(kind_of(episode.get('air_date')) == 'missing' for episode in episodes)
        state = request_state(client, item) if missing else None
        if state:
            state.pop('body', None)  # read again when sent: it may have changed
        return {'episodes': episodes, 'request': state, 'season_id': item}
    return _kept(('gaps', series_id, int(season)), GAPS_SECONDS, fetch)


def _date(value):
    try:
        return datetime.date(*(int(part) for part in (value or '')[:10].split('-')))
    except (TypeError, ValueError):
        return None


def kind_of(air_date, today=None):
    """'upcoming' (airs today or later), 'missing' (aired), or '' (no date)."""
    day = _date(air_date)
    if not day:
        return ''
    return 'upcoming' if day >= (today or datetime.date.today()) else 'missing'


def air_label(air_date, today=None):
    """'Airs today', 'Airs tomorrow', 'Airs Monday' within a week, else 'Airs 25 Dec 2026';
    'Aired 2 Oct 2026' for one that has."""
    today = today or datetime.date.today()
    day = _date(air_date)
    if not day:
        return ''
    days = (day - today).days
    if days < 0:
        return mapping.aired_label(air_date)
    if days == 0:
        return 'Airs today'
    if days == 1:
        return 'Airs tomorrow'
    if days < 7:
        return 'Airs ' + WEEKDAY_NAMES[day.weekday()]
    return 'Airs ' + mapping.short_date(air_date)


def entries(have, unavailable, today=None):
    """The row's cards in episode order: ('episode', number) for each library
    episode, ('gap', episode) for each missing or upcoming one, and
    ('stack', [episodes]) for a run of more than STACK_AFTER missing ones."""
    have = sorted(set(have))
    gaps = [dict(episode, kind=kind_of(episode.get('air_date'), today)) for episode in unavailable
            if episode.get('episode_number') not in have and kind_of(episode.get('air_date'), today)]
    cards = [(number, 'episode', number) for number in have] + \
            [(gap['episode_number'], 'gap', gap) for gap in gaps]
    cards.sort(key=lambda card: (card[0], card[1] == 'gap'))
    out, run = [], []

    def flush():
        if len(run) > STACK_AFTER:
            out.append(('stack', list(run)))
        else:
            out.extend(('gap', gap) for gap in run)
        del run[:]
    for _, what, value in cards:
        if what == 'gap' and value['kind'] == 'missing':
            run.append(value)
            continue
        flush()
        out.append((what, value))
    flush()
    return out
