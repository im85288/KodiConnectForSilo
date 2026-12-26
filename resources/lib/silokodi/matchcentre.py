# -*- coding: utf-8 -*-
"""Skyline's match centre (window 1187): one match from the Sports page's
Results or Fixtures (or its next match's Match preview). ESPN's summary of
the match gives:

- the header: the teams, their badges and formations, the competition, the
  day, the ground, how it stands (full time, the clock, kick-off), the score,
  each side's scorers and who was sent off;
- Lineups: each side's starting eleven in its formation's lines (the skin
  draws them on a pitch) in its club's colour, each player's goals and card,
  and who came on for him, with the minute;
- Stats: ten of ESPN's team stats, each side's share for the skin's bars;
- Timeline: goals, cards and substitutions by minute, each with ESPN's
  time of it to the second: OK on one plays the match's catch-up from just
  before it (moments.py);
- Form: each side's last five results; Head to head: their last meetings;
  Table: the league table around the two sides. A fixture's centre opens on
  these (there are no lineups or stats yet).
- Team news, before kick-off: each Premier League side's injured, doubtful
  and suspended players, from the Fantasy Premier League's player list
  (ESPN lists none), and whether the lineups are out.
- Watch highlights, once it's over: the button plays the match's highlights
  if the IPTV playlist server kept them (highlights.py), which it does for
  the team's matches after the catch-up has dropped them.

open_match() publishes the values (silokodi.mc.*) and opens the window; the
service republishes them while the centre is open (publish) and due(): while
the match is on, and from NEAR before kick-off (the lineups, then kick-off)."""
import re
import time

from . import dates, kodi

WINDOW = 1187
SUMMARY = 'https://site.api.espn.com/apis/site/v2/sports/soccer/all/summary'
BOARD = 'https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard/%s'  # one match's, by its id
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
LINES, PER_LINE, EVENTS = 5, 5, 24  # the skin's places
SCORER_LINES, SCORER_CHARS = 2, 46  # the header's lines of scorers a side, and what fits on one
# The sides' colours where ESPN gives none (or the away side's are too like the home side's):
# the skin's white and near-black. Nearer than ALIKE (in RGB), two colours pass for one.
WHITE, DARK, ALIKE = 'EDEDED', '14181F', 110
# What each place (formationPlace, 1 to 11) is in a formation, in ESPN's own positions. Before
# kick-off its positions say only G, D, M and F; these are what it gives the places afterwards
# (the same in all but a few of 1,108 lineups).
ROLES = {name: roles.split() for name, roles in {
    '3-1-4-2': 'G RM LM CD CD-R CD-L CM-R SW CF-R CF-L CM-L',
    '3-4-1-2': 'G RM LM CD-L CD CD-R CM-R CM-L AM CF-R CF-L',
    '3-4-2-1': 'G RM LM CD-L CD CD-R CM-R CM-L F CF-R CF-L',
    '3-4-3': 'G RM LM CD-L CD CD-R CM-R CM-L F CF-R CF-L',
    '3-5-1-1': 'G RM LM CD-L CD CD-R CM-R CM-L F RCF AM',
    '3-5-2': 'G RM LM CD-L CD CD-R CM-R CM-L CF-L CF-R AM',
    '4-1-2-1-2': 'G RB LB DM CD-R CD-L RM AM CF-L CF-R LM',
    '4-1-3-2': 'G RB LB SW CD-R CD-L RM CM CF-R CF-L LM',
    '4-1-4-1': 'G RB LB DM CD-R CD-L RM CM-R F CM-L LM',
    '4-2-2-2': 'G RB LB CM-R CD-R CD-L AM-R CM-L CF-L CF-R AM-L',
    '4-2-3-1': 'G RB LB LM CD-R CD-L AM-R RM F AM AM-L',
    '4-3-2-1': 'G RB LB CM CD-R CD-L CM-L CM-R F CF-R CF-L',
    '4-3-3': 'G RB LB CM CD-R CD-L RM LM F RF LF',
    '4-4-1-1': 'G RB LB CM-R CD-R CD-L RM CM-L F RCF LM',
    '4-4-2': 'G RB LB CM-R CD-R CD-L RM CM-L CF-L CF-R LM',
    '4-5-1': 'G RB LB CM-R CD-R CD-L RM CM-L F AM LM',
    '5-3-2': 'G RB LB CD-L CD CD-R CM-R CM CF-L CF-R CM-L',
    '5-4-1': 'G RB LB CD-L CD CD-R RM CM-R F CM-L LM'}.items()}
