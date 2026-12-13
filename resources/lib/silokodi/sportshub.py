# -*- coding: utf-8 -*-
"""Skyline's Sports Hub (window 1184, as Sky Stream's): a panel beside a
match, opened from Live TV's overlay; or full screen from the TV page's
Sports button (open_hub(full)), the viewer's next match beside it. Its tabs:

- On TV: the guide's live sport on now (OK watches it, with ESPN's score and
  clock for a football match it knows, the one playing left out), then what
  it shows live in the next ONTV_AHEAD (OK sets or removes a reminder: the
  TV page's, tvrows.toggle_reminder).
- Fixtures: the viewer's teams' next matches (ESPN), each's channel once the
  guide lists it; OK sets or removes its reminder, or watches it when on.
- Results: the viewer's teams' last matches (the add-on's TV teams setting),
  newest first; the score stays hidden until OK on it (the skin's).
- Table: the league of the viewer's first team that has one, theirs marked.
- Highlights: my teams' only: the TV page's BBC iPlayer highlights (the
  service's) and the club's own YouTube highlights (CLUB_YOUTUBE).

ESPN's public site API (no key) gives the scores, results and tables. Its
answers are kept in the profile (CACHE) for the TTLs below, so the panel
opens with what was known and catches up after. open() publishes the
panel's values (silokodi.hub.*) and opens it; the service republishes them
every REFRESH seconds while it's open (publish)."""
import json
import re
import time

from . import fileio, kodi

WINDOW = 1184
API = 'https://site.api.espn.com/apis/'
SEARCH = 'https://site.web.api.espn.com/apis/common/v3/search'
CACHE = 'sportshub.json'
SCORES_TTL = 30
RESULTS_TTL = 3600
FIXTURES_TTL = 3600
GUIDE_TTL = 600  # the guide's live sport (reading the guide takes a while)
TABLE_TTL = 3600
TEAM_TTL = 30 * 86400
MISS_TTL = 86400
PAUSE = 300  # a failed call: no more for this long
REFRESH = 30  # the service's, while the panel is open
LIVE, FIXTURES, RESULTS, TABLE, HIGHLIGHTS = 16, 8, 6, 24, 8  # Skyline's lists hold as many
AHEAD = 3 * 3600  # live sport starting this soon is in On TV, the guide's unread
ONTV_AHEAD = 2 * 86400  # On TV's reach (the guide's is about two days)
LOGO_SIZE = 96
BIG_LOGO = 256  # the next match's badges
# A guide programme is a fixture's live showing if it starts this long before
# kick-off (the build-up) or after it, its title naming both sides.
BEFORE_KICK_OFF, AFTER_KICK_OFF = 2 * 3600, 15 * 60
MATCH_LENGTH = 3 * 3600  # a fixture this long past kick-off is over
# Not a team's own: "Leeds United" isn't "Newcastle United".
TEAM_COMMON = {'united', 'city', 'town', 'county', 'athletic', 'rovers', 'albion', 'wanderers', 'hotspur',
               'real', 'sporting', 'club', 'football', 'national', 'team', 'women', 'hove', 'and'}
# ESPN's other teams of a name: women's, youth and reserve sides.
NOT_FIRST_TEAM = re.compile(r'(\.w\.|wworld|women|\.u\d\d|u\d\d|youth|reserve)', re.I)
SPACE = ' '  # between a score's numbers and its dash (en space reads well on TV)
# On TV's matches to come: a fixture's title ("Napoli v AC Milan", "Rams @
# 49ers", "Columbus at NY Rangers"), not the live shows between ("Ref Watch").
MATCH_TITLE = re.compile(r'\s(v\.?|vs\.?|@|at)\s', re.I)


def fetch(url, **params):
    """ESPN's answer as a dict, or None if it failed."""
    import requests
    try:
        response = requests.get(url, params=params, timeout=8, headers={'User-Agent': 'KodiConnectForSilo'})
        response.raise_for_status()
        answer = response.json()
        return answer if isinstance(answer, dict) else None
    except (requests.RequestException, ValueError):
        return None


