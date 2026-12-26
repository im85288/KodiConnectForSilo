# -*- coding: utf-8 -*-
"""A football match's moments in catch-up: Live TV's options panel offers
From kick-off, Second half and each goal for a match the programme shows
(options.py), and OK on a row of the match centre's timeline plays from it
(matchcentre.py).

ESPN's summary of the match gives each moment's time to the second (its
key events' wallclock). The provider's catch-up runs on its own clock,
BEHIND ESPN's, and starts only on whole minutes (catchup.minute_step), so a
moment plays from the whole minute at least BUILD_UP before it (start_at).

The match's catch-up is its programme's when the channel keeps one; else
the same match on a channel that does (showings): the provider keeps none
of Sky Sports Main Event or Football, while Sky Sports Premier League,
which shows their Premier League matches too, keeps its own.

What ESPN and Kodi's guide said is kept in the profile's moments.json (a
sportshub.Store): a day's matches for DAY_TTL, a match's moments while they
can still change, the channels showing it for SHOWING_TTL."""
import os
import re
import time

from . import kodi

CACHE = 'moments.json'
LEAGUES = ('eng.1', 'all')  # the Premier League's day first: a fraction of all football's
DAY_TTL = 6 * 3600  # a day's matches: their ids, sides and kick-offs (all that's used) don't change
LIVE_TTL = 60  # a match's moments, asked again while it's on
SOON_TTL = 10 * 60  # before kick-off
OVER_TTL = 7 * 86400  # once it's over they don't change
SHOWING_TTL = 3 * 3600  # the channels showing a match
MISS_TTL = 10 * 60  # none showing it: asked again after (the guide may yet list it)
FORGET = 8 * 86400  # anything kept longer goes: catch-up keeps 7 days
HALF = 45 * 60  # the match clock (s) as the second half starts
ESPN_DAY = 5 * 3600  # ESPN's days are US Eastern's: a programme's is the UTC date this long before it starts
BEHIND = 15  # seconds the catch-up's clock runs behind ESPN's (calibrated on the TV)
BUILD_UP = 20  # seconds before a moment to play from, at least: the whole minute adds up to 59
WAIT = 20  # seconds for catch-up to start playing before the seek
# A programme's catch-up opens at its start; the picture's time is only believed within
# this of it (IPTV Simple may open a few minutes early), as Kodi first says the live end.
OPENED_NEAR = 10 * 60
SETTLE = 12  # seconds for a seek to land
OFF = 90  # seconds off the moment after a seek: tried once more
LIVE_BEHIND = 15  # seconds behind now a channel's picture still counts as live (its stream's own delay)
STOP_WAIT = 5  # seconds for a stopped picture to end before Watch live opens the channel
NOT_IN_CATCHUP, NO_SEEK, NOT_IN_GUIDE = 30308, 30309, 30310
# The Sports windows a match centre's moment closes: the centre, the Sports page, the Sports Hub.
SPORTS_WINDOWS = (1187, 1186, 1184)


def open_store(now):
    from .sportshub import Store
    return Store(os.path.join(kodi.profile_dir(), CACHE), int(now))


def keep(store):
    """Forget what's older than catch-up keeps, then save."""
    answers = store.data.get('answers') or {}
    for key in [k for k, kept in answers.items() if store.now - ((kept or {}).get('at') or 0) > FORGET]:
        answers.pop(key)
        store.changed = True
    store.keep()


# ----- ESPN -----

def day_matches(scoreboard):
    """A day's scoreboard as [{'id', 'home_words', 'away_words', 'kickoff'}]."""
    from .sportshub import stamp_seconds, team_words
    found = []
    for event in (scoreboard or {}).get('events') or []:
        try:
            competition = event['competitions'][0]
            sides = {c.get('homeAway'): c.get('team') or {} for c in competition['competitors']}
            home, away = sides['home'], sides['away']
        except (KeyError, IndexError, TypeError):
            continue
        if event.get('id'):
            found.append({'id': str(event['id']), 'home_words': sorted(team_words(home)),
                          'away_words': sorted(team_words(away)),
                          'kickoff': stamp_seconds(competition.get('date') or event.get('date'))})
    return found


