# -*- coding: utf-8 -*-
"""Skyline's match centre (window 1187): one match from the Sports page's
Results or Fixtures (or its next match's Match preview). ESPN's summary of
the match gives:

- the header: the teams, their badges and formations, the competition, the
  day, the ground and how it stands (full time, the clock, kick-off); the
  score only once the viewer asks (the skin's Show score: silokodi.mc.shown);
- Lineups: each side's starting eleven in its formation's lines (the skin
  draws them on a pitch) and the substitutes who came on, with the minute;
- Stats: ten of ESPN's team stats, each side's share for the skin's bars;
- Timeline: cards and substitutions by minute; goals too, which the skin
  shows only with the score.

open_match() publishes the values (silokodi.mc.*) and opens the window; the
service republishes them while a live match's centre is open (publish)."""
import re
import time

from . import kodi

WINDOW = 1187
SUMMARY = 'https://site.api.espn.com/apis/site/v2/sports/soccer/all/summary'
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
LINES, PER_LINE, SUBS, EVENTS = 5, 5, 7, 24  # the skin's places
BADGE = 256
# The Stats section's rows: ESPN's stat, its label, and how it reads.
STATS = (('possessionPct', 'Possession', '%'), ('totalShots', 'Shots', ''), ('shotsOnTarget', 'On target', ''),
         ('wonCorners', 'Corners', ''), ('totalPasses', 'Passes', ''), ('passAccuracy', 'Pass accuracy', '%'),
         ('totalTackles', 'Tackles', ''), ('foulsCommitted', 'Fouls', ''), ('yellowCards', 'Yellow cards', ''),
         ('offsides', 'Offsides', ''))
GOAL = re.compile(r'goal|penalty - scored', re.I)


def logo(url, size=BADGE):
    from .sportshub import logo as small
    return small(url, size)


def depth(position):
    """How far up the pitch ESPN's position is (its formation then cuts the
    players into lines): defenders 1 .. strikers 5."""
    position = (position or '').upper()
    if position in ('F', 'CF', 'LF', 'RF', 'SS', 'ST'):
        return 5
    if position.startswith('CF-'):
        return 4.5
    if position.startswith('AM') or position in ('LW', 'RW'):
        return 4
    if position.startswith('DM'):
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


def player_name(athlete):
    return athlete.get('lastName') or (athlete.get('displayName') or '').split(' ')[-1]


def lines(roster, formation):
    """The starting eleven as lines, the goalkeeper's first, each from the
    team's left to its right: [[{'no', 'name', 'off'}]]; [] before ESPN has
    the lineup."""
    starters = [p for p in roster or [] if p.get('starter')]
    if len(starters) < 11:
        return []
    keeper = next((p for p in starters if (p.get('position') or {}).get('abbreviation') == 'G'), None)
    if keeper is None:
        keeper = min(starters, key=lambda p: int(p.get('formationPlace') or 99))
    outfield = sorted((p for p in starters if p is not keeper),
                      key=lambda p: depth((p.get('position') or {}).get('abbreviation')))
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
        return {'no': str(p.get('jersey') or ''), 'name': player_name(p.get('athlete') or {}),
                'off': '1' if p.get('subbedOut') else ''}
    return [[player(p) for p in sorted(line, key=lambda p: across((p.get('position') or {}).get('abbreviation')))][:PER_LINE]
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
    """[{'label', 'home', 'away', 'home_share', 'away_share'}]: the shares as
    percentages of the two together (the skin's bars)."""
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
                      'home_share': str(round(100 * a / total)) if total else '0',
                      'away_share': str(round(100 * b / total)) if total else '0',
                      # The home bar fills from the middle: the skin draws its rest from the left.
                      'home_rest': str(100 - round(100 * a / total)) if total else '100'})
    return found


def timeline(key_events, home_id):
    """Goals, cards and substitutions: [{'minute', 'side' ('home'/'away'),
    'kind' ('goal', 'yellow', 'red', 'sub'), 'text'}]."""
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
                      'side': 'home' if str(team.get('id')) == home_id else 'away', 'kind': kind, 'text': text})
    return found[:EVENTS]


def subs(roster, key_events, team_id):
    """The substitutes who came on, with the minute: [{'minute', 'name'}]."""
    minutes = {}
    for event in key_events or []:
        if ((event.get('type') or {}).get('text')) == 'Substitution' and str((event.get('team') or {}).get('id')) == team_id:
            athlete = ((event.get('participants') or [{}])[0].get('athlete') or {})
            minutes[athlete.get('displayName')] = ((event.get('clock') or {}).get('displayValue') or '')
    found = [{'minute': minutes.get((p.get('athlete') or {}).get('displayName'), ''),
              'name': player_name(p.get('athlete') or {})}
             for p in roster or [] if not p.get('starter') and p.get('subbedIn')]
    found.sort(key=lambda s: int(re.sub(r'\D.*', '', s['minute']) or 999))
    return found[:SUBS]