PLAYER_FIELDS = ('no', 'name', 'goals', 'card', 'sub')
FORM, MEETINGS, TABLE = 5, 5, 6
BADGE = 256
# The Stats section's rows: ESPN's stat, its label, and how it reads.
STATS = (('possessionPct', 'Possession', '%'), ('totalShots', 'Shots', ''), ('shotsOnTarget', 'On target', ''),
         ('wonCorners', 'Corners', ''), ('totalPasses', 'Passes', ''), ('passAccuracy', 'Pass accuracy', '%'),
         ('totalTackles', 'Tackles', ''), ('foulsCommitted', 'Fouls', ''), ('yellowCards', 'Yellow cards', ''),
         ('offsides', 'Offsides', ''))
GOAL = re.compile(r'goal|penalty - scored', re.I)
FPL = 'https://fantasy.premierleague.com/api/bootstrap-static/'
FPL_TTL = 3 * 3600
NEWS = 8  # the skin's places a side
# ESPN's abbreviations that the Fantasy Premier League spells otherwise.
FPL_CLUBS = {'MAN': 'MUN', 'MNC': 'MCI'}
# The Fantasy Premier League's statuses: out, then doubtful ('u': left or on loan, left out).
NEWS_STATUS = {'i': 'out', 's': 'out', 'n': 'out', 'd': 'doubt'}
# A centre opened before kick-off is asked again from this long before it (the lineups come
# out an hour before; then the match starts), at the service's slower turns.
NEAR = 90 * 60


def logo(url, size=BADGE):
    from .sportshub import logo as small
    return small(url, size)


def depth(position):
    """How far up the pitch ESPN's position is (its formation then cuts the
    players into lines): defenders 1 .. strikers 5."""
    position = (position or '').upper()
    if position in ('F', 'CF', 'LF', 'RF', 'SS', 'ST'):
        return 5
    if position.startswith('CF-') or position in ('RCF', 'LCF'):
        return 4.5
    if position.startswith('AM') or position in ('LW', 'RW'):
        return 4
    if position.startswith('DM') or position == 'SW':  # ESPN's SW holds in front of the defence
        return 2
    if position.startswith(('CM', 'LM', 'RM', 'M')):
        return 3
    return 1


def across(position):
    """Where across the pitch, the team's left (-2) to its right (2)."""
    position = (position or '').upper()
    if position.endswith('-L'):
        return -1
    if position.endswith('-R'):
        return 1
    if position[:1] == 'L':
        return -2
    if position[:1] == 'R':
        return 2
    return 0


def place(player):
    """Which of the eleven places he has (formationPlace), 99 if ESPN doesn't say."""
    try:
        return int(player.get('formationPlace') or 99)
    except (TypeError, ValueError):
        return 99


def positions(starters, formation):
    """Each starter's position, in their order: ESPN's, or his place's in the
    formation while ESPN says no more than defender, midfielder, forward."""
    said = [((p.get('position') or {}).get('abbreviation') or '').upper() for p in starters]
    roles = ROLES.get(formation or '')
    if roles and set(said) <= {'G', 'D', 'M', 'F', ''} and sorted(map(place, starters)) == list(range(1, 12)):
        return [roles[place(p) - 1] for p in starters]
    return said


def came_off(player):
    """ESPN's subbedOut: true or false, or (before the match) {'didSub': false}."""
    off = player.get('subbedOut')
    return bool(off.get('didSub') if isinstance(off, dict) else off)


def player_name(athlete):
    return athlete.get('lastName') or (athlete.get('displayName') or '').split(' ')[-1]


def player_key(athlete):
    """What tells a player from the others: ESPN's id, else his name."""
    return str((athlete or {}).get('id') or (athlete or {}).get('displayName') or '')


def names_of(rosters):
    """{player_key: the name the skin shows} for both sides' players."""
    return {player_key(p.get('athlete')): player_name(p['athlete'])
            for roster in rosters or [] for p in roster.get('roster') or [] if p.get('athlete')}


def rgb(colour):
    return [int(colour[i:i + 2], 16) for i in (0, 2, 4)]