def names_both(title, home_words, away_words):
    from .sportshub import words
    said = words(title)
    return bool(said & set(home_words) and said & set(away_words))


def event(store, title, start, stop):
    """ESPN's id for the match a programme shows ("Live: Newcastle v
    Liverpool"), or '': both its sides named in the title, kicking off in
    the programme (or just before it: a late start in the guide). The
    Premier League's day is asked first, then all football's."""
    from .sportshub import AFTER_KICK_OFF, API, SCORED_TITLE
    if not SCORED_TITLE.search(title or ''):
        return ''
    day = time.strftime('%Y%m%d', time.gmtime(start - ESPN_DAY))
    for league in LEAGUES:
        params = {'dates': day, 'limit': 400} if league == 'all' else {'dates': day}
        found = store.answer('day.%s.%s' % (league, day), DAY_TTL,
                             API + 'site/v2/sports/soccer/%s/scoreboard' % league, day_matches, **params) or []
        matches = [m for m in found if names_both(title, m['home_words'], m['away_words'])
                   and start - AFTER_KICK_OFF <= m['kickoff'] < stop]
        if matches:
            return matches[0]['id'] if len(matches) == 1 else ''  # two: not sure which
    return ''


def match_moments(summary):
    """ESPN's summary of a match as {'state' (pre, in, post), 'kickoff' (its
    planned time), 'home_words', 'away_words', 'home_abbr', 'away_abbr'
    (ESPN's short names: "NEW"), 'kick_off', 'second_half' (when each
    began: epoch seconds, 0 not yet), 'goals': [{'at', 'minute', 'text'
    (scorer()), 'score' (after it), 'side' (home or away: the one it counts
    for), 'nth' (of that side's goals, from 1)}], 'scored' (how many it lists, those without a time too)}. A goal
    ESPN gave no time counts towards the score but isn't listed: it can't be
    played."""
    from .matchcentre import timeline, wall_seconds
    from .sportshub import score_text, stamp_seconds, team_words
    competition = (((summary or {}).get('header') or {}).get('competitions') or [{}])[0]
    sides = {c.get('homeAway'): c.get('team') or {} for c in competition.get('competitors') or []}
    home, away = sides.get('home') or {}, sides.get('away') or {}
    out = {'state': ((competition.get('status') or {}).get('type') or {}).get('state') or 'pre',
           'kickoff': stamp_seconds(competition.get('date')),
           'home_words': sorted(team_words(home)), 'away_words': sorted(team_words(away)),
           'home_abbr': home.get('abbreviation') or '', 'away_abbr': away.get('abbreviation') or '',
           'kick_off': 0, 'second_half': 0, 'goals': [], 'scored': 0}
    key_events = summary.get('keyEvents') or []
    for found in key_events:
        field = {'Kickoff': 'kick_off', 'Start 2nd Half': 'second_half'}.get((found.get('type') or {}).get('text'))
        if field and not out[field]:
            out[field] = wall_seconds(found.get('wallclock'))
    scored = {'home': 0, 'away': 0}
    for found in timeline(key_events, str(home.get('id')), most=None):
        if found['kind'] != 'goal':
            continue
        scored[found['side']] += 1
        if found['at']:
            out['goals'].append({'at': found['at'], 'minute': found['minute'], 'text': scorer(found),
                                 'score': score_text(scored['home'], scored['away']), 'side': found['side'],
                                 'nth': scored[found['side']]})
    out['scored'] = scored['home'] + scored['away']
    return out