class Store(object):
    """ESPN's answers, kept (in the profile, at path) each for its TTL. With
    online False only what's kept is used: the panel opens at once."""

    def __init__(self, path, now, get=fetch, online=True):
        self.path, self.now, self.get, self.online = path, now, get, online
        try:
            with open(path, encoding='utf-8') as handle:
                data = json.load(handle)
            self.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.data = {}
        self.changed = False

    def answer(self, key, ttl, url, parse, **params):
        """What parse makes of ESPN's answer for url (kept as key: only that,
        ESPN's answers are 100s of KB), asked again after ttl; the kept one
        while ESPN fails, or None."""
        kept = self.data.setdefault('answers', {}).get(key)
        if kept and 'value' not in kept:  # kept by an earlier version: asked again
            kept = None
        fresh = kept and self.now - kept.get('at', 0) < ttl
        if fresh or not self.online or self.now < self.data.get('paused_until', 0):
            return kept.get('value') if kept else None
        answer = self.get(url, **params)
        if answer is None:
            self.data['paused_until'] = self.now + PAUSE
            self.changed = True
            return kept.get('value') if kept else None
        self.data['answers'][key] = {'at': self.now, 'value': parse(answer)}
        self.changed = True
        return self.data['answers'][key]['value']

    def made(self, key, ttl, make):
        """make()'s value (not ESPN's), kept as key and made again after ttl;
        the kept one offline, or while make gives None."""
        kept = self.data.setdefault('answers', {}).get(key)
        if kept and 'value' in kept and (self.now - kept.get('at', 0) < ttl or not self.online):
            return kept['value']
        if not self.online:
            return None
        value = make()
        if value is None:
            return kept.get('value') if kept else None
        self.data['answers'][key] = {'at': self.now, 'value': value}
        self.changed = True
        return value

    def team(self, name):
        """ESPN's football team called name: {'id', 'league'}, or None."""
        teams = self.data.setdefault('teams', {})
        kept = teams.get(name.lower())
        if kept and self.now - kept.get('at', 0) < (TEAM_TTL if kept.get('team') else MISS_TTL):
            return kept.get('team')
        if not self.online or self.now < self.data.get('paused_until', 0):
            return kept.get('team') if kept else None
        answer = self.get(SEARCH, query=name, limit=10, type='team')
        if answer is None:
            self.data['paused_until'] = self.now + PAUSE
            self.changed = True
            return kept.get('team') if kept else None
        teams[name.lower()] = {'at': self.now, 'team': chosen_team(name, answer.get('items') or [])}
        self.changed = True
        return teams[name.lower()]['team']

    def keep(self):
        if self.changed:
            try:
                fileio.write_json(self.path, {'teams': self.data.get('teams', {}),
                                              'answers': self.data.get('answers', {}),
                                              'paused_until': self.data.get('paused_until', 0)})
            except OSError:
                pass


def chosen_team(name, items):
    """The football first team called name among ESPN's search results (its
    men's: "England" is also the women's and the under-17s')."""
    wanted = name.strip().lower()
    found = [i for i in items if i.get('sport') == 'soccer' and (i.get('displayName') or '').lower() == wanted
             and i.get('id')]
    found.sort(key=lambda i: bool(NOT_FIRST_TEAM.search(i.get('league') or '')))
    if not found:
        return None
    return {'id': str(found[0]['id']), 'league': found[0].get('defaultLeagueSlug') or found[0].get('league') or ''}


def logo(url, size=LOGO_SIZE):
    """A team's badge, small (ESPN's are 500 px)."""
    match = re.match(r'https?://a\.espncdn\.com(/i/teamlogos/.+)$', url or '')
    if not match:
        return url or ''
    return 'https://a.espncdn.com/combiner/i?img=%s&h=%d&w=%d' % (match.group(1), size, size)


def words(name):
    return {w for w in re.findall(r'[a-z]{4,}', (name or '').lower()) if w not in TEAM_COMMON}


def team_words(team):
    """A team's distinctive words in all its names ("Wolverhampton Wanderers",
    "Wolves")."""
    return set().union(*(words(team.get(key)) for key in ('displayName', 'shortDisplayName', 'name', 'location')))


def score_text(home, away):
    return '%s%s–%s%s' % (home, SPACE, SPACE, away)


def events(scoreboard):
    """ESPN's scoreboard as [{'home', 'away', 'home_words', 'away_words',
    'state' (pre, in or post), 'score', 'clock'}]."""
    found = []
    for event in (scoreboard or {}).get('events') or []:
        try:
            competition = event['competitions'][0]
            sides = {c.get('homeAway'): c for c in competition['competitors']}
            home, away = sides['home'], sides['away']
            status = competition.get('status') or event.get('status') or {}
        except (KeyError, IndexError, TypeError):
            continue
        state = ((status.get('type') or {}).get('state')) or ''
        clock = status.get('displayClock') or ''
        if state == 'post':
            clock = (status.get('type') or {}).get('shortDetail') or 'FT'
        elif state == 'in' and (status.get('type') or {}).get('name') == 'STATUS_HALFTIME':
            clock = 'HT'
        found.append({'home': home['team'].get('displayName') or '', 'away': away['team'].get('displayName') or '',
                      'home_words': sorted(team_words(home['team'])), 'away_words': sorted(team_words(away['team'])),
                      'state': state, 'clock': clock if state != 'pre' else '',
                      'score': score_text(goals(home) or '0', goals(away) or '0') if state != 'pre' else ''})
    return found


def event_for(title, found):
    """The scoreboard's event a programme's title is ("Newcastle United v
    Chelsea"): both its teams' words in the title; None if none or not sure."""
    said = words(title)
    matches = [e for e in found if said & set(e['home_words']) and said & set(e['away_words'])]
    return matches[0] if len(matches) == 1 else None


def scoreboard_events(store):
    return store.answer('scores', SCORES_TTL, API + 'site/v2/sports/soccer/all/scoreboard', events) or []


def goals(side):
    """A side's goals in ESPN's schedule ({'displayValue': '2'}) or scoreboard ('2')."""
    score = side.get('score')
    return str(score.get('displayValue', '')) if isinstance(score, dict) else str(score or '')


def short_name(team):
    return team.get('shortDisplayName') or team.get('displayName') or ''


def badge(team):
    return logo(((team.get('logos') or [{}])[0]).get('href'))