def club_colours(home, away):
    """The two sides' colours, from ESPN's teams (their color, else for the
    away side its alternateColor when the two are too alike): (home, away),
    each 'RRGGBB'."""
    def known(team, key):
        colour = str((team or {}).get(key) or '').upper()
        return colour if re.match(r'^[0-9A-F]{6}$', colour) else ''

    def apart(colour):
        return sum((a - b) ** 2 for a, b in zip(rgb(first), rgb(colour))) ** 0.5

    first = known(home, 'color') or WHITE
    others = (known(away, 'color'), known(away, 'alternateColor'), DARK, WHITE)
    return first, next(c for c in others if c and apart(c) >= ALIKE)


def ink_on(colour):
    """The text colour that reads on a club's colour: black or white."""
    red, green, blue = rgb(colour)
    return 'FF000000' if 0.299 * red + 0.587 * green + 0.114 * blue > 150 else 'FFFFFFFF'


def on_the_pitch(events, names):
    """What the match's events (timeline's) say of each player, for the
    pitch: {player_key: {'goals' (a ball each), 'card' ('yellow' or 'red'),
    'sub' ("63'  Rice": who came on for him)}}. An own goal isn't his."""
    found, scored = {}, {}
    for event in events:
        keys = event['keys']
        if not keys:
            continue
        player = found.setdefault(keys[0], {})
        if event['kind'] == 'goal' and '(own goal)' not in event['text']:
            scored[keys[0]] = scored.get(keys[0], 0) + 1
            player['goals'] = '⚽' * scored[keys[0]] if scored[keys[0]] < 4 else '⚽×%d' % scored[keys[0]]
        elif event['kind'] in ('yellow', 'red') and player.get('card') != 'red':
            player['card'] = event['kind']
        elif event['kind'] == 'sub' and len(keys) > 1:
            on = names.get(keys[0]) or event['who'].split(' ')[-1]
            found.setdefault(keys[1], {})['sub'] = '  '.join(p for p in (event['minute'], on) if p)
    return found


def told(events, side, kind, names):
    """A side's goals (kind 'goal') or sendings-off ('red') for the header, a
    player once: ["Saka 34', 51'", "Rice 60' og"]."""
    from .sportshub import scorer
    order, minutes, called = [], {}, {}
    for event in events:
        if event['side'] != side or event['kind'] != kind:
            continue
        last, how = scorer(event['text'])
        player = event['keys'][0] if event['keys'] else last  # two of a side can share a surname
        if player not in minutes:
            order.append(player)
            called[player] = names.get(player) or last
        minutes.setdefault(player, []).append((event['minute'] + how).strip())
    return [' '.join([called[player], ', '.join(m for m in minutes[player] if m)]).strip() for player in order]


def packed(parts, most=SCORER_LINES, chars=SCORER_CHARS):
    """The parts on at most most lines of about chars, the last taking the rest."""
    out = []
    for part in parts:
        if out and (len(out) == most or len(out[-1]) + 5 + len(part) <= chars):
            out[-1] += '  ·  ' + part
        else:
            out.append(part)
    return out + [''] * (most - len(out))


def lines(roster, formation, marks=None):
    """The starting eleven as lines, the goalkeeper's first, each from the
    team's left to its right: [[{'no', 'name', 'goals', 'card', 'sub'}]] (the
    last three from marks, on_the_pitch's); [] before ESPN has the lineup."""
    starters = [p for p in roster or [] if p.get('starter')]
    if len(starters) < 11:
        return []
    role = dict(zip(map(id, starters), positions(starters, formation)))
    keeper = next((p for p in starters if role[id(p)] == 'G'), None)
    if keeper is None:
        keeper = min(starters, key=place)
    outfield = sorted((p for p in starters if p is not keeper), key=lambda p: (depth(role[id(p)]), place(p)))
    try:
        counts = [int(n) for n in (formation or '').split('-') if n]
    except ValueError:
        counts = []
    if sum(counts) != len(outfield) or len(counts) > LINES:
        counts = [len(outfield)] if len(outfield) <= PER_LINE else [4, 4, 2][:LINES]
    found, at = [[keeper]], 0
    for count in counts:
        found.append(outfield[at:at + count])
        at += count
    found[-1].extend(outfield[at:])

    def player(p):
        mark = (marks or {}).get(player_key(p.get('athlete'))) or {}
        return {'no': str(p.get('jersey') or ''), 'name': player_name(p.get('athlete') or {}),
                'goals': mark.get('goals', ''), 'card': mark.get('card', ''),
                'sub': mark.get('sub') or ('Came off' if came_off(p) else '')}
    return [[player(p) for p in sorted(line, key=lambda p: across(role[id(p)]))][:PER_LINE]
            for line in found]