def board_goals(scoreboard, match):
    """The goals in ESPN's scoreboard of one match (BOARD), which lists one
    some seconds before its summary does, as match_moments()'s, or None
    without the match in it. It has the match's clock for a goal, not the
    time of day: that's from the period's start as the summary gave it
    (match: match_moments()'s). 'at' is 0 when that isn't sure: a start not
    known yet, or added time, where the clock stands still ("45'+2'")."""
    from .sportshub import score_text
    event = ((scoreboard or {}).get('events') or [scoreboard or {}])[0]
    competition = (event.get('competitions') or [{}])[0]
    home = [str(c.get('id')) for c in competition.get('competitors') or [] if c.get('homeAway') == 'home']
    if not home:
        return None
    goals = []
    scored = {'home': 0, 'away': 0}
    for detail in competition.get('details') or []:
        if not detail.get('scoringPlay') or detail.get('shootout'):
            continue
        side = 'home' if str((detail.get('team') or {}).get('id')) == home[0] else 'away'
        scored[side] += 1
        minute = (detail.get('clock') or {}).get('displayValue') or ''
        clock = (detail.get('clock') or {}).get('value') or 0
        at = 0
        played = re.match(r"(\d+)'$", minute)
        if played and clock and int(played.group(1)) <= 90:
            first = int(played.group(1)) <= 45
            start = match.get('kick_off' if first else 'second_half')
            at = int(start + clock - (0 if first else HALF)) if start else 0
        who = ((detail.get('athletesInvolved') or [{}])[0].get('displayName')) or ''
        text = who + (' (own goal)' if detail.get('ownGoal') else ' (penalty)' if detail.get('penaltyKick') else '')
        goals.append({'at': at, 'minute': minute, 'text': scorer({'who': who, 'text': text}) or 'Goal',
                      'score': score_text(scored['home'], scored['away']), 'side': side, 'nth': scored[side]})
    return goals


def scorer(goal):
    """A goal's scorer as the options panel's goals list names them, short
    enough for its rows: the surname (all but the first name: "Elanga",
    "van Dijk"), then (pen) or (og) (the match centre's timeline says
    (penalty) or (own goal))."""
    name = (goal.get('who') or '').strip()
    text = goal.get('text') or ''
    if not name:
        return text.strip()
    suffix = ' (pen)' if text.endswith('(penalty)') else ' (og)' if text.endswith('(own goal)') else ''
    return (name.split(' ', 1)[1] if ' ' in name else name) + suffix


def moments(store, event_id):
    """The match's moments (match_moments), or None if ESPN can't say."""
    from .matchcentre import SUMMARY

    def ttl(kept):
        state = (kept or {}).get('state')
        return OVER_TTL if state == 'post' else LIVE_TTL if state == 'in' else SOON_TTL
    return store.answer('match.%s' % event_id, ttl, SUMMARY, match_moments, event=event_id) if event_id else None


# ----- the catch-up showing the match -----

def shows_match(programme, found):
    """Whether a programme of Kodi's guide shows the match (found: its
    moments): both sides named, starting near kick-off (sportshub.showing's
    rule)."""
    from .channels import utc_seconds
    from .sportshub import AFTER_KICK_OFF, BEFORE_KICK_OFF
    kickoff = found.get('kick_off') or found.get('kickoff')
    if not kickoff or not programme.get('starttime') or not programme.get('title'):
        return False
    return -BEFORE_KICK_OFF <= utc_seconds(programme['starttime']) - kickoff <= AFTER_KICK_OFF \
        and names_both(programme['title'], found['home_words'], found['away_words'])


def search(found, channel_list=None):
    """The channels with catch-up showing the match: [{'channelid', 'name',
    'start' (its programme's)}], by channel number. What's on now is in the
    channel list; else each channel's guide is read (about a second for
    twenty)."""
    from .channels import utc_seconds
    if channel_list is None:
        channel_list = (kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv',
                                     properties=['hasarchive', 'channelnumber', 'broadcastnow', 'hidden'])
                        or {}).get('channels') or []
    archive = sorted((c for c in channel_list if c.get('hasarchive') and not c.get('hidden')),
                     key=lambda c: (c.get('channelnumber') or 10 ** 6, c.get('label') or ''))

    def showing(channel, programme):
        return {'channelid': channel['channelid'], 'name': channel.get('label') or '',
                'start': utc_seconds(programme['starttime'])}
    out = [showing(c, c['broadcastnow']) for c in archive if shows_match(c.get('broadcastnow') or {}, found)]
    if out:
        return out
    for channel in archive:
        broadcasts = (kodi.jsonrpc('PVR.GetBroadcasts', channelid=channel['channelid'],
                                   properties=['title', 'starttime']) or {}).get('broadcasts') or []
        out += [showing(channel, b) for b in broadcasts if shows_match(b, found)][:1]
    return out