def played(schedule):
    """A team's schedule's finished matches: [{'id', 'when', 'competition',
    'home', 'away'}], a side {'id', 'name' (short: "Man United"), 'badge',
    'goals', 'winner'}."""
    found = []
    for event in (schedule or {}).get('events') or []:
        try:
            competition = event['competitions'][0]
            if not competition['status']['type'].get('completed'):
                continue
            sides = {c.get('homeAway'): c for c in competition['competitors']}
            home, away = sides['home'], sides['away']
        except (KeyError, IndexError, TypeError):
            continue
        league = event.get('league') or {}
        found.append({'id': str(event.get('id') or ''), 'when': event.get('date') or '',
                      'competition': league.get('shortName') or league.get('name') or '',
                      'home': side_record(home), 'away': side_record(away)})
    return found


def side_record(side):
    team = side.get('team') or {}
    return {'id': str(team.get('id') or ''), 'name': short_name(team), 'badge': badge(team), 'goals': goals(side),
            'winner': bool(side.get('winner'))}


def results(store, teams, most=RESULTS):
    """The teams' (ESPN's: Store.team) last matches, newest first, as the
    Results tab's values."""
    found, seen = [], set()
    for team in teams:
        for match in store.answer('schedule.%s' % team['id'], RESULTS_TTL,
                                  API + 'site/v2/sports/soccer/all/teams/%s/schedule' % team['id'], played) or []:
            if match['id'] in seen:
                continue
            seen.add(match['id'])
            home, away = match['home'], match['away']
            mine, other = (home, away) if home['id'] == team['id'] else (away, home)
            found.append({'when': match['when'], 'date': day_text(match['when']), 'competition': match['competition'],
                          'line': '  ·  '.join(p for p in (day_text(match['when']), match['competition']) if p),
                          'home': home['name'], 'away': away['name'], 'home_badge': home['badge'],
                          'away_badge': away['badge'], 'score': score_text(home['goals'], away['goals']),
                          'centre': centre_url(match['id']),
                          'outcome': 'W' if mine['winner'] else 'L' if other['winner'] else 'D'})
    found.sort(key=lambda r: r['when'], reverse=True)
    return found[:most]


def stamp_seconds(stamp):
    """ESPN's '2026-12-12T15:00Z' as epoch seconds, or 0."""
    try:
        import calendar
        day, _, clock = (stamp or '').rstrip('Z').partition('T')
        parts = [int(p) for p in day.split('-')] + [int(p) for p in (clock or '0:0').split(':')[:2]]
        return calendar.timegm(tuple(parts) + (0, 0, 0, 0))
    except (ValueError, OverflowError, TypeError):
        return 0


def day_text(stamp):
    """ESPN's '2026-12-12T15:00Z' as 'Sat 12 Dec', in local time."""
    seconds = stamp_seconds(stamp)
    if not seconds:
        return ''
    local = time.localtime(seconds)
    return time.strftime('%a ', local) + str(local.tm_mday) + time.strftime(' %b', local)


def competition_name(league):
    """ESPN's league's short name, without its country ("English FA Cup")."""
    name = league.get('shortName') or league.get('name') or ''
    return name[len('English '):] if name.startswith('English ') else name


def unplayed(schedule):
    """A team's schedule's matches still to play (ESPN's fixture=true):
    [{'id', 'when', 'competition', 'venue', 'home', 'away'}], a side {'id',
    'name' (short), 'words', 'badge', 'big_badge'}."""
    found = []
    for event in (schedule or {}).get('events') or []:
        try:
            competition = event['competitions'][0]
            if ((competition.get('status') or {}).get('type') or {}).get('completed'):
                continue
            sides = {c.get('homeAway'): c for c in competition['competitors']}
            home, away = sides['home'], sides['away']
        except (KeyError, IndexError, TypeError):
            continue
        found.append({'id': str(event.get('id') or ''), 'when': event.get('date') or '',
                      'competition': competition_name(event.get('league') or {}),
                      'venue': (competition.get('venue') or {}).get('fullName') or '',
                      'home': fixture_side(home), 'away': fixture_side(away)})
    return found


def fixture_side(side):
    team = side.get('team') or {}
    url = ((team.get('logos') or [{}])[0]).get('href')
    return {'id': str(team.get('id') or ''), 'name': short_name(team), 'words': sorted(team_words(team)),
            'badge': logo(url), 'big_badge': logo(url, BIG_LOGO)}


def fixtures(store, teams, now, most=FIXTURES):
    """The teams' next matches, soonest first, each with start (seconds); one
    on now stays until it's over."""
    found, seen = [], set()
    for team in teams:
        for match in store.answer('fixtures.%s' % team['id'], FIXTURES_TTL,
                                  API + 'site/v2/sports/soccer/all/teams/%s/schedule' % team['id'], unplayed,
                                  fixture='true') or []:
            start = stamp_seconds(match['when'])
            if not start or match['id'] in seen or start < now - MATCH_LENGTH:
                continue
            seen.add(match['id'])
            found.append(dict(match, start=start))
    found.sort(key=lambda m: m['start'])
    return found[:most]