def stat_values(team):
    values = {s.get('name'): s.get('displayValue') for s in team.get('statistics') or []}
    try:
        values['passAccuracy'] = str(round(100 * float(values['accuratePasses']) / float(values['totalPasses'])))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    try:
        values['possessionPct'] = str(round(float(values['possessionPct'])))
    except (KeyError, TypeError, ValueError):
        pass
    return values


def stats(boxscore, home_id, away_id):
    """[{'label', 'home', 'away', 'away_share', 'home_rest'}]: the away side's
    share as a percentage of the two together, and the rest of the home
    side's bar (the skin's bars)."""
    teams = {str((t.get('team') or {}).get('id')): stat_values(t) for t in (boxscore or {}).get('teams') or []}
    home, away = teams.get(home_id), teams.get(away_id)
    if not home or not away:
        return []
    found = []
    for name, label, unit in STATS:
        if home.get(name) in (None, '') or away.get(name) in (None, ''):
            continue
        try:
            a, b = float(home[name]), float(away[name])
        except ValueError:
            continue
        total = a + b
        found.append({'label': label, 'home': home[name] + unit, 'away': away[name] + unit,
                      'away_share': str(round(100 * b / total)) if total else '0',
                      # The home bar fills from the middle: the skin draws its rest from the left.
                      'home_rest': str(100 - round(100 * a / total)) if total else '100'})
    return found


def wall_seconds(stamp):
    """ESPN's time of a moment ('2026-08-23T15:36:04Z', a key event's
    wallclock: to the second, where stamp_seconds' kick-offs have minutes)
    as epoch seconds, or 0."""
    import calendar
    found = re.match(r'(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d))?', stamp or '')
    if not found:
        return 0
    try:
        return calendar.timegm(tuple(int(part or 0) for part in found.groups()))
    except (ValueError, OverflowError):
        return 0


def timeline(key_events, home_id, most=EVENTS):
    """Goals, cards and substitutions: [{'minute', 'side' ('home'/'away'),
    'kind' ('goal', 'yellow', 'red', 'sub'), 'text', 'who' (the player's
    name), 'keys' (the players', player_key: a substitution's on, then off),
    'at' (when, epoch seconds; 0 if ESPN didn't say)}]. An own goal is the
    side's it counts for (ESPN's team for it). most: None for all of them."""
    found = []
    for event in key_events or []:
        kind_text = ((event.get('type') or {}).get('text') or '')
        if GOAL.search(kind_text) and 'missed' not in kind_text.lower():
            kind = 'goal'
        elif kind_text == 'Yellow Card':
            kind = 'yellow'
        elif kind_text in ('Red Card', 'Second Yellow Card'):
            kind = 'red'
        elif kind_text == 'Substitution':
            kind = 'sub'
        else:
            continue
        team = event.get('team') or {}
        names = [((p.get('athlete') or {}).get('displayName') or '') for p in event.get('participants') or []]
        if kind == 'sub' and len(names) >= 2:
            text = '%s on, %s off' % (names[0], names[1])
        elif kind == 'goal' and 'own' in kind_text.lower():
            text = '%s (own goal)' % (names[0] if names else '')
        elif kind == 'goal' and 'penalty' in kind_text.lower():
            text = '%s (penalty)' % (names[0] if names else '')
        else:
            text = names[0] if names else kind_text
        found.append({'minute': ((event.get('clock') or {}).get('displayValue') or ''),
                      'side': 'home' if str(team.get('id')) == home_id else 'away', 'kind': kind, 'text': text,
                      'who': names[0] if names else '',
                      'keys': [player_key(p.get('athlete')) for p in event.get('participants') or []],
                      'at': wall_seconds(event.get('wallclock'))})
    return found[:most]


def kick_off(stamp):
    """ESPN's '2026-12-12T15:00Z' as 'Sat 12 Dec  ·  15:00', in local time."""
    from .sportshub import stamp_seconds
    seconds = stamp_seconds(stamp)
    return dates.kick_off(seconds) if seconds else ''


def day(stamp):
    """ESPN's '2026-12-12T15:00Z' as '12 Dec', '12 Dec 2025' in another year."""
    from .sportshub import stamp_seconds
    seconds = stamp_seconds(stamp)
    return dates.day_month(seconds, year_unless=time.time()) if seconds else ''


