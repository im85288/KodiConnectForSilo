# -*- coding: utf-8 -*-
"""Goals on Multiview's other tiles: a goal in the match on a tile you
aren't listening to shows on that tile, just before it's in the picture if
it can, so you can move over (the sound follows the focus) and see it.

- A tile's match: its programme (the playlist server's 'now' and 'started'
  for the channel) as Match Moments finds it in ESPN's day (moments.event:
  both sides named, kicking off in the programme). So football only, and a
  programme that names both sides, not Goal Rush.
- While the page shows the picture, the BBC's scores (bbcgoals.py) are asked
  every EVERY seconds: they list a goal soonest, usually before a picture
  this far behind shows it. Its tile then says there's a goal to see (AHEAD),
  not whose. The scorer and the score follow once it's sure to have been in
  the picture: BEHIND after ESPN's time for it, or, until ESPN has it, after
  the end of the BBC's minute for it (or after the BBC listed it, if that's
  sooner). A goal the BBC takes back (GONE) goes from its tile.
- ESPN is the backup, for a match the BBC hasn't got and a goal it's late
  with: its scoreboard of each tile's match (2 KB) is asked as often, as it
  lists a goal before the summary does. The summary (30 KB) gives what it can't: when each half began, so
  when its goals were, and the time of one in added time (kept in memory:
  moments.json isn't written each time). ESPN lists a goal about a minute
  after it, often once it's been in the picture some seconds. A goal not
  seen before waits for ESPN's time for it plus BEHIND, when the picture
  shows it (measured), then shows on the tile showing that match for SHOW
  seconds: not on the tile heard (you've seen it), nor a goal ESPN reports
  over LATE seconds after it. What a match had scored when its tile was
  first looked at isn't news, nor what it scored while the page was away.
  Moving to the tile takes its strip away: you're there for the picture.
- Home properties for Skyline (build_multiview.py), each tile's
  silokodi.mv.<n>.goal (AHEAD, then the scorer and minute: "Gibbs-White 83'"),
  .goalscore (the score after it, the scoring side in bold: "[B]NFO[/B]
  2 – 1 EVE") and .goalnew (its first FLASH seconds: the tile's edge
  pulses).
"""
import threading
import time

from . import kodi

EVERY = 5           # seconds between asks of the BBC and ESPN's scoreboards while the page shows the picture
BBC_AGAIN = 30      # ... of the BBC after it didn't answer
GONE = 15           # seconds a goal is off the BBC's list before it's taken back (an old answer can come between)
AHEAD = 'Watch it here'  # a tile's strip until its goal has been in the picture
BRIEF = 3           # ... unless that's within these seconds: the scorer alone, then
LIST_EVERY = 60     # ... of a match's summary, when its scoreboard answers
LIST_ALONE = 20     # ... and when it doesn't
SAME = 30           # seconds between two times for one goal (the scoreboard's and the summary's: a second)
BEHIND = 48         # seconds the provider's picture runs behind ESPN's time for a goal
SHOW = 20           # seconds a goal shows on its tile
FLASH = 4           # seconds its tile's edge pulses first
LATE = 150          # seconds after its time a goal is still shown (ESPN can be slow to list one)
LONGEST = 4 * 3600  # seconds a programme can run (the server's list has its start, not its end)
MISS_AGAIN = 600    # seconds before a match programme ESPN didn't know is looked up again
TILES = 4           # multiview.MOST
FIELDS = ('goal', 'goalscore', 'goalnew')


def goal_line(goal):
    """The scorer and the minute: "Gibbs-White 83'", "Burn (og) 55'"."""
    return ' '.join(part for part in (goal.get('text') or 'Goal', goal.get('minute') or '') if part)


def score_line(match, goal):
    """The score after a goal between the sides' short names, the scorers'
    in bold: "[B]NFO[/B]  2 – 1  EVE"; the score alone without them."""
    home, away = match.get('home_abbr') or '', match.get('away_abbr') or ''
    if not (home and away):
        return goal.get('score') or ''
    if goal.get('side') == 'home':
        home = '[B]%s[/B]' % home
    elif goal.get('side') == 'away':
        away = '[B]%s[/B]' % away
    return '%s  %s  %s' % (home, goal.get('score') or '', away)


