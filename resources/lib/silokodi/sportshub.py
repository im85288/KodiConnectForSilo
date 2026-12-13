# -*- coding: utf-8 -*-
"""Skyline's Sports Hub (window 1184, as Sky Stream's): a panel beside a
match, opened from Live TV's overlay, with four tabs:

- Live now: the guide's live sport on now and starting soon, the one playing
  left out, with ESPN's score and clock for a football match it knows; OK
  watches it.
- Results: the viewer's teams' last matches (the add-on's TV teams setting),
  newest first; the score stays hidden until OK on it (the skin's).
- Table: the league of the viewer's first team that has one, theirs marked.
- Highlights: the TV page's BBC iPlayer highlights (the service's).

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
TABLE_TTL = 3600
TEAM_TTL = 30 * 86400
MISS_TTL = 86400
PAUSE = 300  # a failed call: no more for this long
REFRESH = 30  # the service's, while the panel is open
LIVE, RESULTS, TABLE, HIGHLIGHTS = 10, 6, 24, 8  # Skyline's lists hold as many
AHEAD = 3 * 3600  # live sport starting this soon is in Live now too
LOGO_SIZE = 96
# Not a team's own: "Leeds United" isn't "Newcastle United".
TEAM_COMMON = {'united', 'city', 'town', 'county', 'athletic', 'rovers', 'albion', 'wanderers', 'hotspur',
               'real', 'sporting', 'club', 'football', 'national', 'team', 'women', 'hove', 'and'}
# ESPN's other teams of a name: women's, youth and reserve sides.
NOT_FIRST_TEAM = re.compile(r'(\.w\.|wworld|women|\.u\d\d|u\d\d|youth|reserve)', re.I)
SPACE = ' '  # between a score's numbers and its dash (en space reads well on TV)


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


def logo(url):
    """A team's badge, small (ESPN's are 500 px)."""
    match = re.match(r'https?://a\.espncdn\.com(/i/teamlogos/.+)$', url or '')
    if not match:
        return url or ''
    return 'https://a.espncdn.com/combiner/i?img=%s&h=%d&w=%d' % (match.group(1), LOGO_SIZE, LOGO_SIZE)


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
                          'home': home['name'], 'away': away['name'], 'home_badge': home['badge'],
                          'away_badge': away['badge'], 'score': score_text(home['goals'], away['goals']),
                          'outcome': 'W' if mine['winner'] else 'L' if other['winner'] else 'D'})
    found.sort(key=lambda r: r['when'], reverse=True)
    return found[:most]


def day_text(stamp):
    """ESPN's '2026-12-12T15:00Z' as 'Sat 12 Dec', in local time."""
    try:
        import calendar
        day, _, clock = stamp.rstrip('Z').partition('T')
        parts = [int(p) for p in day.split('-')] + [int(p) for p in (clock or '0:0').split(':')[:2]]
        local = time.localtime(calendar.timegm(tuple(parts) + (0, 0, 0, 0)))
        return time.strftime('%a ', local) + str(local.tm_mday) + time.strftime(' %b', local)
    except (ValueError, OverflowError):
        return ''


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


def live_cards(found, playing, groups, scores, now):
    """Live now's values: live sport on now (with its score and clock when
    ESPN knows the match) and starting within AHEAD, one card a match (its
    first channel by number), the playing channel's left out."""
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
            if which == 'next' and start - now > AHEAD:
                continue
            key = re.sub(r'[^a-z0-9]', '', title.lower())
            if key in seen:
                continue
            seen.add(key)
            # The programme's picture (the guide's), else the skin shows the logo.
            card = {'title': title, 'channel': name, 'logo': channel.get('icon') or '',
                    'picture': programme.get('thumbnail') or '',
                    'play': 'plugin://plugin.video.kodiconnectforsilo/?mode=play_channel&id=%d' % channel['channelid'],
                    'start': start}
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


def playing_header(title, start, stop, scores):
    """The header's line under the playing match: ESPN's clock, else its times."""
    event = event_for(title, scores)
    if event and event['clock']:
        return event['clock']
    if start and stop:
        return '%s – %s' % (time.strftime('%H:%M', time.localtime(start)), time.strftime('%H:%M', time.localtime(stop)))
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


LIVE_FIELDS = ('title', 'sub', 'channel', 'logo', 'picture', 'tag', 'progress', 'score', 'clock', 'play')
RESULT_FIELDS = ('date', 'competition', 'home', 'away', 'home_badge', 'away_badge', 'score', 'outcome')
TABLE_FIELDS = ('rank', 'name', 'badge', 'played', 'gd', 'points', 'mine')
HIGHLIGHT_FIELDS = ('title', 'sub', 'picture', 'play', 'percent')


def values(header, live, done, league, rows, clips):
    """Every silokodi.hub.* value: each list's places, empty past its cards."""
    out = dict(header)
    for name, cards, fields, most in (('live', live, LIVE_FIELDS, LIVE), ('result', done, RESULT_FIELDS, RESULTS),
                                      ('table', rows, TABLE_FIELDS, TABLE), ('hl', clips, HIGHLIGHT_FIELDS, HIGHLIGHTS)):
        for n in range(1, most + 1):
            card = cards[n - 1] if n <= len(cards) else {}
            for field in fields:
                out['%s.%d.%s' % (name, n, field)] = str(card.get(field, ''))
        out['%s.count' % name] = str(min(len(cards), most))
    out['table.name'] = league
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
    groups = {}
    playlist, _ = tvrows.sources(kodi.addon_data_dir())
    if playlist:
        try:
            groups = tvrows.all_groups(tvrows.read(playlist, timeout=5).decode('utf-8', 'replace'))
        except Exception as error:  # Live now: fixtures' titles only, then
            kodi.log_warning('Sports Hub: playlist: %s' % error)
    live = live_cards(found, playing, groups, scores, now)
    known = [t for t in (store.team(name) for name in teams) if t]
    done = results(store, known)
    league = next((t['league'] for t in known if t.get('league')), '')
    league_name, rows = table(store, league, [t['id'] for t in known]) if league else ('', [])
    try:
        clips = highlights()
    except Exception as error:  # the tab says there are none
        kodi.log_warning('Sports Hub: highlights: %s' % error)
        clips = []
    store.keep()
    return values(header, live, done, league_name, rows, clips)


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
    kodi.log('Sports Hub: live %s, results %s, table %s, highlights %s (%d values changed%s) in %.1f s' % (
        found['live.count'], found['result.count'], found['table.count'], found['hl.count'], changed,
        '' if online else ', kept only', time.time() - started))


def open_hub():
    """The hub: what's kept at once, then ESPN's latest."""
    import xbmc
    publish(online=False)
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)
    publish()