def side_score(game):
    """The home side's goals first, as everywhere (ESPN's score puts the
    winner's first)."""
    home, away = game.get('homeTeamScore'), game.get('awayTeamScore')
    if home is None or away is None:
        return (game.get('score') or '').replace('-', ' – ')
    return '%s – %s' % (home, away)


def form(last_five, team_id):
    """A side's last results, latest first: date, H or A, the opponent and
    badge, the score from the side's view and W/D/L."""
    games = next((t.get('events') or [] for t in last_five or []
                  if str((t.get('team') or {}).get('id')) == team_id), [])
    rows = []
    for game in sorted(games, key=lambda g: g.get('gameDate') or '', reverse=True)[:FORM]:
        opponent = game.get('opponent') or {}
        rows.append({'date': day(game.get('gameDate')), 'where': 'H' if game.get('atVs') == 'vs' else 'A',
                     'opponent': opponent.get('displayName') or '',
                     'badge': logo(opponent.get('logo') or game.get('opponentLogo')),
                     'score': side_score(game), 'outcome': game.get('gameResult') or ''})
    return rows


def meetings(series, home_id):
    """The two sides' last meetings, latest first, and who leads: a line
    such as "Brentford 3 wins, Newcastle 2, 0 draws"."""
    series = next((s for s in series or [] if s.get('type') == 'head-to-head'), None) or {}
    rows, wins = [], {}
    names = {}
    for event in sorted(series.get('events') or [], key=lambda e: e.get('date') or '', reverse=True):
        sides = {c.get('homeAway'): c for c in event.get('competitors') or []}
        home, away = sides.get('home') or {}, sides.get('away') or {}
        if (event.get('statusType') or {}).get('state', event.get('status')) != 'post':
            continue
        for side in (home, away):
            team = side.get('team') or {}
            names[str(team.get('id'))] = team.get('displayName') or ''
            if side.get('winner'):
                wins[str(team.get('id'))] = wins.get(str(team.get('id')), 0) + 1
        if not any(side.get('winner') for side in (home, away)):
            wins['draw'] = wins.get('draw', 0) + 1
        if len(rows) < MEETINGS:
            rows.append({'line': '%s  ·  %s' % (day(event.get('date')),
                                                re.sub(r'^(\d{4}-\d{2} )?(English )?', '',
                                                       event.get('competitionName') or '')),
                         'home': (home.get('team') or {}).get('displayName') or '',
                         'away': (away.get('team') or {}).get('displayName') or '',
                         'home_badge': logo((home.get('team') or {}).get('logo')),
                         'away_badge': logo((away.get('team') or {}).get('logo')),
                         'score': '%s – %s' % (home.get('score') or '0', away.get('score') or '0')})
    if not rows:
        return '', []
    away_id = next((i for i in names if i != home_id), '')
    won = lambda n: '1 win' if n == 1 else '%d wins' % n  # noqa: E731
    draws = wins.get('draw', 0)
    return '  ·  '.join(('Last %d meetings' % sum(wins.values()), '%s %s' % (names.get(home_id, ''), won(wins.get(home_id, 0))),
                         '%s %s' % (names.get(away_id, ''), won(wins.get(away_id, 0))),
                         '1 draw' if draws == 1 else '%d draws' % draws)), rows


def table(standings, team_ids):
    """The league table around the two sides: each side's row and its
    neighbours', at most TABLE rows, in order."""
    for group in (standings or {}).get('groups') or []:
        entries = ((group.get('standings') or {}).get('entries')) or []
        ids = [str(e.get('id')) for e in entries]
        mine = [ids.index(i) for i in team_ids if i in ids]
        if not mine:
            continue
        keep = sorted({n for m in mine for n in (m - 1, m, m + 1) if 0 <= n < len(entries)})
        while len(keep) > TABLE:
            keep.remove(max((n for n in keep if n not in mine), key=lambda n: min(abs(n - m) for m in mine)))
        rows = []
        for n in keep:
            entry = entries[n]
            stats = {x.get('name'): x.get('displayValue') for x in entry.get('stats') or []}
            rows.append({'rank': stats.get('rank') or str(n + 1), 'name': entry.get('team') or '',
                         'badge': logo(((entry.get('logo') or [{}])[0]).get('href')),
                         'played': stats.get('gamesPlayed', ''), 'won': stats.get('wins', ''),
                         'drawn': stats.get('ties', ''), 'lost': stats.get('losses', ''),
                         'gd': stats.get('pointDifferential', ''), 'points': stats.get('points', ''),
                         'mine': '1' if n in mine else ''})
        name = group.get('header') or standings.get('header') or ''
        return re.sub(r'^English | Standings$', '', name), rows
    return '', []


