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
  newest first, with their scores.
- Table: the league of the viewer's first team that has one, theirs marked.
- Highlights: my teams' only: the TV page's BBC iPlayer highlights (the
  service's) and the club's own YouTube highlights (club_highlights).

ESPN's public site API (no key) gives the scores, results and tables. Its
answers are kept in the profile (CACHE) for the TTLs below, so the panel
opens with what was known and catches up after. open_hub() publishes the
panel's values (silokodi.hub.*) and opens it; the service republishes them
every REFRESH seconds while it's open (publish)."""
import json
import re
import threading
import time

from . import dates, fileio, kodi, mapping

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
# Skyline's lists hold as many. Results: the whole season (ESPN's team schedule is
# this season's), so a kept match's highlights open from its match centre.
LIVE, FIXTURES, RESULTS, TABLE, HIGHLIGHTS = 16, 8, 60, 24, 8
FRIENDLIES = ('club.friendly', 'fifa.friendly')  # ESPN's leagues for friendlies: not in Results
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
# A title ESPN's scoreboard (football's) could score: MATCH_TITLE's but the US "at"
# ("Live at Five" isn't a match).
SCORED_TITLE = re.compile(r'\s(v\.?|vs\.?|@)\s', re.I)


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
        ESPN's answers are 100s of KB), asked again after ttl (seconds, or
        ttl(the kept value) for one that depends on it); the kept one while
        ESPN fails, or None."""
        kept = self.data.setdefault('answers', {}).get(key)
        if kept and 'value' not in kept:  # kept by an earlier version: asked again
            kept = None
        if callable(ttl):
            ttl = ttl(kept.get('value') if kept else None)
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

    def made(self, key, ttl, make, miss_ttl=None):
        """make()'s value (not ESPN's), kept as key and made again after ttl
        (miss_ttl, when given, for an empty one: nothing found); the kept one
        offline, or while make gives None (it failed), when it isn't made
        again for PAUSE: each pass, 30 s apart, made it again. The pause is
        the key's own, not paused_until: the guide's make fails without a
        call to anyone (no guide set), and ESPN isn't to blame for YouTube."""
        kept = self.data.setdefault('answers', {}).get(key)
        if kept and 'value' in kept:
            keep_for = miss_ttl if miss_ttl is not None and not kept['value'] else ttl
            if self.now - kept.get('at', 0) < keep_for or not self.online:
                return kept['value']
        if not self.online:
            return None
        if kept and self.now < kept.get('failed', 0) + PAUSE:
            return kept.get('value')
        value = make()
        if value is None:
            self.data['answers'][key] = dict(kept or {}, failed=self.now)
            self.changed = True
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


# How guides shorten teams' names ("Sheff Utd v Man City").
SHORTENED = ((r'\bman (?=utd\b|united\b|city\b)', 'manchester '), (r'\butd\b', 'united'), (r'\bsheff\b', 'sheffield'),
             (r'\bwed\b', 'wednesday'), (r"\bnott'?m\b", 'nottingham'), (r"\bp'?boro\b", 'peterborough'),
             (r'\bboro\b', 'middlesbrough'), (r'\bspurs\b', 'tottenham hotspur'), (r'\bwolves\b', 'wolverhampton'),
             (r'\bhearts\b', 'heart of midlothian'))


def spelled(name):
    """A name in lower case, its teams' in full: "Leeds Utd" is "leeds united"."""
    name = (name or '').lower()
    for short, full in SHORTENED:
        name = re.sub(short, full, name)
    return name


def words(name):
    return {w for w in re.findall(r'[a-z]{4,}', spelled(name)) if w not in TEAM_COMMON}


def team_words(team):
    """A team's distinctive words in all its names ("Wolverhampton Wanderers",
    "Wolves")."""
    return set().union(*(words(team.get(key)) for key in ('displayName', 'shortDisplayName', 'name', 'location')))


def score_text(home, away):
    return '%s%s–%s%s' % (home, SPACE, SPACE, away)


def events(scoreboard):
    """ESPN's scoreboard as [{'home', 'away', 'home_short', 'away_short',
    'home_words', 'away_words', 'state' (pre, in or post), 'score', 'clock'}]."""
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
                      'home_short': home['team'].get('shortDisplayName') or '',
                      'away_short': away['team'].get('shortDisplayName') or '',
                      'home_words': sorted(team_words(home['team'])), 'away_words': sorted(team_words(away['team'])),
                      'state': state, 'clock': clock if state != 'pre' else '',
                      'score': score_text(goals(home) or '0', goals(away) or '0') if state != 'pre' else ''})
    return found


def event_for(title, found):
    """The scoreboard's event a programme's title is ("Newcastle United v
    Chelsea"): both its teams' words in the title; None if none or not sure.
    A title that can't be a match's (SCORED_TITLE) never looks at found: a
    Scores asks ESPN only then."""
    if not SCORED_TITLE.search(title or ''):
        return None
    said = words(title)
    matches = [e for e in found if said & set(e['home_words']) and said & set(e['away_words'])]
    return matches[0] if len(matches) == 1 else None


def scoreboard_events(store):
    return store.answer('scores', SCORES_TTL, API + 'site/v2/sports/soccer/all/scoreboard', events) or []