def showing(fixture, shows):
    """The guide's live showing of a fixture among shows ([{'title', 'start',
    'channels'...}]): both sides named, starting near kick-off; else None."""
    for show in shows:
        said = words(show['title'])
        if said & set(fixture['home']['words']) and said & set(fixture['away']['words']) \
                and -BEFORE_KICK_OFF <= show['start'] - fixture['start'] <= AFTER_KICK_OFF:
            return show
    return None


def standings(answer):
    """ESPN's league table: {'name', 'rows': [{'id', 'rank', 'name', 'badge',
    'played', 'gd', 'points'}]}, top first."""
    try:
        entries = (answer or {})['children'][0]['standings']['entries']
    except (KeyError, IndexError, TypeError):
        return {'name': '', 'rows': []}
    def stat(entry, name):
        return next((s.get('displayValue') or '' for s in entry.get('stats') or [] if s.get('name') == name), '')
    rows = []
    for entry in entries:
        team = entry.get('team') or {}
        rows.append({'id': str(team.get('id') or ''), 'rank': stat(entry, 'rank'), 'name': short_name(team),
                     'badge': badge(team), 'played': stat(entry, 'gamesPlayed'),
                     'gd': stat(entry, 'pointDifferential'), 'points': stat(entry, 'points')})
    rows.sort(key=lambda r: int(r['rank']) if r['rank'].isdigit() else 99)
    return {'name': answer.get('abbreviation') or answer.get('name') or '', 'rows': rows[:TABLE]}


def table(store, league, marked=()):
    """(league's name, its table's rows) for the Table tab: rank, badge,
    team, played, goal difference, points, and mine for the marked teams'."""
    found = store.answer('table.%s' % league, TABLE_TTL, API + 'v2/sports/soccer/%s/standings' % league,
                         standings) or {}
    return found.get('name') or '', [dict(row, mine='1' if row['id'] in marked else '')
                                     for row in found.get('rows') or []]


def sporty(group, title):
    """Whether a channel's programme is sport: its group's (Sky Sports, Match
    day; never News), or a fixture's title on another channel."""
    from . import tvrows
    lowered = (group or '').lower()
    if 'news' in lowered:
        return False
    return 'sport' in lowered or group == tvrows.MATCH_DAY or bool(tvrows.FIXTURE.search(title or ''))


def title_key(title):
    return re.sub(r'[^a-z0-9]', '', (title or '').lower())