def team_news(answer):
    """The Fantasy Premier League's player list as each club's absences:
    {'NEW': [{'name', 'status' ('out' or 'doubt'), 'text'}]}, out first, then
    the least likely to play. Kept small: the list is nearly 2 MB."""
    clubs = {t.get('id'): t.get('short_name') for t in (answer or {}).get('teams') or []}
    found = {}
    for player in (answer or {}).get('elements') or []:
        status = NEWS_STATUS.get(player.get('status'))
        club = clubs.get(player.get('team'))
        if not status or not club:
            continue
        chance = player.get('chance_of_playing_next_round')
        found.setdefault(club, []).append({
            'name': player.get('web_name') or '', 'status': status, 'text': (player.get('news') or '').strip(),
            'order': (status != 'out', chance if isinstance(chance, int) else 0, player.get('web_name') or '')})
    for club, players in found.items():
        players.sort(key=lambda p: p.pop('order'))
    found['clubs'] = sorted(set(clubs.values()))
    return found


def news_values(news, abbreviations):
    """silokodi.mc.news.* for the two sides (abbreviations: (home, away),
    ESPN's): news.<side> is '1' when it's a Premier League club (the list
    has its news, if any); news.<side>.<n>.name/status/text."""
    out = {}
    for side, abbreviation in zip(('home', 'away'), abbreviations):
        club = FPL_CLUBS.get(abbreviation, abbreviation)
        known = bool(news) and club in (news.get('clubs') or [])
        players = (news.get(club) or [])[:NEWS] if known else []
        out['news.' + side] = '1' if known else ''
        for n in range(1, NEWS + 1):
            player = players[n - 1] if n <= len(players) else {}
            for field in ('name', 'status', 'text'):
                out['news.%s.%d.%s' % (side, n, field)] = player.get(field, '')
            # "Knee injury - Expected back 19 Dec": the skin's dot between.
            out['news.%s.%d.text' % (side, n)] = out['news.%s.%d.text' % (side, n)].replace(' - ', '  ·  ')
    return out