class Scores(object):
    """ESPN's scoreboard (scoreboard_events), asked for the first time it's
    looked through: only for a title that could be a match (event_for), and
    most of the day nothing on is one."""

    def __init__(self, store):
        self.store, self.found = store, None

    def __iter__(self):
        if self.found is None:
            self.found = scoreboard_events(self.store)
        return iter(self.found)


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
    'league' (ESPN's: 'eng.1'), 'home', 'away'}], a side {'id', 'name' (short:
    "Man United"), 'badge', 'goals', 'winner'}."""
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
                      'league': league.get('slug') or '', 'home': side_record(home), 'away': side_record(away)})
    return found


def side_record(side):
    team = side.get('team') or {}
    return {'id': str(team.get('id') or ''), 'name': short_name(team), 'badge': badge(team), 'goals': goals(side),
            'winner': bool(side.get('winner'))}


def results(store, teams, most=RESULTS):
    """The teams' (ESPN's: Store.team; the Sports page's: its main team's
    alone) matches this season, newest first, as the Results tab's values;
    friendlies left out (FRIENDLIES)."""
    def ttl(kept):  # one kept by the version before leagues: asked again now
        return RESULTS_TTL if all('league' in match for match in kept or []) else 0
    found, seen = [], set()
    for team in teams:
        for match in store.answer('schedule.%s' % team['id'], ttl,
                                  API + 'site/v2/sports/soccer/all/teams/%s/schedule' % team['id'], played) or []:
            # .get: a schedule kept by an earlier version (RESULTS_TTL) has no league yet
            if match['id'] in seen or match.get('league') in FRIENDLIES:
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
    return dates.short_day(seconds) if seconds else ''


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
    """A title as compared with another's: "Leeds Utd" is "Leeds United"."""
    return re.sub(r'[^a-z0-9]', '', spelled(title))


# A side that isn't the club's first men's team ("Arsenal W v Chelsea W"): another match.
OTHER_SQUAD = re.compile(r"\b(w|women'?s?|ladies|u\d\d)\b", re.I)


def same_game(title, start, other, other_start):
    """Whether two programmes are one match, however each channel spells it
    ("Newcastle v Man City", "Newcastle United v Manchester City"): near in
    time, and the same title or a word in common on each side."""
    from . import tvrows
    if abs(start - other_start) > tvrows.MATCH_WINDOW.total_seconds():
        return False
    if title_key(title) == title_key(other):
        return True
    if bool(OTHER_SQUAD.search(title)) != bool(OTHER_SQUAD.search(other)):
        return False
    pairs = [MATCH_TITLE.split(t, maxsplit=1) for t in (title, other)]  # [first side, the "v", second side]
    return all(len(p) == 3 for p in pairs) and all(words(pairs[0][n]) & words(pairs[1][n]) for n in (0, 2))


def one_each(shows, groups):
    """The guide's shows to come (guide_sport's), a match once: under its
    shortest title, on all its channels, the best feed first. The Match day
    group's channels show a match's best feed again: only when no other has it."""
    from . import tvrows
    games = []
    for show in shows:
        game = next((g for g in games if same_game(show['title'], show['start'], g[0]['title'], g[0]['start'])), None)
        if game:
            game.append(show)
        else:
            games.append([show])
    out = []
    for game in games:
        names = [n for show in game for n in show['channels']]
        names = [n for n in names if groups.get(n) != tvrows.MATCH_DAY] or names
        real = [show for show in game if set(show['channels']) & set(names)]
        out.append(dict(real[0], title=min((show['title'] for show in real), key=len),
                        channels=sorted(dict.fromkeys(names), key=tvrows.feed_rank),
                        picture=next((show['picture'] for show in real if show['picture']), '')))
    return out


def live_heading(title, event):
    """A live match's name with its score ("Aston Villa 2 – 0 Leeds"), else its title."""
    if not event or not event['score']:
        return title
    return '%s %s %s' % (event.get('home_short') or event['home'], event['score'],
                         event.get('away_short') or event['away'])


def live_badge(event):
    """A live card's badge: LIVE and the match's minute ("LIVE  90+6'"), FT once it's over."""
    clock = (event or {}).get('clock') or ''
    if not clock or event['state'] == 'post':
        return clock or 'LIVE'
    return 'LIVE  ' + clock.replace("'+", '+')