def showings(store, event_id, found):
    """search(), kept SHOWING_TTL (an empty answer MISS_TTL)."""
    return store.made('showing.%s' % event_id, SHOWING_TTL, lambda: search(found), miss_ttl=MISS_TTL) or []


def for_programme(channel, show, title, now):
    """A match programme's moments that have happened (match_moments) and
    the catch-up to play them from ({'channelid', 'name', 'start'}: its
    own, else another channel's showing the match); (None, None) if it isn't
    a match ESPN knows, it hasn't kicked off, or there's no catch-up."""
    from .sportshub import SCORED_TITLE
    if not SCORED_TITLE.search(title or ''):
        return None, None
    started = time.time()
    store = open_store(now)
    try:
        event_id = event(store, title, int(show['start']), int(show['end']))
        found = moments(store, event_id) if event_id else None
        if not found or not found.get('kick_off') or found['kick_off'] > now:
            return None, None
        if channel.get('hasarchive'):
            showing = {'channelid': channel['channelid'], 'name': channel.get('label') or '',
                       'start': int(show['start'])}
        else:
            showing = next(iter(showings(store, event_id, found)), None)
        kodi.log('Moments: %s is ESPN\'s %s (%d goals), catch-up %s; %.1f s' % (
            title, event_id, len(found['goals']), showing['name'] if showing else 'none', time.time() - started))
        return (dict(found, event=event_id), showing) if showing else (None, None)
    finally:
        keep(store)


# ----- playing -----

def start_at(moment):
    """The whole minute to play a moment (ESPN's time) from: at least
    BUILD_UP before it on the catch-up's clock."""
    return (int(moment) + BEHIND - BUILD_UP) // 60 * 60


def clock_seconds(text):
    """The picture's time of day (PVR.TimeShiftCur: "16:03:13", or "4:03:13
    PM" on a 12-hour clock) as seconds into the day, or None."""
    text = (text or '').strip().upper()
    pm, am = text.endswith('PM'), text.endswith('AM')
    parts = text.rstrip('APM ').split(':')
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        return None
    hour, minute, second = (int(p) for p in (parts + ['0'])[:3])
    if pm and hour < 12:
        hour += 12
    elif am and hour == 12:
        hour = 0
    return hour * 3600 + minute * 60 + second


def picture_time(near):
    """The time the picture shows (PVR.TimeShiftCur) as epoch seconds, on
    the day nearest near; None if Kodi doesn't say (not a catch-up or
    timeshift stream)."""
    import xbmc
    seconds = clock_seconds(xbmc.getInfoLabel('PVR.TimeShiftCur'))
    if seconds is None:
        return None
    day = time.localtime(near)
    midnight = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))
    return int(min((midnight + shift * 86400 + seconds for shift in (-1, 0, 1)), key=lambda t: abs(t - near)))


def broadcast_id(channel_id, start):
    """Kodi's id for the channel's programme starting at start (epoch), or None."""
    from .channels import utc_seconds
    broadcasts = (kodi.jsonrpc('PVR.GetBroadcasts', channelid=int(channel_id), properties=['starttime'])
                  or {}).get('broadcasts') or []
    return next((b['broadcastid'] for b in broadcasts if b.get('starttime') and utc_seconds(b['starttime']) == start),
                None)


def wait(seconds, done):
    """Wait up to seconds for done(); whether it came."""
    import xbmc
    monitor = xbmc.Monitor()
    deadline = time.time() + seconds
    while time.time() < deadline:
        if done():
            return True
        if monitor.waitForAbort(0.25):
            return False
    return bool(done())


def seek_to(at):
    """Seek the playing catch-up to at (epoch: a whole minute, so it opens
    once); once more if it lands over OFF away. Whether it got there."""
    for attempt in (1, 2):
        position = picture_time(at)
        if position is None:
            return False
        by = at - position
        if abs(by) <= (OFF if attempt == 2 else 2):
            return True
        kodi.log('Moments: seeking %+d s to %s (try %d)' % (by, kodi.clock(at), attempt))
        kodi.jsonrpc('Player.Seek', playerid=1, value={'seconds': by})
        if wait(SETTLE, lambda: abs((picture_time(at) or 0) - at) <= OFF):
            return True
    return False


