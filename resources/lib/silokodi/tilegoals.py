# -*- coding: utf-8 -*-
"""Goals on Multiview's other tiles: a goal in the match on a tile you
aren't listening to shows on that tile once it's in the picture, so you
can move over (the sound follows the focus) for the replays.

- A tile's match: its programme (the playlist server's 'now' and 'started'
  for the channel) as Match Moments finds it in ESPN's day (moments.event:
  both sides named, kicking off in the programme). So football only, and a
  programme that names both sides, not Goal Rush.
- While the page shows the picture, ESPN's scoreboard of each tile's match
  (2 KB) is asked every EVERY seconds, as it lists a goal before the summary
  does. The summary (30 KB) gives what it can't: when each half began, so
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
  silokodi.mv.<n>.goal (the scorer and minute: "Gibbs-White 83'"),
  .goalscore (the score after it, the scoring side in bold: "[B]NFO[/B]
  2 – 1 EVE") and .goalnew (its first FLASH seconds: the tile's edge
  pulses).
"""
import threading
import time

from . import kodi

EVERY = 5           # seconds between asks of ESPN's scoreboards while the page shows the picture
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
        self.pending = []    # goals waiting for the picture: {'due', 'event', 'goal', 'match'}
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
        self.keys, self.looked = [], 0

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

    # ----- ESPN (look()'s thread) -----

    def look(self, tiles, now=None):
        """Each tile's match's goals; the new ones wait for their time."""
        try:
            now = time.time() if now is None else now
            asked = set()
            for tile in tiles:
                event_id = self.match(tile, now)
                if not event_id or event_id in asked:
                    continue  # not a match ESPN knows, or another tile's (one match on two channels)
                asked.add(event_id)
                self.look_at(event_id, now)
        finally:
            self.looking = False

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
        that each new goal waits for its time."""
        new = []
        with self.lock:
            first = event_id not in self.seen
            seen = self.seen.setdefault(event_id, set())
            for goal in (found.get('goals') or []) + (quick or []):
                if not goal.get('at') or any(abs(goal['at'] - at) <= SAME for at in seen):
                    continue  # no time for it (yet), or seen: the other list's time for it is a second off
                seen.add(goal['at'])
                if not first and now - goal['at'] <= LATE:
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

    def show_due(self, tiles, heard, now):
        with self.lock:
            due = [waiting for waiting in self.pending if waiting['due'] <= now]
            self.pending = [waiting for waiting in self.pending if waiting['due'] > now]
        for waiting in due:
            goal = waiting['goal']
            showing = [n for n, tile in enumerate(tiles, 1) if self.event_of(tile) == waiting['event']]
            if not showing or heard in showing or now - goal['at'] > LATE:
                kodi.log('Multiview: goal %s not shown: %s' % (goal_line(goal), 'its match has gone from the page'
                                                                if not showing else 'its tile is heard'
                                                                if heard in showing else 'too late'))
                continue
            n = showing[0]
            kodi.set_property('mv.%d.goal' % n, goal_line(goal))
            kodi.set_property('mv.%d.goalscore' % n, score_line(waiting['match'], goal))
            kodi.set_property('mv.%d.goalnew' % n, '1')
            self.shown[n] = [now + SHOW, now + FLASH]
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