def live_cards(found, playing, groups, scores, now, soon_too=True):
    """On TV's values for what's on: live sport on now (with its score and
    clock when ESPN knows the match) and, with soon_too (when the guide
    couldn't be read), starting within AHEAD; one card a match, however its
    channels spell it, the playing channel left out. OK plays its channel,
    or offers its channels when it's on several."""
    from . import channels, tvrows
    on, soon, seen = [], [], {}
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
            event = event_for(title, scores) if which == 'now' else None
            key = title_key(title)
            card = seen.get(key) or (seen.get((event['home'], event['away'])) if event else None) or next(
                (c for c in on if which == 'now' and same_game(title, start, c['title'], c['start'])), None)
            if card:
                seen[key] = card
                if which == 'now' and card['tag'] == 'LIVE':
                    card['on'].append(channel)
                    card['titles'].append(title)
                continue
            # The programme's picture (the guide's), else the skin shows the logo.
            card = {'title': title, 'titles': [title], 'channel': name, 'logo': channel.get('icon') or '',
                    'picture': programme.get('thumbnail') or '', 'on': [channel], 'start': start, 'reminded': ''}
            seen[key] = card
            if which == 'now':
                if event:
                    seen[(event['home'], event['away'])] = card
                card.update(tag='LIVE', progress=str(int(programme.get('progresspercentage') or 0)),
                            score=event['score'] if event else '', clock=event['clock'] if event else '',
                            heading=live_heading(title, event), badge=live_badge(event), stop=stop)
                on.append(card)
            else:
                card.update(tag='UPCOMING', progress='', score='', clock='', heading=title, badge='',
                            play=watch_url([str(channel['channelid'])]),
                            sub='Starts %s  ·  %s' % (kodi.clock(start), name))
                soon.append(card)
            break  # what's on now; what's next only when nothing live is on
    for card in on:
        # The Match day group's channels show a match's best feed again: not one more.
        shown = [c for c in card['on'] if groups.get(c.get('label')) != tvrows.MATCH_DAY] or card['on'][:1]
        shown.sort(key=lambda c: tvrows.feed_rank(c.get('label') or ''))
        card['channels'] = [c.get('label') or '' for c in shown]
        card['channel'], card['logo'] = card['channels'][0], shown[0].get('icon') or ''
        card['play'] = watch_url([str(c['channelid']) for c in shown])
        where = card['channel'] if len(shown) == 1 else '%d channels' % len(shown)
        card['sub'] = '  ·  '.join(p for p in (where, mapping.seconds_left(card['stop'] - now)) if p)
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
    """The guide's live matches starting within ONTV_AHEAD, each once (one_each;
    its live mark: not the night's repeats; MATCH_TITLE's): [{'title', 'start', 'stop', 'channels' (names, the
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
    return one_each(out, groups)


def upcoming_cards(shows, by_name, reminded, now, skip=()):
    """On TV's cards after what's on: the guide's live sport to come (shows,
    guide_sport's), skip's titles (title_key) left out; OK sets or removes
    its reminder. reminded: the reminders (tvrows.load_reminders()); a card
    says it has one when it's for its match (tvrows.reminded_near: on its
    channels or between its sides), not for any match near it in time."""
    from . import tvrows
    cards = []
    for show in shows:
        names = [n for n in show['channels'] if n in by_name]
        if show['start'] <= now or not names or title_key(show['title']) in skip:
            continue
        ids = [str(by_name[n]['channelid']) for n in names]
        reminder = tvrows.reminded_near(show['start'], reminded, ids, show['title'])
        cards.append({'title': show['title'], 'heading': show['title'], 'badge': '', 'channel': names[0],
                      'logo': by_name[names[0]].get('icon') or '',
                      'sub': '%s  ·  %s%s' % (when_text(show['start'], now), names[0],
                                              '  ·  reminder set' if reminder else ''),
                      'picture': show.get('picture') or '', 'tag': 'UPCOMING', 'progress': '', 'score': '',
                      'clock': '', 'start': show['start'], 'reminded': '1' if reminder else '',
                      'play': remind_url(show['start'], ids, show['title'])})
    return cards


def day_word(start, now):
    """A match's day as its card says it: Tonight (from five), Today,
    Tomorrow, else 'Wed 30 Dec'."""
    import datetime
    at = datetime.datetime.fromtimestamp(start)
    days = (at.date() - datetime.date.fromtimestamp(now)).days
    if days == 0:
        return 'Tonight' if at.hour >= 17 else 'Today'
    return 'Tomorrow' if days == 1 else dates.short_day(start)


def where_on(name, channel, sides):
    """Where a match is on, as the page says it: its channel's name, or its
    number for a channel named after one of the sides ("On Leeds United"
    reads as the team)."""
    said, number = words(name), (channel or {}).get('channelnumber')
    if number and said and any(said <= set(side.get('words') or ()) for side in sides):
        return 'channel %s' % number
    return name


def fixture_cards(found, shows, by_name, reminded, now):
    """Fixtures' values (found: fixtures()'s): when, the sides and badges,
    the channel once the guide lists the match (shows: what's on and
    guide_sport's); OK watches it while it's on, else sets or removes its
    reminder (reminded: upcoming_cards'; the guide's card for the match
    shares it)."""
    from . import tvrows
    cards = []
    for fixture in found:
        show = showing(fixture, shows) or {}
        names = [n for n in show.get('channels') or [] if n in by_name]
        ids = [str(by_name[n]['channelid']) for n in names]
        title = '%s v %s' % (fixture['home']['name'], fixture['away']['name'])
        on = fixture['start'] <= now and bool(ids)
        where = where_on(names[0], by_name[names[0]], (fixture['home'], fixture['away'])) if names else ''
        reminder = tvrows.reminded_near(fixture['start'], reminded, ids, title)
        cards.append({
            'title': title, 'start': fixture['start'],
            'time': kodi.clock(fixture['start']),
            'competition': fixture['competition'], 'venue': fixture['venue'], 'channel': names[0] if names else '',
            'home': fixture['home']['name'], 'away': fixture['away']['name'],
            'home_badge': fixture['home']['badge'], 'away_badge': fixture['away']['badge'],
            'home_big': fixture['home']['big_badge'], 'away_big': fixture['away']['big_badge'],
            'line': '  ·  '.join(p for p in (day_text(fixture['when']), fixture['competition'],
                                             names[0] if names else '') if p),
            'top': '  ·  '.join(p for p in (day_word(fixture['start'], now), fixture['competition']) if p),
            'where': where, 'foot': where[:1].upper() + where[1:] if where else 'Not in the guide yet',
            'reminded': '1' if reminder and not on else '', 'live': '1' if on else '',
            'watch': watch_url(ids) if on else '', 'remind': remind_url(fixture['start'], ids, title),
            'play': watch_url(ids) if on else remind_url(fixture['start'], ids, title),
            'id': fixture.get('id') or '', 'centre': centre_url(fixture.get('id'), 'fx.%d' % (len(cards) + 1))})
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


def scorer(text):
    """A timeline goal's scorer as the hero says it, and how: "Alexander
    Isak" is ('Isak', ''), "Dan Burn (penalty)" ('Burn', ' pen'), an own goal
    ('Wissa', ' og')."""
    return (re.sub(r'\s*\(.*\)$', '', text).split(' ')[-1],
            ' pen' if '(penalty)' in text else ' og' if '(own goal)' in text else '')


def scorers(goals):
    """Goals' scorers with their minutes, a scorer once: "Ødegaard 52' pen,
    75', Havertz 9'"."""
    order, minutes = [], {}
    for goal in goals:
        name, how = scorer(goal['text'])
        if name not in minutes:
            order.append(name)
        minutes.setdefault(name, []).append(goal['minute'] + how if goal['minute'] else how.strip())
    return ', '.join(' '.join([name] + [', '.join(m for m in minutes[name] if m)]).strip() for name in order)


def match_state(answer):
    """ESPN's summary of the next match as its hero needs it: {'state' (pre,
    in or post), 'clock' ("67'", 'Half time', 'Full time'), 'score' ("1–2"),
    'scorers' (the home side's, then the away side's), 'lineups' ('1' once
    both sides' are out)}."""
    from . import matchcentre
    header = (answer or {}).get('header') or {}
    competition = (header.get('competitions') or [{}])[0]
    sides = {c.get('homeAway'): c for c in competition.get('competitors') or []}
    home, away = sides.get('home') or {}, sides.get('away') or {}
    home_id = str((home.get('team') or {}).get('id'))
    status = competition.get('status') or {}
    kind = status.get('type') or {}
    state = kind.get('state') or 'pre'
    clock = ('Full time' if state == 'post' else 'Half time' if kind.get('name') == 'STATUS_HALFTIME'
             else status.get('displayClock') or kind.get('shortDetail') or '') if state != 'pre' else ''
    goals = [e for e in matchcentre.timeline(answer.get('keyEvents'), home_id, 999) if e['kind'] == 'goal']
    rosters = answer.get('rosters') or []
    return {'state': state, 'clock': clock,
            'score': ('%s–%s' % (home.get('score') or '0', away.get('score') or '0')) if state != 'pre' else '',
            'scorers': '  ·  '.join(p for p in (scorers([g for g in goals if g['side'] == 'home']),
                                                scorers([g for g in goals if g['side'] == 'away'])) if p),
            'lineups': '1' if len(rosters) == 2 and all(r.get('roster') for r in rosters) else ''}


def next_match(card, now, match=None):
    """The full hub's next match (the first fixture's card), or nothing.
    match: match_state()'s, once it's near: while it's on or just over, the
    hero is its score, clock and scorers."""
    if not card:
        return {'next.%s' % k: '' for k in NEXT_FIELDS}
    match = match or {}
    playing = match.get('state') in ('in', 'post')
    facts = [card['venue'], countdown(card['start'], now), 'Lineups are in' if match.get('lineups') else '']
    return {'next.title': ('%s %s %s' % (card['home'], match['score'], card['away'])) if playing else card['title'],
            'next.home_badge': card['home_big'], 'next.away_badge': card['away_big'],
            'next.competition': card['competition'],
            'next.heading': ('Full time' if match['state'] == 'post' else 'Live now') if playing else 'Next match',
            'next.state': match['state'] if playing else '',
            'next.versus': match['score'] if playing else 'v',
            'next.when': match['clock'] if match.get('state') == 'in' else
            '%s  ·  %s' % (dates.long_day(card['start']), dates.clock(card['start'])),
            'next.facts': (match.get('scorers') or 'No goals yet') if playing else '  ·  '.join(p for p in facts if p),
            'next.channel': ('On %s' % (card.get('where') or card['channel'])) if card['channel'] else "Its channel shows once it's in the guide",
            'next.reminded': card['reminded'], 'next.live': card['live'], 'next.watch': card['watch'],
            'next.remind': card['remind'], 'next.centre': card.get('centre', ''),
            'next.centre_label': 'Match centre' if playing else 'Match preview'}


NEXT_FIELDS = ('title', 'home_badge', 'away_badge', 'competition', 'heading', 'state', 'versus', 'when', 'facts',
               'channel', 'reminded', 'live', 'watch', 'remind', 'centre', 'centre_label')
NEAR = 90 * 60  # the next match's summary is asked for this long before kick-off (lineups), and while it's on
MATCH_TTL = 30  # while it's on: its score, clock and scorers (and from kick-off, till ESPN says it's on)
MATCH_TTL_BEFORE = 300  # before kick-off: whether the lineups are in
MATCH_TTL_AFTER = 3600  # once it's over: the score won't change


def match_ttl(match, start, now):
    """How long the next match's summary is kept, by what it said (match_state's)."""
    state = (match or {}).get('state')
    if state == 'post':
        return MATCH_TTL_AFTER
    if state == 'pre' and now < start:
        return MATCH_TTL_BEFORE
    return MATCH_TTL


def near_match(store, card, now):
    """match_state() for the next match (the first fixture's card) from an
    hour and a half before kick-off; None before, or if ESPN didn't answer."""
    from . import matchcentre
    if not card or not card.get('id') or now < card['start'] - NEAR:
        return None
    return store.answer('match.%s' % card['id'], lambda match: match_ttl(match, card['start'], now),
                        matchcentre.SUMMARY, match_state, event=card['id'])


def playing_header(title, start, stop, scores):
    """The header's line under the playing match: ESPN's clock, else its times."""
    event = event_for(title, scores)
    if event and event['clock']:
        return event['clock']
    if start and stop:
        return '%s – %s' % (kodi.clock(start), kodi.clock(stop))
    return ''


# A club's YouTube channel: TheSportsDB's strYoutube for the team (an old
# /user/ address redirects to the club's channel), kept for CHANNEL_TTL. Its
# highlights: this season's playlist of them ("2026/27 Match Highlights",
# "MEN'S HIGHLIGHTS 26/27", "Highlights 2026/27"), else its latest uploads
# with highlights in the title.
YOUTUBE = 'https://www.youtube.com'
CHANNEL_TTL, PLAYLIST_TTL, CLIPS_TTL = 30 * 86400, 7 * 86400, 3600
NOT_FIRST_TEAM_CLIPS = re.compile(r"\b(women'?s?|ladies|lionesses|u\d\d|under[- ]\d\d|academy|mu\d\d)\b", re.I)


def fetch_text(url):
    import requests
    try:
        response = requests.get(url, timeout=8, headers={'User-Agent': 'Mozilla/5.0', 'Cookie': 'CONSENT=YES+1',
                                                         'Accept-Language': 'en-GB'})
        response.raise_for_status()
        return response.text
    except requests.RequestException:
        return None


def youtube_url(address):
    """TheSportsDB's YouTube address ("www.youtube.com/user/NUFCOfficial1892")
    as https://..., or None."""
    address = (address or '').strip()
    if not address:
        return None
    return address if address.startswith('http') else 'https://' + address


def channel_id(page):
    """A channel page's channel id (UC...), or None."""
    found = re.search(r'"externalId":"(UC[\w-]{22})"', page or '') or re.search(r'"channelId":"(UC[\w-]{22})"', page or '')
    return found.group(1) if found else None


def seasons(now):
    """This season's names: ('2026/27', '26/27') from August 2026 to July 2027."""
    local = time.localtime(now)
    first = local.tm_year if local.tm_mon >= 7 else local.tm_year - 1
    return '%d/%02d' % (first, (first + 1) % 100), '%02d/%02d' % (first % 100, (first + 1) % 100)


def season_playlist(page, now):
    """This season's first-team highlights playlist on a channel's Playlists
    page (each playlist's title comes just before its id), or None."""
    names = seasons(now)
    found = [(m.start(), 'title', m.group(1)) for m in re.finditer(r'"title":\{"content":"([^"]+)"', page or '')]
    found += [(m.start(), 'id', m.group(1)) for m in re.finditer(r'"contentId":"(PL[A-Za-z0-9_-]+)"', page or '')]
    title = None
    for _, kind, value in sorted(found):
        if kind == 'title' and value not in ('Add to queue', 'Share'):
            title = value
        elif kind == 'id' and title:
            if 'highlight' in title.lower() and any(n in title for n in names) \
                    and not NOT_FIRST_TEAM_CLIPS.search(title):
                return value
            title = None
    return None


CLUB_SHORT = {'manchester united': 'Man Utd', 'manchester city': 'Man City', 'brighton & hove albion': 'Brighton',
              'tottenham hotspur': 'Spurs', 'wolverhampton wanderers': 'Wolves', 'nottingham forest': "Nott'm Forest",
              'west ham united': 'West Ham', 'sheffield united': 'Sheffield Utd'}
# A match in a highlights video's title: "Ipswich Town 0 Newcastle United 3",
# "Real Madrid 5-0 Osasuna", "Arsenal vs Bournemouth (4-1)".
MATCH_TITLES = (
    (re.compile(r'^(?P<home>.+?) (?P<hs>\d+) ?[-–] ?(?P<as>\d+) (?P<away>.+?)!?$'), 'hs'),
    (re.compile(r'^(?P<home>.+?) vs?\.? (?P<away>.+?) \((?P<hs>\d+) ?[-–] ?(?P<as>\d+)\)$', re.I), 'hs'),
    (re.compile(r'^(?P<home>\D+?) (?P<hs>\d+) (?P<away>\D+?) (?P<as>\d+)$'), 'hs'),
)
HIGHLIGHT_WORDS = re.compile(r'^(extended |match |full )*(premier league |\w+ )?highlights?:?\s*', re.I)


def club_short(name):
    if name.isupper():
        name = name.title()
    return CLUB_SHORT.get(name.lower()) or re.sub(r' (United|Town|City|Albion|Hotspur|Rovers|Athletic|FC)$', '', name)


def scoreline(title):
    """A highlights video's match: "Ipswich Town 0 Newcastle United 3",
    "HIGHLIGHTS | Real Madrid 5-0 Osasuna | LaLiga" or "Arsenal vs Bournemouth
    (4-1)" as "Ipswich 0–3 Newcastle"; else the title without its
    "Highlights" parts."""
    parts = [HIGHLIGHT_WORDS.sub('', p.strip()) for p in title.split(' | ')]
    for part in parts:
        for pattern, _ in MATCH_TITLES:
            match = pattern.match(part)
            if match:
                return '%s %s–%s %s' % (club_short(match.group('home')), match.group('hs'), match.group('as'),
                                        club_short(match.group('away')))
    kept = [p for p in parts if p and not re.fullmatch(r'[A-Z]{2,3}|.*highlights?', p, re.I)]
    return kept[0] if kept else title


def youtube_clips(feed, now, only_highlights=False):
    """A feed's videos, latest first: "Ipswich Town 0 Newcastle United 3 |
    Premier League Highlights" as "Ipswich 0–3 Newcastle" and "Highlights  ·
    YouTube  ·  12 Dec" (extended ones say so). only_highlights: a channel's
    uploads, so only first-team highlights."""
    from html import unescape
    clips = []
    for entry in re.findall(r'<entry>(.*?)</entry>', feed or '', re.S):
        video = re.search(r'<yt:videoId>([^<]+)<', entry)
        title = re.search(r'<title>([^<]*)</title>', entry)
        published = re.search(r'<published>([^<]+)<', entry)
        if not (video and title):
            continue
        name = unescape(title.group(1))
        if only_highlights and ('highlight' not in name.lower() or NOT_FIRST_TEAM_CLIPS.search(name)):
            continue
        seconds = stamp_seconds(published.group(1)) if published else 0
        sub = ['Extended highlights' if 'extended' in name.lower() else 'Highlights', 'YouTube']
        if seconds:
            sub.append(dates.recent_day(seconds, now))
        clips.append({'title': scoreline(name.strip()), 'sub': '  ·  '.join(sub), 'at': seconds,
                      'picture': 'https://i.ytimg.com/vi/%s/maxresdefault.jpg' % video.group(1),
                      'play': 'plugin://plugin.video.kodiconnectforsilo/?mode=youtube&id=%s' % video.group(1),
                      'percent': ''})
    clips.sort(key=lambda c: c['at'], reverse=True)
    return clips


def sportsdb_names(name):
    """ESPN's name for a club, then TheSportsDB's spellings of it ("AFC
    Bournemouth" is its "Bournemouth", "Brighton & Hove Albion" its "Brighton
    and Hove Albion")."""
    names = [name, re.sub(r'^(AFC|FC) | (AFC|FC)$', '', name), name.replace(' & ', ' and ')]
    return [n for i, n in enumerate(names) if n and n not in names[:i]]


def club_channel(store, name):
    """The club's YouTube channel id (TheSportsDB's address for it), or None.
    TheSportsDB is asked as the TV page asks it (sportsdb.SportsDB, its kept
    file): its teams are kept there, and a refusal pauses both."""
    import os
    from . import sportsdb

    def find():  # None when a call failed (made again after a pause); '' when there's none (kept a day)
        db = sportsdb.SportsDB(os.path.join(kodi.profile_dir(), sportsdb.CACHE), store.now)
        try:
            address = None
            for spelling in sportsdb_names(name):
                team = db.team(spelling)
                if (team is None or 'youtube' not in team) and db.paused():
                    return None  # refused or failing (or paused by the TV page's): asked again later
                address = youtube_url((team or {}).get('youtube'))
                if address:
                    break
        finally:
            db.keep()
        page = fetch_text(address) if address else ''
        return None if page is None else channel_id(page) or ''
    return store.made('youtube.channel.' + name.lower(), CHANNEL_TTL, find, miss_ttl=MISS_TTL) or None


def club_highlights(store, name, now):
    """The main team's club's YouTube highlights: this season's playlist of
    them, else the channel's latest uploads that are highlights."""
    channel = club_channel(store, name) if name else None
    if not channel:
        return []
    playlist = store.made('youtube.playlist.' + channel, PLAYLIST_TTL, lambda: (lambda page: None if page is None else (
        season_playlist(page, now) or ''))(fetch_text('%s/channel/%s/playlists' % (YOUTUBE, channel))))
    if playlist:
        url, key, only = '%s/feeds/videos.xml?playlist_id=%s' % (YOUTUBE, playlist), playlist, False
    else:
        url, key, only = '%s/feeds/videos.xml?channel_id=%s' % (YOUTUBE, channel), channel, True
    return store.made('youtube.highlights.' + key, CLIPS_TTL, lambda: (lambda feed: youtube_clips(
        feed, now, only) if feed else None)(fetch_text(url))) or []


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
    """The Sports page's backdrop: the main team's latest player photo from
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


# The cards' values Skyline reads (its build_hub.py and build_sports.py); a fixture's play, live,
# reminded and start are the match centre's too (matchcentre.open_match).
LIVE_FIELDS = ('title', 'heading', 'badge', 'sub', 'logo', 'picture', 'tag', 'progress', 'score', 'clock', 'reminded',
               'play')
FIXTURE_FIELDS = ('time', 'home', 'away', 'home_badge', 'away_badge', 'line', 'top', 'foot', 'reminded', 'live', 'play',
                  'centre', 'start')
RESULT_FIELDS = ('date', 'competition', 'line', 'home', 'away', 'home_badge', 'away_badge', 'score', 'outcome',
                 'centre')
TABLE_FIELDS = ('rank', 'name', 'badge', 'played', 'gd', 'points', 'mine')
HIGHLIGHT_FIELDS = ('title', 'sub', 'picture', 'play', 'percent')


def values(header, live, done, league, rows, clips, coming=(), upcoming=None, photo='', badge=''):
    """Every silokodi.hub.* value: each list's places, empty past its cards;
    upcoming: the next match's (next_match()). And each list's count, for the
    log only: publish_gathered takes them out (the skin reads none)."""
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
    out['team.badge'] = badge  # the Your team button's: the main team's
    # Where the Table tab opens: the viewer's team's row, else the top.
    out['table.mine'] = str(next((n for n, r in enumerate(rows[:TABLE]) if r.get('mine')), 0))
    return out


# The viewer's team, chosen on the Sports page (its Your team button) from
# the Premier League's clubs: kept in the profile, first of My teams there.
TEAM_FILE = 'sports_team.json'
TEAM_LEAGUE = 'eng.1'
CLUBS_TTL = 7 * 86400


def load_team(path):
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
        return (data.get('team') or '').strip() if isinstance(data, dict) else ''
    except (OSError, ValueError):
        return ''


def with_chosen(chosen, teams):
    """My teams with the chosen team first (once)."""
    if not chosen:
        return list(teams)
    return [chosen] + [t for t in teams if t.strip().lower() != chosen.lower()]


def league_clubs(answer):
    """ESPN's teams in a league, A to Z: [{'id', 'name', 'badge'}]."""
    clubs = []
    for sport in (answer or {}).get('sports') or []:
        for league in sport.get('leagues') or []:
            for entry in league.get('teams') or []:
                team = entry.get('team') or {}
                if team.get('id') and team.get('displayName'):
                    badge = next((l.get('href') for l in team.get('logos') or [] if l.get('href')), '')
                    clubs.append({'id': str(team['id']), 'name': team['displayName'], 'badge': logo(badge)})
    return sorted(clubs, key=lambda c: c['name'].lower())


def team_badge(team):
    """A team's small badge (ESPN's address for any team's), or ''."""
    return logo('https://a.espncdn.com/i/teamlogos/soccer/500/%s.png' % team['id']) if team and team.get('id') else ''


def choose_team(path=None):
    """The Your team button: the Premier League's clubs with their badges;
    the one chosen is the Sports page's team. True if one was chosen."""
    import os
    import xbmcgui
    path = path or os.path.join(kodi.profile_dir(), TEAM_FILE)
    store = Store(os.path.join(kodi.profile_dir(), CACHE), int(time.time()))
    clubs = store.answer('clubs.' + TEAM_LEAGUE, CLUBS_TTL,
                         API + 'site/v2/sports/soccer/%s/teams' % TEAM_LEAGUE, league_clubs) or []
    store.keep()
    if not clubs:
        xbmcgui.Dialog().notification('Sports', 'Couldn\'t get the Premier League\'s clubs', xbmcgui.NOTIFICATION_WARNING)
        return False
    from . import tvrows
    names = {c['name'].lower() for c in clubs}
    chosen = next((t.lower() for t in with_chosen(load_team(path), tvrows.team_names(kodi.setting('tv_teams')))
                   if t.lower() in names), '')  # the list opens on the current team
    items = []
    for club in clubs:
        item = xbmcgui.ListItem(club['name'])
        item.setArt({'icon': club['badge'], 'thumb': club['badge']})
        items.append(item)
    at = next((n for n, c in enumerate(clubs) if c['name'].lower() == chosen), -1)
    picked = xbmcgui.Dialog().select('Your team', items, preselect=at, useDetails=True)
    if picked < 0:
        return False
    fileio.write_json(path, {'team': clubs[picked]['name']})
    return True


def pick_team():
    """The plugin's sports_team: choose, then the page shows the new team."""
    if choose_team():
        publish()


# A club's league on ESPN: a country and a division ("eng.1", "esp.1",
# "sco.1"), not a national side's competition ("uefa.nations", "fifa.world").
CLUB_LEAGUE = re.compile(r'^[a-z]{3}\.\d+$')


def main_team(named):
    """The team the Sports page is about, (name, ESPN team) from My teams'
    [(name, team)]: the first club, else the first team with a league; its
    league's table, its players' photo, its club's YouTube highlights and
    Results (its alone: the user's choice, 2026-12-19). The others' fixtures
    are still shown."""
    for name, team in named:
        if CLUB_LEAGUE.match(team.get('league') or ''):
            return name, team
    return next(((name, team) for name, team in named if team.get('league')), ('', None))


# What gather asks Kodi of each TV channel. Asked here, as the plugin's tv_channels
# does, so the service's pass doesn't load the plugin module for it.
CHANNEL_FIELDS = ['channelnumber', 'icon', 'broadcastnow', 'hidden', 'broadcastnext']


def tv_channels():
    """Kodi's TV channels, with what's on now and next."""
    return (kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv', properties=CHANNEL_FIELDS)
            or {}).get('channels') or []


def guide_shows(store, now):
    """The channels' groups and the guide's sport to come (guide_sport()'s,
    kept GUIDE_TTL in store; None if the guide couldn't be read), the
    playlist read at most once and only when needed: gather()'s and
    remind_team()'s."""
    from . import tvrows
    playlist, guide = tvrows.sources(kodi.addon_data_dir())
    read = []

    def playlist_text():
        if not read:
            read.append('')
            if playlist:
                try:
                    read[0] = tvrows.read(playlist, timeout=5).decode('utf-8', 'replace')
                except Exception as error:  # On TV: fixtures' titles only, then
                    kodi.log_warning('Sports Hub: playlist: %s' % error)
        return read[0]
    # The channels' groups: the service's (the TV page's last read of the playlist), else
    # read here (the plugin's run, or before the TV page has been shown).
    groups = dict(tvrows.GROUPS) or tvrows.all_groups(playlist_text())

    def read_guide():
        try:
            text = playlist_text() if guide else ''
            return guide_sport(now, groups, tvrows.playlist_names(text), guide) if text and guide else None
        except Exception as error:  # what's on now only, then
            kodi.log_warning('Sports Hub: guide: %s' % error)
            return None
    return groups, store.made('guide', GUIDE_TTL, read_guide)


def remind_team(now=None):
    """Reminders that set themselves (Sky's team pages do it): each match of
    the main team (main_team(): the Sports page's) that the guide lists, on
    the channels the Sports page would offer, unless one is set for it
    already or one was removed (tvrows.set_reminder(): removed stays
    removed). Off with the remind_team setting. The service's, every half
    hour (service.TEAM_REMINDERS_EVERY); what it set, as [(start, title)]."""
    import os
    from . import tvrows
    if not kodi.setting_bool('remind_team'):
        return []
    now = int(now or time.time())
    store = Store(os.path.join(kodi.profile_dir(), CACHE), now)
    teams = with_chosen(load_team(os.path.join(kodi.profile_dir(), TEAM_FILE)),
                        tvrows.team_names(kodi.setting('tv_teams')))
    _, main = main_team([(name, team) for name, team in ((name, store.team(name)) for name in teams) if team])
    coming = [f for f in fixtures(store, [main], now) if f['start'] - tvrows.REMIND_EARLY > now] if main else []
    made = []
    if coming:
        _, shows = guide_shows(store, now)
        by_name = {c.get('label'): c for c in tv_channels() if not c.get('hidden') and c.get('label')}
        for fixture in coming:
            names = [n for n in (showing(fixture, shows or []) or {}).get('channels') or [] if n in by_name]
            title = '%s v %s' % (fixture['home']['name'], fixture['away']['name'])
            if names and tvrows.set_reminder(fixture['start'], [str(by_name[n]['channelid']) for n in names], title):
                made.append((fixture['start'], title))
                kodi.log('Team reminders: set %s (%s, %s)' % (title, dates.weekday_time(fixture['start']), names[0]))
    store.keep()
    return made


def gather(online=True):
    """The panel's values (values()), from Kodi's guide, the playlist's
    groups and ESPN (kept answers only, offline)."""
    import os
    import xbmc
    from . import channels, tvrows
    now = int(time.time())
    store = Store(os.path.join(kodi.profile_dir(), CACHE), now, online=online)
    teams = with_chosen(load_team(os.path.join(kodi.profile_dir(), TEAM_FILE)),
                        tvrows.team_names(kodi.setting('tv_teams')))
    scores = Scores(store)
    # The match playing.
    title = tvrows.clean(tvrows.without_marks(xbmc.getInfoLabel('VideoPlayer.Title')))
    playing = tvrows.playing_channel()
    found = tv_channels()
    on = next(((c.get('broadcastnow') or {}) for c in found if c.get('channelid') == playing), {})
    start = channels.utc_seconds(on['starttime']) if on.get('starttime') else 0
    stop = channels.utc_seconds(on['endtime']) if on.get('endtime') else 0
    header = {'title': title, 'channel': xbmc.getInfoLabel('VideoPlayer.ChannelName'),
              'clock': playing_header(title, start, stop, scores)}
    groups, shows = guide_shows(store, now)
    live = live_cards(found, playing, groups, scores, now, soon_too=shows is None)
    by_name = {c.get('label'): c for c in found if not c.get('hidden') and c.get('label')}
    reminded = tvrows.load_reminders()  # with each's title and channels: see upcoming_cards
    on_now = [{'title': c['title'], 'start': c['start'], 'channels': c['channels']} for c in live
              if c.get('tag') == 'LIVE']
    begun = {title_key(t) for c in live for t in c['titles']} | {  # on already on one of its channels
        title_key(s['title']) for s in shows or []
        if any(same_game(s['title'], s['start'], c['title'], c['start']) for c in live)}
    live += upcoming_cards(shows or [], by_name, reminded, now, begun)
    live.sort(key=lambda c: (c.get('tag') != 'LIVE', c['start']))
    named = [(name, team) for name, team in ((name, store.team(name)) for name in teams) if team]
    known = [team for _, team in named]
    main_name, main = main_team(named)
    coming = fixture_cards(fixtures(store, known, now), on_now + (shows or []), by_name, reminded, now)
    done = results(store, [main] if main else [])  # Results: the main team's whole season alone
    league = main.get('league') or '' if main else ''
    league_name, rows = table(store, league, [t['id'] for t in known]) if league else ('', [])
    try:
        clips = mine(highlights(), teams)
    except Exception as error:  # the tab says there are none
        kodi.log_warning('Sports Hub: highlights: %s' % error)
        clips = []
    try:
        clips = (clips + club_highlights(store, main_name, now))[:HIGHLIGHTS]
    except Exception as error:  # iPlayer's only
        kodi.log_warning('Sports Hub: YouTube highlights: %s' % error)
    try:
        photo = backdrop(store, [main]) if main else ''
    except Exception as error:  # the skin's stripes
        kodi.log_warning('Sports Hub: backdrop: %s' % error)
        photo = ''
    first = coming[0] if coming else None
    try:
        match = near_match(store, first, now)
    except Exception as error:  # the hero shows the fixture
        kodi.log_warning('Sports Hub: next match: %s' % error)
        match = None
    store.keep()
    return values(header, live[:LIVE], done, league_name, rows, clips, coming, next_match(first, now, match),
                  photo, team_badge(main))


# One gather at a time: a slow one (the guide's read, a call failing after its timeout)
# overlapped the service's next, both writing the profile's file.
GATHERING = threading.Lock()


def publish(online=True):
    """Gather and set the panel's values, only those that changed; nothing
    while another gather is on its way."""
    if not GATHERING.acquire(False):
        kodi.log_debug('Sports Hub: still gathering; this turn skipped')
        return
    try:
        publish_gathered(online)
    finally:
        GATHERING.release()


def publish_gathered(online):
    started = time.time()
    try:
        found = gather(online)
    except Exception as error:  # the panel keeps what it had
        kodi.log_warning('Sports Hub: %s' % error)
        return
    counts = tuple(found.pop(name + '.count') for name in ('live', 'fx', 'result', 'table', 'hl'))  # the log's
    changed = 0
    for key, value in found.items():
        if kodi.get_property('hub.' + key) != value:
            kodi.set_property('hub.' + key, value)
            changed += 1
    kodi.log('Sports Hub: on TV %s, fixtures %s, results %s, table %s, highlights %s (%d values changed%s) in %.1f s' % (
        counts + (changed, '' if online else ', kept only', time.time() - started)))


def open_hub(full=False):
    """The hub: what's kept at once, then ESPN's latest. full: the TV page's
    Sports button's, the Sports page (PAGE: the next match, the tabs and a
    row of cards; the skin's)."""
    import os
    import xbmc
    from . import tvrows
    if full and not load_team(os.path.join(kodi.profile_dir(), TEAM_FILE)) \
            and not tvrows.team_names(kodi.setting('tv_teams')):
        choose_team()  # no team yet: the page is about one
    publish(online=False)
    xbmc.executebuiltin('ActivateWindow(%d)' % (PAGE if full else WINDOW))
    publish()