class TileGoals(object):
    """The tiles' goal strips. Multiview's thread calls tick() and clear();
    look() asks ESPN on a thread of its own."""

    def __init__(self):
        self.lock = threading.Lock()
        self.matches = {}    # (channel key, title, started) -> (ESPN's id or '', when looked up; None: never again)
        self.lists = {}      # ESPN's id -> (its summary's moments, when it was asked)
        self.seen = {}       # ESPN's id -> the times of its goals seen
        self.timed = {}      # ESPN's id -> those goals as (side, the side's nth)
        self.listed = {}     # ESPN's id -> the BBC's count of each side's goals, 'less': since when it's been lower
        self.early = {}      # (ESPN's id, side, nth) -> a goal the BBC had first, as it is in pending
        self.leagues = {}    # ESPN's id -> (the BBC's competition for it, '' if it hasn't got it; when looked up)
        self.bbc_again = 0   # when the BBC may be asked again after a failure
        self.pending = []    # goals waiting for the picture: {'due', 'event', 'goal', 'match'}; the BBC's: 'early', ...
        self.shown = {}      # tile (from 1) -> [until, its edge's pulse until (0: over)]
        self.keys = []       # the tiles' channels at the last tick
        self.looked = 0      # when ESPN was last asked
        self.looking = False
        self.clear()

    def clear(self):
        """The page has gone (or the service starts): no strips, and nothing
        kept, so what's scored while it's away isn't news when it's back."""
        self.take_away(range(1, TILES + 1))
        with self.lock:
            self.matches, self.lists, self.seen, self.pending = {}, {}, {}, []
            self.timed, self.listed, self.early, self.leagues = {}, {}, {}, {}
        self.keys, self.looked, self.bbc_again = [], 0, 0

    def tick(self, tiles, heard, live, now=None):
        """The page shows (each turn of Multiview's thread): while the picture
        is up (live), ESPN asked in the background every EVERY seconds and the
        goals whose time has come shown; strips past their time taken away.
        tiles: multiview.tiles_of()'s, in the picture's order; heard: the tile
        heard (from 1), 0 for none."""
        now = time.time() if now is None else now
        keys = [tile.get('key') for tile in tiles]
        if keys != self.keys:
            self.take_away(list(self.shown))  # other channels, or another order: the strips were theirs
            self.keys = keys
        if heard in self.shown:
            self.take_away([heard])  # you've moved over to it
        if live and tiles and not self.looking and now - self.looked >= EVERY:
            self.looking, self.looked = True, now
            kodi.background('multiview-goals', self.look, [dict(tile) for tile in tiles])
        if live:
            self.show_due(tiles, heard, now)
        self.expire(now)

    # ----- the BBC and ESPN (look()'s thread) -----

    def look(self, tiles, now=None):
        """Each tile's match's goals; the new ones wait for their time."""
        try:
            now = time.time() if now is None else now
            events = []
            for tile in tiles:
                event_id = self.match(tile, now)
                if event_id and event_id not in events:  # one ESPN knows; one on two channels, once
                    events.append(event_id)
            self.look_early(events, now)
            for event_id in events:
                self.look_at(event_id, now)
        finally:
            self.looking = False

    def look_early(self, events, now):
        """The BBC's goals in the matches that are on (once ESPN's summary has
        given their sides and kick-offs): all of football's list the first time,
        for each match's competition, then only those competitions'."""
        matches = {event_id: self.lists[event_id][0] for event_id in events if event_id in self.lists}
        matches = {event_id: found for event_id, found in matches.items()
                   if found.get('state') != 'post' and 0 < (found.get('kickoff') or 0) <= now}
        if not matches or now < self.bbc_again:
            return
        from . import bbcgoals
        unknown = [event_id for event_id in matches if event_id not in self.leagues or (
            not self.leagues[event_id][0] and now - self.leagues[event_id][1] >= MISS_AGAIN)]
        leagues = [bbcgoals.FOOTBALL] if unknown else sorted({self.leagues[event_id][0] for event_id in matches} - {''})
        if not leagues:
            return
        answer = bbcgoals.ask([found['kickoff'] for found in matches.values()], now, leagues)
        if answer is None:
            self.bbc_again = now + BBC_AGAIN
            return
        for event_id, found in matches.items():
            event = bbcgoals.find(answer, found)
            if event_id in unknown:
                self.leagues[event_id] = (bbcgoals.competition_of(event) or bbcgoals.FOOTBALL if event else '', now)
            if event:
                self.note_early(event_id, found, bbcgoals.goals_of(event, found), now)

    def note_early(self, event_id, found, goals, now):
        """The BBC's goals in a match (bbcgoals.goals_of()'s): the first look
        keeps their count; after that a side's next goal, unless ESPN had it
        first, goes on its tile at once and waits to say whose it is."""
        new = []
        with self.lock:
            known = self.listed.get(event_id)
            first = known is None
            if first:
                known = self.listed[event_id] = {'home': 0, 'away': 0, 'less': {}}
            for side in ('home', 'away'):
                theirs = [goal for goal in goals if goal['side'] == side]
                if len(theirs) < known[side]:
                    if now - known['less'].setdefault(side, now) < GONE:
                        continue
                    for nth in range(len(theirs) + 1, known[side] + 1):
                        gone = self.early.pop((event_id, side, nth), None)
                        if gone and not gone['sure']:
                            gone['off'] = True
                            if gone not in self.pending:  # its scorer's up already
                                self.pending.append(gone)
                known['less'].pop(side, None)
                for goal in theirs[known[side]:]:
                    at = min(goal['at'] or now, now)  # the latest it can have gone in
                    if first or now - at > LATE or (side, goal['nth']) in self.timed.get(event_id, ()):
                        continue
                    waiting = {'due': at + BEHIND, 'event': event_id, 'goal': dict(goal, at=at), 'match': found,
                               'early': True, 'sure': False, 'off': False, 'strip': None}
                    self.early[(event_id, side, goal['nth'])] = waiting
                    self.pending.append(waiting)
                    new.append(waiting)
                known[side] = len(theirs)
        for waiting in new:
            kodi.log('Multiview: a goal in the BBC\'s list for match %s: %s, %s; whose, in %d s at most' % (
                event_id, goal_line(waiting['goal']), waiting['goal']['score'], max(0, waiting['due'] - now)))

    def look_at(self, event_id, now):
        """A match's goals: its scoreboard's each look; its summary's the first
        time, for a goal the scoreboard has no time for, and now and then."""
        from . import moments, sportshub
        from .matchcentre import BOARD, SUMMARY
        found, when = self.lists.get(event_id) or (None, 0)
        board = sportshub.fetch(BOARD % event_id)
        quick = moments.board_goals(board, found or {})
        untimed = quick and len(quick) > (found or {}).get('scored', 0) and not all(goal['at'] for goal in quick)
        if not found or untimed or now - when >= (LIST_ALONE if quick is None else LIST_EVERY):
            summary = sportshub.fetch(SUMMARY, event=event_id)
            if summary:
                found = moments.match_moments(summary)
                self.lists[event_id] = (found, now)
                quick = moments.board_goals(board, found)  # with the half's start, if it wasn't known
        if found:
            self.note(event_id, found, now, quick)

    def match(self, tile, now):
        """ESPN's id for the match a tile's programme shows, or '': looked up
        once a programme (a match ESPN didn't know, again after MISS_AGAIN)."""
        from .sportshub import SCORED_TITLE
        title, started = tile.get('now') or '', int(tile.get('started') or 0)
        if not title or not started:
            return ''
        key = (tile.get('key'), title, started)
        kept = self.matches.get(key)
        if kept and (kept[0] or kept[1] is None or now - kept[1] < MISS_AGAIN):
            return kept[0]
        if not SCORED_TITLE.search(title):
            self.matches[key] = ('', None)  # not a match ("A v B"): its title won't become one
            return ''
        from . import moments
        store = moments.open_store(now)
        try:
            found = moments.event(store, title, started, started + LONGEST)
        finally:
            moments.keep(store)
        self.matches[key] = (found, now)
        if found:
            kodi.log('Multiview: %s shows ESPN\'s match %s (%s)' % (tile.get('name') or tile.get('key'), found, title))
        return found

    def note(self, event_id, found, now, quick=None):
        """A look at a match (moments.match_moments()'s, and its scoreboard's
        goals: board_goals()'s): the first keeps what it has scored; after
        that each new goal waits for its time. One the BBC had first gets its
        time and scorer from here."""
        new = []
        with self.lock:
            first = event_id not in self.seen
            timed = self.timed[event_id] = set()  # as listed now: one taken back isn't
            seen = self.seen.setdefault(event_id, set())
            for goal in (found.get('goals') or []) + (quick or []):
                if not goal.get('at'):
                    continue  # no time for it (yet)
                timed.add((goal['side'], goal['nth']))
                if any(abs(goal['at'] - at) <= SAME for at in seen):
                    continue  # the other list's time for it is a second off
                seen.add(goal['at'])
                early = self.early.get((event_id, goal['side'], goal['nth']))
                if early:
                    early.update(due=goal['at'] + BEHIND, goal=goal, match=found, sure=True)
                elif not first and now - goal['at'] <= LATE:
                    self.pending.append({'due': goal['at'] + BEHIND, 'event': event_id, 'goal': goal, 'match': found})
                    new.append(goal)
        for goal in new:
            kodi.log('Multiview: a goal in ESPN\'s match %s: %s, %s; on its tile in %d s' % (
                event_id, goal_line(goal), goal.get('score') or '', max(0, goal['at'] + BEHIND - now)))

    # ----- the strips (Multiview's thread) -----

    def event_of(self, tile):
        """The match a tile shows, as look() found it ('' if none, or not looked up yet)."""
        key = (tile.get('key'), tile.get('now') or '', int(tile.get('started') or 0))
        return (self.matches.get(key) or ('', 0))[0]

    def showing(self, tiles, event_id):
        """The tiles (from 1) showing a match."""
        return [n for n, tile in enumerate(tiles, 1) if self.event_of(tile) == event_id]

    def show_ahead(self, waiting, tiles, heard, now):
        """A goal the BBC has, before it's sure to have been in the picture:
        its tile says there's one, not whose."""
        waiting['early'] = False  # said once
        showing = self.showing(tiles, waiting['event'])
        if not showing or heard in showing:
            return
        n = showing[0]
        self.take_away([n])
        kodi.set_property('mv.%d.goal' % n, AHEAD)
        kodi.set_property('mv.%d.goalnew' % n, '1')
        self.shown[n] = waiting['strip'] = [waiting['due'] + SHOW, now + FLASH]
        kodi.log('Multiview: a goal to see on tile %d' % n)

    def take_back(self, waiting):
        """A goal the BBC no longer lists: its strip goes too."""
        kodi.log('Multiview: goal %s taken back' % goal_line(waiting['goal']))
        self.take_away([n for n, strip in self.shown.items() if strip is waiting['strip']])

    def show_due(self, tiles, heard, now):
        with self.lock:
            off = [waiting for waiting in self.pending if waiting.get('off')]
            kept = [waiting for waiting in self.pending if not waiting.get('off')]
            due = [waiting for waiting in kept if waiting['due'] <= now]
            self.pending = [waiting for waiting in kept if waiting['due'] > now]
            ahead = [waiting for waiting in self.pending if waiting.get('early') and waiting['due'] - now > BRIEF]
        for waiting in off:
            self.take_back(waiting)
        for waiting in ahead:
            self.show_ahead(waiting, tiles, heard, now)
        for waiting in due:
            goal = waiting['goal']
            showing = self.showing(tiles, waiting['event'])
            if not showing or heard in showing or now - goal['at'] > LATE:
                kodi.log('Multiview: goal %s not shown: %s' % (goal_line(goal), 'its match has gone from the page'
                                                                if not showing else 'its tile is heard'
                                                                if heard in showing else 'too late'))
                continue
            n = showing[0]
            kodi.set_property('mv.%d.goal' % n, goal_line(goal))
            kodi.set_property('mv.%d.goalscore' % n, score_line(waiting['match'], goal))
            said = waiting.get('strip')
            flash = now + FLASH if not said else said[1] if self.shown.get(n) is said else 0  # its edge pulses once
            if flash:
                kodi.set_property('mv.%d.goalnew' % n, '1')
            else:
                kodi.clear_property('mv.%d.goalnew' % n)
            self.shown[n] = waiting['strip'] = [now + SHOW, flash]
            kodi.log('Multiview: goal on tile %d: %s, %s' % (n, goal_line(goal), goal.get('score') or ''))

    def expire(self, now):
        for n in list(self.shown):
            until, flash = self.shown[n]
            if now >= until:
                self.take_away([n])
            elif flash and now >= flash:
                kodi.clear_property('mv.%d.goalnew' % n)
                self.shown[n][1] = 0

    def take_away(self, tiles):
        for n in tiles:
            for field in FIELDS:
                kodi.clear_property('mv.%d.%s' % (n, field))
            self.shown.pop(n, None)
