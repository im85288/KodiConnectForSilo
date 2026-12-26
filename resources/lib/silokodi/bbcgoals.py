# -*- coding: utf-8 -*-
"""The BBC's live football scores, for a goal's alert (tilegoals.py): its
scorers' lists have a goal well before ESPN does (32 to 47 s after it,
measured, where ESPN took 55 to 100), so before a picture some way behind
shows it.

One answer has every match of a day in the competitions the BBC covers
(30 KB); one competition's is 2 KB and comes some 5 seconds fresher
(measured), so the first is only for which competition a match is in. Either
can be asked every 5 seconds. They say a goal's minute, not its time. A new
goal is a 'goal-unconfirmed' entry of its own at first, with its scorer and
minute; 30 to 60 s later, as the score changes, it's among its scorer's
'goal' entries. The first is the soonest, so both count. Checked
against ESPN's on 53 matches (172 goals): the same sides, minutes and scores
for all."""
import re
import time

from . import sportshub

SCORES = 'https://web-cdn.api.bbci.co.uk/wc-poll-data/container/sport-data-scores-fixtures'
FOOTBALL = 'urn:bbc:sportsdata:football:tournament-collection:collated'  # every competition's
NEAR = 3600  # seconds the two may differ on a match's kick-off (the clubs' women's match may be the same day)
MINUTE = re.compile(r"(\d+)'(?:\+(\d+))?")
SPARE = 2  # seconds the two can differ on when a minute was over
GOALS = ('goal', 'goal-unconfirmed')
KINDS = {'Own Goal': ' (own goal)', 'Penalty': ' (penalty)'}


def minute_of(text):
    """A goal's minute, "50'" or "45'+2", as (its period: 1 and 2 the halves, 3 and
    4 extra time's; its minute, added time counted on), or None."""
    found = MINUTE.match(text or '')
    if not found:
        return None
    minute = int(found.group(1))
    return 1 + sum(minute > last for last in (45, 90, 105)), minute + int(found.group(2) or 0)


def day(seconds):
    return time.strftime('%Y-%m-%d', time.gmtime(seconds))


def ask(kickoffs, now, competitions=(FOOTBALL,)):
    """The BBC's matches in these competitions around these kick-offs (epoch
    seconds), or None without an answer. The parameters are in the order the
    BBC's own page has them: its answer then comes fresh from their cache."""
    if not kickoffs:
        return None
    found = None
    for competition in competitions:
        answer = sportshub.fetch(SCORES, selectedEndDate=day(max(kickoffs) + 3600),
                                 selectedStartDate=day(min(kickoffs)), todayDate=day(now), urn=competition)
        if answer and 'eventGroups' in answer:
            parts = [part for group in answer['eventGroups'] or [] for part in group.get('secondaryGroups') or []]
            found = (found or []) + [event for part in parts for event in part.get('events') or []]
    return found


def find(events, match):
    """The BBC's entry for a match (moments.match_moments()'s), or None if it isn't among events."""
    found = {event.get('id'): event for event in events or [] if is_match(event, match)}
    return list(found.values())[0] if len(found) == 1 else None


def competition_of(event):
    """What to ask for a match's competition alone, or '' if the entry doesn't say."""
    return (event.get('tournament') or {}).get('urn') or ''


def goals_of(event, match):
    """The goals in the BBC's entry for a match (find()'s), in the order scored, as
    match_moments()'s are, but 'at' is the latest it can have been by its
    minute (0 when its half's start isn't known)."""
    from .moments import scorer
    goals = []
    for side in ('home', 'away'):
        players = [player for player in (event.get(side) or {}).get('actions') or []
                   if player.get('actionType') in GOALS]
        listed = set()
        for player in sorted(players, key=lambda player: GOALS.index(player['actionType'])):
            who = player.get('playerName') or ''
            for goal in player.get('actions') or []:
                minute = (goal.get('timeLabel') or {}).get('value') or ''
                again = player['actionType'] != 'goal' and (who, minute) in listed  # confirmed, and not yet taken out
                listed.add((who, minute))
                if minute_of(minute) and not again:
                    goals.append({
                        'at': minute_over(minute, match), 'side': side,
                        'minute': minute.rstrip("'") + "'",  # added time's as ESPN has it: "45'+2'"
                        'text': scorer({'who': who, 'text': who + KINDS.get(goal.get('type'), '')}) or 'Goal'})
    goals.sort(key=lambda goal: minute_of(goal['minute']))
    scored = {'home': 0, 'away': 0}
    for goal in goals:
        scored[goal['side']] += 1
        goal.update(nth=scored[goal['side']], score=sportshub.score_text(scored['home'], scored['away']))
    return goals


def minute_over(minute, match):
    """When a goal's minute was over ("50'" is 49:00 to 49:59), or 0 if its half's start isn't known."""
    half, played = minute_of(minute)
    start = match.get({1: 'kick_off', 2: 'second_half'}.get(half)) or 0
    return start + played * 60 - (45 * 60 if half == 2 else 0) + SPARE if start else 0


def is_match(event, match):
    start = sportshub.stamp_seconds(event.get('startDateTime'))
    if not start or abs(start - (match.get('kickoff') or 0)) > NEAR:
        return False
    return all(sportshub.words(' '.join((event.get(side) or {}).get(name) or '' for name in ('fullName', 'shortName')))
               & set(match.get(side + '_words') or ()) for side in ('home', 'away'))