def kick_off(stamp):
    from .sportshub import stamp_seconds
    seconds = stamp_seconds(stamp)
    if not seconds:
        return ''
    local = time.localtime(seconds)
    return time.strftime('%a ', local) + str(local.tm_mday) + time.strftime(' %b  ·  %H:%M', local)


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
    out = {'state': state, 'competition': league.get('abbreviation') or league.get('name') or '',
           'when': kick_off(competition.get('date')),
           'venue': (((answer.get('gameInfo') or {}).get('venue') or {}).get('fullName') or ''),
           'status': ('Full time' if state == 'post' else
                      (status.get('displayClock') or (status.get('type') or {}).get('shortDetail') or '') if state == 'in'
                      else 'Kick-off ' + kick_off(competition.get('date')).split('·')[-1].strip()),
           'score': '%s – %s' % (home.get('score') or '0', away.get('score') or '0') if state != 'pre' else ''}
    for side, record, team_id in (('home', home, home_id), ('away', away, away_id)):
        team = record.get('team') or {}
        roster = rosters.get(team_id) or {}
        out[side] = team.get('shortDisplayName') or team.get('displayName') or ''
        out[side + '_badge'] = logo(((team.get('logos') or [{}])[0]).get('href'))
        out[side + '_formation'] = roster.get('formation') or ''
        found = lines(roster.get('roster'), roster.get('formation'))
        out[side + '_lineup'] = '1' if found else ''
        out[side + '_lines'] = str(len(found) - 1) if found else ''  # the outfield lines: the skin spaces them
        for line in range(LINES + 1):
            players = found[line] if line < len(found) else []
            for n in range(1, PER_LINE + 1):
                player = players[n - 1] if n <= len(players) else {}
                for field in ('no', 'name', 'off'):
                    out['%s.%d.%d.%s' % (side, line, n, field)] = player.get(field, '')
        came_on = subs(roster.get('roster'), key_events, team_id)
        for n in range(1, SUBS + 1):
            sub = came_on[n - 1] if n <= len(came_on) else {}
            for field in ('minute', 'name'):
                out['%s.sub.%d.%s' % (side, n, field)] = sub.get(field, '')
    rows = stats(answer.get('boxscore'), home_id, away_id)
    for n in range(1, len(STATS) + 1):
        row = rows[n - 1] if n <= len(rows) else {}
        for field in ('label', 'home', 'away', 'home_share', 'away_share', 'home_rest'):
            out['stat.%d.%s' % (n, field)] = row.get(field, '')
    events = timeline(key_events, home_id)
    for n in range(1, EVENTS + 1):
        event = events[n - 1] if n <= len(events) else {}
        for field in ('minute', 'side', 'kind', 'text'):
            out['ev.%d.%s' % (n, field)] = event.get(field, '')
    out['ev.count'] = str(len(events))
    out['stat.count'] = str(len(rows))
    return out


def publish(event_id=None):
    """Fetch and set the match's values (the one open, by default); False if
    ESPN didn't answer."""
    from .sportshub import fetch
    event_id = event_id or kodi.get_property('mc.event')
    if not event_id:
        return False
    answer = fetch(SUMMARY, event=event_id)
    if not answer or not answer.get('header'):
        return False
    for key, value in summary_values(answer).items():
        if kodi.get_property('mc.' + key) != value:
            kodi.set_property('mc.' + key, value)
    return True


def open_match(event_id, card=''):
    """The match centre for ESPN's event: its values, scores hidden, then the
    window. card: the Sports page's fixture card it's opened from ('fx.2',
    the hub's values), whose OK (watch, or set or remove the reminder) the
    centre's button runs."""
    import xbmc
    kodi.set_property('mc.event', event_id)
    kodi.set_property('mc.shown', '')
    for field in ('play', 'live', 'reminded', 'start'):
        kodi.set_property('mc.' + field, kodi.get_property('hub.%s.%s' % (card, field)) if card else '')
    started = time.time()
    if not publish(event_id):
        kodi.notify('Couldn\'t reach ESPN for this match. Try again later.')
        return
    kodi.log('Match centre: %s in %.1f s' % (event_id, time.time() - started))
    xbmc.executebuiltin('ActivateWindow(%d)' % WINDOW)


def centre_url(event_id, card=''):
    """The plugin call opening the match's centre (card: the fixture's)."""
    if not event_id:
        return ''
    return '%s?mode=match_centre&event=%s%s' % (PLUGIN, event_id, '&card=%s' % card if card else '')