def summary_values(answer):
    """Every silokodi.mc.* value from ESPN's summary of a match."""
    header = (answer or {}).get('header') or {}
    competition = (header.get('competitions') or [{}])[0]
    sides = {c.get('homeAway'): c for c in competition.get('competitors') or []}
    home, away = sides.get('home') or {}, sides.get('away') or {}
    home_id, away_id = str((home.get('team') or {}).get('id')), str((away.get('team') or {}).get('id'))
    status = competition.get('status') or {}
    state = (status.get('type') or {}).get('state') or 'pre'
    rosters = {str((r.get('team') or {}).get('id')): r for r in answer.get('rosters') or []}
    key_events = answer.get('keyEvents') or []
    league = header.get('league') or {}
    from .sportshub import stamp_seconds
    out = {'state': state, 'competition': league.get('abbreviation') or league.get('name') or '',
           'when': kick_off(competition.get('date')),
           'kickoff': str(stamp_seconds(competition.get('date')) or ''),  # for due()
           'venue': (((answer.get('gameInfo') or {}).get('venue') or {}).get('fullName') or ''),
           'status': ('Full time' if state == 'post' else
                      (status.get('displayClock') or (status.get('type') or {}).get('shortDetail') or '') if state == 'in'
                      else 'Kick-off ' + kick_off(competition.get('date')).split('·')[-1].strip()),
           'score': '%s – %s' % (home.get('score') or '0', away.get('score') or '0') if state != 'pre' else ''}
    everything = timeline(key_events, home_id, None)
    names = names_of(rosters.values())
    marks = on_the_pitch(everything, names)
    colours = dict(zip(('home', 'away'), club_colours(home.get('team'), away.get('team'))))
    has_lineup = {}
    for side, record, team_id in (('home', home, home_id), ('away', away, away_id)):
        team = record.get('team') or {}
        roster = rosters.get(team_id) or {}
        out[side] = team.get('shortDisplayName') or team.get('displayName') or ''
        out[side + '_badge'] = logo(((team.get('logos') or [{}])[0]).get('href'))
        out[side + '_formation'] = roster.get('formation') or ''
        out[side + '_colour'], out[side + '_ink'] = 'FF' + colours[side], ink_on(colours[side])
        for n, line in enumerate(packed(told(everything, side, 'goal', names)), 1):
            out['%s_scorers.%d' % (side, n)] = line
        out[side + '_reds'] = '  ·  '.join(told(everything, side, 'red', names))
        found = lines(roster.get('roster'), roster.get('formation'), marks)
        has_lineup[side] = bool(found)
        out[side + '_lines'] = str(len(found) - 1) if found else ''  # the outfield lines: the skin spaces them
        for line in range(LINES + 1):
            players = found[line] if line < len(found) else []
            for n in range(1, PER_LINE + 1):
                player = players[n - 1] if n <= len(players) else {}
                for field in PLAYER_FIELDS:
                    out['%s.%d.%d.%s' % (side, line, n, field)] = player.get(field, '')
    rows = stats(answer.get('boxscore'), home_id, away_id)
    for n in range(1, len(STATS) + 1):
        row = rows[n - 1] if n <= len(rows) else {}
        for field in ('label', 'home', 'away', 'away_share', 'home_rest'):
            out['stat.%d.%s' % (n, field)] = row.get(field, '')
    events = everything[:EVENTS]
    for n in range(1, EVENTS + 1):
        event = events[n - 1] if n <= len(events) else {}
        for field in ('minute', 'side', 'kind', 'text'):
            out['ev.%d.%s' % (n, field)] = event.get(field, '')
        # OK on the row plays the match from it (moments.from_centre); not before kick-off.
        out['ev.%d.at' % n] = str(event['at']) if event.get('at') and state != 'pre' else ''
    for side, team_id in (('home', home_id), ('away', away_id)):
        rows = form(answer.get('lastFiveGames'), team_id)
        for n in range(1, FORM + 1):
            row = rows[n - 1] if n <= len(rows) else {}
            for field in ('date', 'where', 'opponent', 'badge', 'score', 'outcome'):
                out['form.%s.%d.%s' % (side, n, field)] = row.get(field, '')
    out['h2h'], rows = meetings(answer.get('seasonseries'), home_id)
    for n in range(1, MEETINGS + 1):
        row = rows[n - 1] if n <= len(rows) else {}
        for field in ('line', 'home', 'away', 'home_badge', 'away_badge', 'score'):
            out['h2h.%d.%s' % (n, field)] = row.get(field, '')
    # The Lineups tab shows its pitch on the home side's (the away side's comes with it).
    out['home_lineup'] = '1' if has_lineup['home'] else ''
    out['lineups_out'] = '1' if has_lineup['home'] and has_lineup['away'] else ''
    out['tbl'], rows = table(answer.get('standings'), (home_id, away_id))
    for n in range(1, TABLE + 1):
        row = rows[n - 1] if n <= len(rows) else {}
        for field in ('rank', 'name', 'badge', 'played', 'won', 'drawn', 'lost', 'gd', 'points', 'mine'):
            out['tbl.%d.%s' % (n, field)] = row.get(field, '')
    return out


def publish(event_id=None):
    """Fetch and set the match's values (the one open, by default): ESPN's
    summary, or None if ESPN didn't answer."""
    from .sportshub import fetch
    event_id = event_id or kodi.get_property('mc.event')
    if not event_id:
        return False
    answer = fetch(SUMMARY, event=event_id)
    if not answer or not answer.get('header'):
        return None
    found = summary_values(answer)
    try:
        found.update(news_values(fpl_news() if found['state'] == 'pre' else None, abbreviations(answer)))
    except Exception as error:  # Team news says there's none
        kodi.log_warning('Match centre: team news: %s' % error)
    for key, value in found.items():
        if kodi.get_property('mc.' + key) != value:
            kodi.set_property('mc.' + key, value)
    return answer


def offer_highlights(answer, kept=None):
    """A finished match's highlights kept by the playlist server: the centre's
    button plays them (silokodi.mc.play, and mc.highlights for its label).
    Whether it has them."""
    from . import highlights
    from .sportshub import stamp_seconds, team_words
    competition = (((answer or {}).get('header') or {}).get('competitions') or [{}])[0]
    sides = {c.get('homeAway'): c.get('team') or {} for c in competition.get('competitors') or []}
    kickoff = stamp_seconds(competition.get('date'))
    if not kickoff or not sides.get('home') or not sides.get('away'):
        return False
    item = highlights.find(highlights.listing() if kept is None else kept, team_words(sides['home']),
                           team_words(sides['away']), kickoff)
    if not item:
        return False
    kodi.set_property('mc.highlights', item['id'])
    kodi.set_property('mc.play', highlights.play_url(item['id']))
    return True