def live_cards(found, playing, groups, scores, now, soon_too=True):
    """On TV's values for what's on: live sport on now (with its score and
    clock when ESPN knows the match) and, with soon_too (when the guide
    couldn't be read), starting within AHEAD; one card a match (its first
    channel by number), the playing channel's left out."""
    from . import channels, tvrows
    on, soon, seen = [], [], set()
    for channel in sorted(found, key=lambda c: (c.get('channelnumber') or 10 ** 6, c.get('label') or '')):
        if channel.get('hidden') or channel.get('channelid') == playing:
            continue
        name = channel.get('label') or ''
        for which, programme in (('now', channel.get('broadcastnow') or {}), ('next', channel.get('broadcastnext') or {})):
            title = tvrows.clean(tvrows.without_marks(programme.get('title') or ''))
            if not title or not programme.get('starttime') or not channels.is_live(programme.get('genre')) \
                    or not sporty(groups.get(name), title):
                continue
            start = channels.utc_seconds(programme['starttime'])
            stop = channels.utc_seconds(programme['endtime']) if programme.get('endtime') else start
            if which == 'next' and (not soon_too or start - now > AHEAD):
                continue
            key = title_key(title)
            if key in seen:
                continue
            seen.add(key)
            # The programme's picture (the guide's), else the skin shows the logo.
            card = {'title': title, 'channel': name, 'logo': channel.get('icon') or '',
                    'picture': programme.get('thumbnail') or '',
                    'play': watch_url([str(channel['channelid'])]), 'start': start, 'reminded': ''}
            if which == 'now':
                event = event_for(title, scores)
                card.update(tag='LIVE', progress=str(int(programme.get('progresspercentage') or 0)),
                            score=event['score'] if event else '', clock=event['clock'] if event else '',
                            sub='%s  ·  %d min left' % (name, max(0, (stop - now) // 60)))
                on.append(card)
            else:
                card.update(tag='UPCOMING', progress='', score='', clock='',
                            sub='Starts %s  ·  %s' % (time.strftime('%H:%M', time.localtime(start)), name))
                soon.append(card)
            break  # what's on now; what's next only when nothing live is on
    on.sort(key=lambda c: c['start'])
    soon.sort(key=lambda c: c['start'])
    return (on + soon)[:LIVE]


PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
PAGE = 1186  # the Sports page: the hub full screen (the TV page's Sports button)


def centre_url(event_id, card=''):
    from .matchcentre import centre_url as url
    return url(event_id, card)


def watch_url(ids):
    """Play a match: its channel, or a choice of its channels (tvrows.watch)."""
    if len(ids) == 1:
        return '%s?mode=play_channel&id=%s' % (PLUGIN, ids[0])
    return '%s?mode=tv_watch&ids=%s' % (PLUGIN, ','.join(ids))


def remind_url(start, ids, title):
    """Set or remove a match's reminder (the TV page's: plugin.tv_remind)."""
    from urllib.parse import quote
    return '%s?mode=tv_remind&start=%d&ids=%s&title=%s' % (PLUGIN, start, ','.join(ids), quote(title))


def when_text(start, now):
    """'Today 19:45', 'Tomorrow 20:00', 'Tue 15 Dec 19:30' (the TV page's)."""
    import datetime
    from . import tvrows
    utc = datetime.timezone.utc
    return tvrows.when(datetime.datetime.fromtimestamp(start, utc), datetime.datetime.fromtimestamp(now, utc))


def guide_sport(now, groups, names, guide):
    """The guide's live matches starting within ONTV_AHEAD (its live mark: not
    the night's repeats; MATCH_TITLE's): [{'title', 'start', 'stop', 'channels' (names, the
    best feed first), 'picture'}], soonest first. names: the playlist's
    (tvrows.playlist_names); guide: where IPTV Simple reads it."""
    import datetime
    from . import tvrows
    moment = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    entries = tvrows.programmes(tvrows.read(guide), names, moment)
    out = []
    for match in tvrows.upcoming_matches(entries, moment, groups, datetime.timedelta(seconds=ONTV_AHEAD)):
        title = tvrows.without_marks(match['title'])
        if not match['channels'] or not MATCH_TITLE.search(title) or not sporty(groups.get(match['channels'][0]), title):
            continue
        out.append({'title': title, 'start': int(match['start'].timestamp()), 'stop': int(match['stop'].timestamp()),
                    'channels': match['channels'], 'picture': match.get('icon') or ''})
    return out


def upcoming_cards(shows, by_name, reminded, now, skip=()):
    """On TV's cards after what's on: the guide's live sport to come (shows,
    guide_sport's), skip's titles (title_key) left out; OK sets or removes
    its reminder."""
    from . import tvrows
    cards = []
    for show in shows:
        names = [n for n in show['channels'] if n in by_name]
        if show['start'] <= now or not names or title_key(show['title']) in skip:
            continue
        ids = [str(by_name[n]['channelid']) for n in names]
        reminder = tvrows.reminded_near(show['start'], reminded)
        cards.append({'title': show['title'], 'channel': names[0], 'logo': by_name[names[0]].get('icon') or '',
                      'sub': '%s  ·  %s%s' % (when_text(show['start'], now), names[0],
                                              '  ·  reminder set' if reminder else ''),
                      'picture': show.get('picture') or '', 'tag': 'UPCOMING', 'progress': '', 'score': '',
                      'clock': '', 'start': show['start'], 'reminded': '1' if reminder else '',
                      'play': remind_url(show['start'], ids, show['title'])})
    return cards


def fixture_cards(found, shows, by_name, reminded, now):
    """Fixtures' values (found: fixtures()'s): when, the sides and badges,
    the channel once the guide lists the match (shows: what's on and
    guide_sport's); OK watches it while it's on, else sets or removes its
    reminder (by kick-off: the guide's card for it shares it)."""
    from . import tvrows
    cards = []
    for fixture in found:
        show = showing(fixture, shows) or {}
        names = [n for n in show.get('channels') or [] if n in by_name]
        ids = [str(by_name[n]['channelid']) for n in names]
        title = '%s v %s' % (fixture['home']['name'], fixture['away']['name'])
        on = fixture['start'] <= now and bool(ids)
        reminder = tvrows.reminded_near(fixture['start'], reminded)
        cards.append({
            'title': title, 'start': fixture['start'], 'date': day_text(fixture['when']),
            'time': time.strftime('%H:%M', time.localtime(fixture['start'])),
            'competition': fixture['competition'], 'venue': fixture['venue'], 'channel': names[0] if names else '',
            'home': fixture['home']['name'], 'away': fixture['away']['name'],
            'home_badge': fixture['home']['badge'], 'away_badge': fixture['away']['badge'],
            'home_big': fixture['home']['big_badge'], 'away_big': fixture['away']['big_badge'],
            'line': '  ·  '.join(p for p in (day_text(fixture['when']), fixture['competition'],
                                             names[0] if names else '') if p),
            'reminded': '1' if reminder and not on else '', 'live': '1' if on else '',
            'watch': watch_url(ids) if on else '', 'remind': remind_url(fixture['start'], ids, title),
            'play': watch_url(ids) if on else remind_url(fixture['start'], ids, title),
            'centre': centre_url(fixture.get('id'), 'fx.%d' % (len(cards) + 1))})
    return cards


def countdown(start, now):
    """How soon a match is: 'On now', 'In 40 minutes', 'In 3 hours',
    'Today', 'Tomorrow', 'In 5 days'."""
    import datetime
    if start <= now:
        return 'On now'
    minutes = (start - now) // 60
    if minutes < 60:
        return 'In %d minute%s' % (minutes, '' if minutes == 1 else 's')
    days = (datetime.date.fromtimestamp(start) - datetime.date.fromtimestamp(now)).days
    if days == 0:
        hours = minutes // 60
        return 'In %d hour%s' % (hours, '' if hours == 1 else 's') if hours < 6 else 'Today'
    return 'Tomorrow' if days == 1 else 'In %d days' % days


def next_match(card, now):
    """The full hub's next match (the first fixture's card), or nothing."""
    if not card:
        return {'next.%s' % k: '' for k in NEXT_FIELDS}
    local = time.localtime(card['start'])
    return {'next.title': card['title'], 'next.home': card['home'], 'next.away': card['away'],
            'next.home_badge': card['home_big'], 'next.away_badge': card['away_big'],
            'next.competition': card['competition'],
            'next.when': '%s%d%s' % (time.strftime('%A ', local), local.tm_mday, time.strftime(' %B  ·  %H:%M', local)),
            'next.facts': '  ·  '.join(p for p in (card['venue'], countdown(card['start'], now)) if p),
            'next.channel': ('On %s' % card['channel']) if card['channel'] else "Its channel shows once it's in the guide",
            'next.reminded': card['reminded'], 'next.live': card['live'], 'next.watch': card['watch'],
            'next.remind': card['remind'], 'next.centre': card.get('centre', '')}


NEXT_FIELDS = ('title', 'home', 'away', 'home_badge', 'away_badge', 'competition', 'when', 'facts', 'channel',
               'reminded', 'live', 'watch', 'remind', 'centre')


def playing_header(title, start, stop, scores):
    """The header's line under the playing match: ESPN's clock, else its times."""
    event = event_for(title, scores)
    if event and event['clock']:
        return event['clock']
    if start and stop:
        return '%s – %s' % (time.strftime('%H:%M', time.localtime(start)), time.strftime('%H:%M', time.localtime(stop)))
    return ''


# A club's YouTube channel, whose playlists include each season's "2026/27
# Match Highlights" (every match, extended ones too).
CLUB_YOUTUBE = {'newcastle united': '@NUFC'}
YOUTUBE = 'https://www.youtube.com'
PLAYLIST_TTL, CLIPS_TTL = 7 * 86400, 3600
SEASON_HIGHLIGHTS = re.compile(r'^\d{4}/\d{2} Match Highlights$')


def fetch_text(url):
    import requests
    try:
        response = requests.get(url, timeout=8, headers={'User-Agent': 'Mozilla/5.0', 'Cookie': 'CONSENT=YES+1'})
        response.raise_for_status()
        return response.text
    except requests.RequestException:
        return None


def season_playlist(page):
    """The newest season's Match Highlights playlist on a channel's
    Playlists page (each playlist's title comes just before its id)."""
    found = [(m.start(), 'title', m.group(1)) for m in re.finditer(r'"title":\{"content":"([^"]+)"', page or '')]
    found += [(m.start(), 'id', m.group(1)) for m in re.finditer(r'"contentId":"(PL[A-Za-z0-9_-]+)"', page or '')]
    title = None
    for _, kind, value in sorted(found):
        if kind == 'title' and value not in ('Add to queue', 'Share'):
            title = value
        elif kind == 'id' and title:
            if SEASON_HIGHLIGHTS.match(title):
                return value
            title = None
    return None


CLUB_SHORT = {'manchester united': 'Man Utd', 'manchester city': 'Man City', 'brighton & hove albion': 'Brighton',
              'tottenham hotspur': 'Spurs', 'wolverhampton wanderers': 'Wolves', 'nottingham forest': "Nott'm Forest",
              'west ham united': 'West Ham', 'sheffield united': 'Sheffield Utd'}
SCORELINE = re.compile(r'^(.+?) (\d+) (.+?) (\d+)$')


def club_short(name):
    return CLUB_SHORT.get(name.lower()) or re.sub(r' (United|Town|City|Albion|Hotspur|Rovers|Athletic|FC)$', '', name)


def scoreline(title):
    """"Ipswich Town 0 Newcastle United 3" as "Ipswich 0–3 Newcastle"."""
    match = SCORELINE.match(title)
    if not match:
        return title
    return '%s %s–%s %s' % (club_short(match.group(1)), match.group(2), match.group(4), club_short(match.group(3)))


def youtube_clips(feed, now):
    """A playlist feed's videos, latest first: "Ipswich Town 0 Newcastle
    United 3 | Premier League Highlights" as "Ipswich 0–3 Newcastle" and
    "Highlights  ·  YouTube  ·  12 Dec" (extended ones say so)."""
    from html import unescape
    clips = []
    for entry in re.findall(r'<entry>(.*?)</entry>', feed or '', re.S):
        video = re.search(r'<yt:videoId>([^<]+)<', entry)
        title = re.search(r'<title>([^<]*)</title>', entry)
        published = re.search(r'<published>([^<]+)<', entry)
        if not (video and title):
            continue
        name, _, kind = unescape(title.group(1)).partition(' | ')
        seconds = stamp_seconds(published.group(1)) if published else 0
        sub = ['Extended highlights' if kind.startswith('EXTENDED') else 'Highlights', 'YouTube']
        if seconds:
            sub.append(day_label(seconds, now))
        clips.append({'title': scoreline(name.strip()), 'sub': '  ·  '.join(sub), 'at': seconds,
                      'picture': 'https://i.ytimg.com/vi/%s/maxresdefault.jpg' % video.group(1),
                      'play': 'plugin://plugin.video.kodiconnectforsilo/?mode=youtube&id=%s' % video.group(1),
                      'percent': ''})
    clips.sort(key=lambda c: c['at'], reverse=True)
    return clips


def day_label(seconds, now):
    days = (time.localtime(now).tm_yday - time.localtime(seconds).tm_yday) % 366
    if days == 0:
        return 'Today'
    if days == 1:
        return 'Yesterday'
    local = time.localtime(seconds)
    return '%d %s' % (local.tm_mday, time.strftime('%b', local))


def club_highlights(store, teams, now):
    """My teams' clubs' YouTube highlights (those in CLUB_YOUTUBE)."""
    clips = []
    for name in teams:
        handle = CLUB_YOUTUBE.get((name or '').lower())
        if not handle:
            continue
        playlist = store.made('youtube.playlist.' + handle, PLAYLIST_TTL,
                              lambda: season_playlist(fetch_text('%s/%s/playlists' % (YOUTUBE, handle))))
        if playlist:
            clips += store.made('youtube.highlights.' + playlist, CLIPS_TTL, lambda: (lambda feed: youtube_clips(
                feed, now) if feed else None)(fetch_text('%s/feeds/videos.xml?playlist_id=%s' % (YOUTUBE, playlist)))) or []
    return clips


def mine(clips, teams):
    """Only my teams' clips (a word of a team's name in the title)."""
    wanted = set().union(*(words(t) for t in teams)) if teams else set()
    return [c for c in clips if wanted & words(c.get('title'))]


SQUAD_TTL, NEWS_TTL = 7 * 86400, 3600


def squad(answer):
    """A team's players' surnames, from ESPN's roster."""
    return sorted({(a.get('lastName') or (a.get('displayName') or '').split(' ')[-1]).strip()
                   for a in (answer or {}).get('athletes') or []} - {''})


def news_photos(answer):
    """ESPN's news stories' header photos, latest first: what the photo
    shows (its caption, alt text and name) and its address."""
    photos = []
    for article in (answer or {}).get('articles') or []:
        image = next((i for i in article.get('images') or [] if i.get('type') == 'header' and i.get('url')), None)
        if image and (image.get('width') or 0) >= 1000:
            photos.append({'about': ' '.join(image.get(k) or '' for k in ('caption', 'alt', 'name')),
                           'url': image['url']})
    return photos


def backdrop_photo(photos, surnames):
    """The latest photo of one of the team's players (stories about a team
    often show the other side's)."""
    names = [n for n in surnames if len(n) >= 3]
    for photo in photos:
        if any(re.search(r'\b%s\b' % re.escape(n), photo['about'], re.I) for n in names):
            return photo['url']
    return ''


def backdrop(store, known):
    """The Sports page's backdrop: my first team's latest player photo from
    ESPN's news for it, or '' (the skin's stripes)."""
    for team in known:
        if not team.get('league'):
            continue
        surnames = store.answer('squad.%s' % team['id'], SQUAD_TTL,
                                API + 'site/v2/sports/soccer/%s/teams/%s/roster' % (team['league'], team['id']), squad)
        photos = store.answer('news.%s' % team['id'], NEWS_TTL,
                              API + 'site/v2/sports/soccer/%s/news' % team['league'], news_photos,
                              team=team['id'], limit=25)
        found = backdrop_photo(photos or [], surnames or [])
        if found:
            return found
    return ''


def highlights():
    """The TV page's iPlayer highlights (the service publishes them as its
    'iplayer_league' row: silo.tv.R.N.*)."""
    from . import tvrows
    row = [key for key, _ in tvrows.ROWS].index('iplayer_league') + 1
    import xbmcgui
    home = xbmcgui.Window(10000)
    found = []
    for n in range(1, HIGHLIGHTS + 1):
        prop = 'silo.tv.%d.%d.' % (row, n)
        title = home.getProperty(prop + 'card.title')
        if not title:
            break
        found.append({'title': title, 'sub': home.getProperty(prop + 'card.sub'),
                      'picture': home.getProperty(prop + 'art.landscape'), 'play': home.getProperty(prop + 'tv.play'),
                      'percent': home.getProperty(prop + 'percent')})
    return found


LIVE_FIELDS = ('title', 'sub', 'channel', 'logo', 'picture', 'tag', 'progress', 'score', 'clock', 'reminded', 'play')
FIXTURE_FIELDS = ('title', 'date', 'time', 'competition', 'home', 'away', 'home_badge', 'away_badge', 'line',
                  'reminded', 'live', 'play', 'centre', 'start')
RESULT_FIELDS = ('date', 'competition', 'line', 'home', 'away', 'home_badge', 'away_badge', 'score', 'outcome',
                 'centre')
TABLE_FIELDS = ('rank', 'name', 'badge', 'played', 'gd', 'points', 'mine')
HIGHLIGHT_FIELDS = ('title', 'sub', 'picture', 'play', 'percent')


def values(header, live, done, league, rows, clips, coming=(), upcoming=None, photo=''):
    """Every silokodi.hub.* value: each list's places, empty past its cards;
    upcoming: the next match's (next_match())."""
    out = dict(header)
    out.update(upcoming or next_match(None, 0))
    for name, cards, fields, most in (('live', live, LIVE_FIELDS, LIVE), ('fx', coming, FIXTURE_FIELDS, FIXTURES),
                                      ('result', done, RESULT_FIELDS, RESULTS),
                                      ('table', rows, TABLE_FIELDS, TABLE), ('hl', clips, HIGHLIGHT_FIELDS, HIGHLIGHTS)):
        for n in range(1, most + 1):
            card = cards[n - 1] if n <= len(cards) else {}
            for field in fields:
                out['%s.%d.%s' % (name, n, field)] = str(card.get(field, ''))
        out['%s.count' % name] = str(min(len(cards), most))
    out['table.name'] = league
    out['backdrop'] = photo
    # Where the Table tab opens: the viewer's team's row, else the top.
    out['table.mine'] = str(next((n for n, r in enumerate(rows[:TABLE]) if r.get('mine')), 0))
    return out


def gather(online=True):
    """The panel's values (values()), from Kodi's guide, the playlist's
    groups and ESPN (kept answers only, offline)."""
    import os
    import xbmc
    from . import channels, plugin, tvrows
    now = int(time.time())
    store = Store(os.path.join(kodi.profile_dir(), CACHE), now, online=online)
    teams = tvrows.team_names(kodi.setting('tv_teams'))
    scores = scoreboard_events(store)
    # The match playing.
    title = tvrows.clean(tvrows.without_marks(xbmc.getInfoLabel('VideoPlayer.Title')))
    playing = plugin.playing_channel()
    found = plugin.tv_channels(plugin.CHANNEL_FIELDS + ['broadcastnext'])
    on = next(((c.get('broadcastnow') or {}) for c in found if c.get('channelid') == playing), {})
    start = channels.utc_seconds(on['starttime']) if on.get('starttime') else 0
    stop = channels.utc_seconds(on['endtime']) if on.get('endtime') else 0
    header = {'title': title, 'channel': xbmc.getInfoLabel('VideoPlayer.ChannelName'),
              'clock': playing_header(title, start, stop, scores)}
    groups, text = {}, ''
    playlist, guide = tvrows.sources(kodi.addon_data_dir())
    if playlist:
        try:
            text = tvrows.read(playlist, timeout=5).decode('utf-8', 'replace')
            groups = tvrows.all_groups(text)
        except Exception as error:  # On TV: fixtures' titles only, then
            kodi.log_warning('Sports Hub: playlist: %s' % error)

    def read_guide():
        try:
            return guide_sport(now, groups, tvrows.playlist_names(text), guide) if text and guide else None
        except Exception as error:  # what's on now only, then
            kodi.log_warning('Sports Hub: guide: %s' % error)
            return None
    shows = store.made('guide', GUIDE_TTL, read_guide)
    live = live_cards(found, playing, groups, scores, now, soon_too=shows is None)
    by_name = {c.get('label'): c for c in found if not c.get('hidden') and c.get('label')}
    reminded = list(tvrows.load_reminders())
    on_now = [{'title': c['title'], 'start': c['start'], 'channels': [c['channel']]} for c in live
              if c.get('tag') == 'LIVE']
    live += upcoming_cards(shows or [], by_name, reminded, now, {title_key(c['title']) for c in live})
    live.sort(key=lambda c: (c.get('tag') != 'LIVE', c['start']))
    known = [t for t in (store.team(name) for name in teams) if t]
    coming = fixture_cards(fixtures(store, known, now), on_now + (shows or []), by_name, reminded, now)
    done = results(store, known)
    league = next((t['league'] for t in known if t.get('league')), '')
    league_name, rows = table(store, league, [t['id'] for t in known]) if league else ('', [])
    try:
        clips = mine(highlights(), teams)
    except Exception as error:  # the tab says there are none
        kodi.log_warning('Sports Hub: highlights: %s' % error)
        clips = []
    try:
        clips = (clips + club_highlights(store, teams, now))[:HIGHLIGHTS]
    except Exception as error:  # iPlayer's only
        kodi.log_warning('Sports Hub: YouTube highlights: %s' % error)
    try:
        photo = backdrop(store, known)
    except Exception as error:  # the skin's stripes
        kodi.log_warning('Sports Hub: backdrop: %s' % error)
        photo = ''
    store.keep()
    return values(header, live[:LIVE], done, league_name, rows, clips, coming, next_match(coming[0] if coming else None, now),
                  photo)


def publish(online=True):
    """Gather and set the panel's values, only those that changed."""
    started = time.time()
    try:
        found = gather(online)
    except Exception as error:  # the panel keeps what it had
        kodi.log_warning('Sports Hub: %s' % error)
        return
    changed = 0
    for key, value in found.items():
        if kodi.get_property('hub.' + key) != value:
            kodi.set_property('hub.' + key, value)
            changed += 1
    kodi.log('Sports Hub: on TV %s, fixtures %s, results %s, table %s, highlights %s (%d values changed%s) in %.1f s' % (
        found['live.count'], found['fx.count'], found['result.count'], found['table.count'], found['hl.count'], changed,
        '' if online else ', kept only', time.time() - started))


def open_hub(full=False):
    """The hub: what's kept at once, then ESPN's latest. full: the TV page's
    Sports button's, the Sports page (PAGE: the next match, the tabs and a
    row of cards; the skin's)."""
    import xbmc
    publish(online=False)
    xbmc.executebuiltin('ActivateWindow(%d)' % (PAGE if full else WINDOW))
    publish()