def play(channel_id, start, at=None):
    """Play the channel's programme that started at start (epoch) from at
    (epoch, a whole minute; None: from its start): a seek when the channel
    plays already (live, or its catch-up), else its catch-up, which plays
    from the programme's start, then a seek. Whether it got there."""
    import xbmc
    from .tvrows import playing_channel
    channel_id = int(channel_id)
    if at and playing_channel() == channel_id and picture_time(at) is not None:
        landed = seek_to(at)
    else:
        broadcast = broadcast_id(channel_id, start)
        if not broadcast:
            kodi.notify(kodi.string(NOT_IN_GUIDE))
            return False

        class Started(xbmc.Player):
            began = False

            def onAVStarted(self):
                self.began = True
        player = Started()
        asked = time.time()
        kodi.jsonrpc('Player.Open', item={'broadcastid': broadcast})
        if not at:
            return True
        # Until the stream's first timestamps Kodi says the catch-up's live end is
        # the picture's time (2026-12-19: 13:11:17 for a programme from 11:00), and a
        # seek from there lands hours early (10:18), costing a second seek (~12 s):
        # the seek waits for the time to be at the programme's start.
        if wait(WAIT, lambda: player.began and opened(picture_time(at), start)):
            kodi.log('Moments: catch-up playing from %s, %.1f s after it was asked' % (
                kodi.clock(picture_time(at)), time.time() - asked))
        landed = player.began and seek_to(at)
    kodi.log('Moments: channel %d from %s: %s' % (channel_id, kodi.clock(at), 'there' if landed else 'not there'))
    if not landed:
        kodi.notify(kodi.string(NO_SEEK))
    return landed


def opened(position, start):
    """Whether position (picture_time()) is where a programme's catch-up
    opens, at its start (OPENED_NEAR either side), not Kodi's first answer."""
    return position is not None and abs(position - start) <= OPENED_NEAR


def play_live(channel_id):
    """Play the channel live (the options panel's Watch live). Kodi takes
    Player.Open for the channel it plays already as 'full screen', even
    when it plays the channel's catch-up or a timeshift behind live: Watch
    live from a goal's catch-up did nothing (2026-12-19). So a picture of
    the channel more than LIVE_BEHIND s behind now is stopped first."""
    from .tvrows import playing_channel
    channel_id = int(channel_id)
    if playing_channel() == channel_id:
        now = time.time()
        position = picture_time(now)
        if position is not None and now - position > LIVE_BEHIND:
            kodi.log('Watch live: channel %d is %d s behind live: stopped, then opened' % (channel_id, now - position))
            kodi.jsonrpc('Player.Stop', playerid=1)
            wait(STOP_WAIT, lambda: not kodi.jsonrpc('Player.GetActivePlayers'))
    kodi.jsonrpc('Player.Open', item={'channelid': channel_id})


def from_centre(n, now=None):
    """OK on row n of the match centre's timeline (Skyline's): the match's
    catch-up from that moment. A goal of a match that's over plays the clip the
    playlist server keeps of it instead, if it does: at once, and still there
    when the catch-up isn't. While the match is on, only without catch-up,
    which goes on from the goal."""
    import xbmc
    from . import highlights
    at, event_id = kodi.get_property('mc.ev.%s.at' % n), kodi.get_property('mc.event')
    if not at.isdigit() or not event_id:
        return False
    goal = kodi.get_property('mc.ev.%s.kind' % n) == 'goal'
    over = kodi.get_property('mc.state') == 'post'
    if goal and over and highlights.play_goal(event_id, int(at)):
        return True
    store = open_store(now or time.time())
    try:
        found = moments(store, event_id)
        shown = showings(store, event_id, found) if found else []
    finally:
        keep(store)
    if not shown:
        if goal and not over and highlights.play_goal(event_id, int(at)):
            return True
        kodi.notify(kodi.string(NOT_IN_CATCHUP))
        return False
    for window in SPORTS_WINDOWS:
        xbmc.executebuiltin('Dialog.Close(%d)' % window)
    kodi.log('Moments: match centre row %s of %s, on %s' % (n, event_id, shown[0]['name']))
    return play(shown[0]['channelid'], shown[0]['start'], start_at(int(at)))