def offer_goals(sets=None):
    """The open match's goals the playlist server keeps (its goals.py): the
    centre's Goals in a row (silokodi.mc.goals: how many, mc.goals_play: the
    plugin call), back to the match live after them while it's on. Again at
    each of the service's turns while it's on (refresh). Whether it has any."""
    from . import highlights
    event_id = kodi.get_property('mc.event')
    goals = highlights.kept_goals(event_id, sets)
    back = live_channel() if kodi.get_property('mc.state') == 'in' else ''
    for key, value in (('goals', str(len(goals)) if goals else ''),
                       ('goals_play', highlights.goals_url(event_id, back) if goals else '')):
        if kodi.get_property('mc.' + key) != value:
            kodi.set_property('mc.' + key, value)
    return bool(goals)


def live_channel():
    """The channel the open match is on now (its fixture card's Watch: one
    channel's id, or the first of several), or ''."""
    from urllib.parse import parse_qs, urlsplit
    if kodi.get_property('mc.live') != '1':
        return ''
    query = parse_qs(urlsplit(kodi.get_property('mc.play')).query)
    first = ((query.get('id') or query.get('ids') or [''])[0]).split(',')[0]
    return first if first.isdigit() else ''


def refresh():
    """The service's turn for the open centre (due): ESPN's values, then the goals kept since."""
    if publish() and kodi.get_property('mc.state') in ('in', 'post'):
        offer_goals()


def due(slow_turn, now=None):
    """Whether the service asks again for the open centre at one of its turns (every
    30 s): each while the match is on; before kick-off, from NEAR before it, only the
    slow ones (slow_turn). Never once it's over, nor for one far off."""
    state = kodi.get_property('mc.state')
    if state == 'in':
        return True
    if state != 'pre' or not slow_turn:
        return False
    kickoff = kodi.get_property('mc.kickoff')
    return kickoff.isdigit() and int(kickoff) - (now or time.time()) <= NEAR


def abbreviations(answer):
    """The two sides' ESPN abbreviations: (home, away)."""
    competition = (((answer or {}).get('header') or {}).get('competitions') or [{}])[0]
    sides = {c.get('homeAway'): (c.get('team') or {}).get('abbreviation') or '' for c in competition.get('competitors') or []}
    return sides.get('home', ''), sides.get('away', '')


def fpl_news():
    """team_news(), kept in the Sports page's store for FPL_TTL."""
    import os
    from .sportshub import CACHE, Store
    store = Store(os.path.join(kodi.profile_dir(), CACHE), int(time.time()))
    news = store.answer('fpl.news', FPL_TTL, FPL, team_news)
    store.keep()
    return news


def open_match(event_id, card=''):
    """The match centre for ESPN's event: its values, then the window.
    card: the Sports page's fixture card it's opened from ('fx.2',
    the hub's values), whose OK (watch, or set or remove the reminder) the
    centre's button runs."""
    import xbmc
    kodi.set_property('mc.event', event_id)
    for field in ('play', 'live', 'reminded', 'start'):
        kodi.set_property('mc.' + field, kodi.get_property('hub.%s.%s' % (card, field)) if card else '')
    for field in ('highlights', 'goals', 'goals_play'):
        kodi.set_property('mc.' + field, '')
    started = time.time()
    answer = publish(event_id)
    if not answer:
        kodi.notify('Couldn\'t reach ESPN for this match. Try again later.')
        return
    if kodi.get_property('mc.state') == 'post' and not kodi.get_property('mc.play'):
        offer_highlights(answer)
    if kodi.get_property('mc.state') in ('in', 'post'):
        offer_goals()
    kodi.log('Match centre: %s in %.1f s' % (event_id, time.time() - started))
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)


def centre_url(event_id, card=''):
    """The plugin call opening the match's centre (card: the fixture's)."""
    if not event_id:
        return ''
    return '%s?mode=match_centre&event=%s%s' % (PLUGIN, event_id, '&card=%s' % card if card else '')
