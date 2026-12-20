# -*- coding: utf-8 -*-
"""Skyline's TV page: Recent channels, a row for each of the guide's groups
(every channel in it, by number, with what's on), Catch up and My teams, as
cards.

The guide and the playlist are the ones Kodi's IPTV Simple add-on reads (its
instance settings say where): the playlist ties each guide id to a channel's
name, and Kodi's channels (JSON-RPC) give that name's channel id, logo, what's
on and when it was last watched.

A programme is live when its title says so (ᴸᶦᵛᵉ, "Live") or the guide marks
it <category>Live</category> (the event entries iptv-playlist writes from an
event channel's name); replays and highlights have neither. A team's match is
its live programmes and events, grouped across channels: one card, kicking off
within MATCH_WINDOW of each other, with every channel showing it, the English
and UHD feeds first.
"""
import datetime
import glob
import io
import os
import re
import xml.etree.ElementTree as ET

from . import fileio, kodi

TEAMS_ROW, RECENT_ROW, CATCHUP_ROW, UPCOMING_ROW = 'teams', 'recent', 'catchup', 'upcoming'
# The guide's groups (the playlist's group-title), each a row of its channels,
# in the playlist's order: their titles are the groups' names (group_titles).
GROUP_ROWS = tuple('group%d' % n for n in range(1, 7))  # Skyline's TV page has as many (PAGE_ROWS)
# Recent channels first, as Sky Stream's home; My teams last: it's often a
# fixture days off (the user's order).
ROWS = ((RECENT_ROW, 'Recent Channels'),) + tuple((key, '') for key in GROUP_ROWS) + \
    ((UPCOMING_ROW, 'Coming Up Live'), (CATCHUP_ROW, 'Catch Up'), (TEAMS_ROW, 'My Teams'),
     # BBC iPlayer (iplayer.py, played by iPlayer WWW): every match's highlights
     # (the My teams' first), the full Match of the Day, and the account's Continue watching.
     ('iplayer_league', 'Premier League Highlights'), ('iplayer_motd', 'Match of the Day'),
     ('iplayer_continue', 'Continue Watching on iPlayer'), ('iplayer_popular', 'Most Popular on iPlayer'),
     ('iplayer_uhd', 'Ultra HD on iPlayer'))
# Coming up live, as Sky Stream's "Live & upcoming": live events starting
# within UPCOMING_AHEAD on any channel, soonest first, one card an event (its
# channels together); OK sets or removes its reminder.
UPCOMING_AHEAD = datetime.timedelta(hours=12)
TITLES_FILE = 'tv_rows.json'
# Catch up: live matches that ended within SPORT_BACK, and what the most recent
# RECENT_CATCHUP channels showed within RECENT_BACK, on channels with catch-up.
SPORT_BACK = datetime.timedelta(hours=24)
# My teams' catch-up: what mentioned the teams within TEAM_BACK (the
# provider's catch-up keeps 2 days), at most TEAM_CATCHUP cards.
TEAM_BACK = datetime.timedelta(hours=48)
TEAM_CATCHUP = 8
HIGHLIGHTS = re.compile(r'\b(?:Highlights|Higlights|Hlts)\b', re.I)
RECENT_BACK = datetime.timedelta(hours=6)
RECENT_CATCHUP = 6
SHORTEST = datetime.timedelta(minutes=10)  # shorter is a filler between programmes
CARDS = 12
# What Skyline's TV page reads of a card (silo.tv.R.N.*): Home's rows.FIELDS
# wrote 51 a card (9180 values for the page, 3780 now), the rest empty on
# these, each kept and saved with Home's cards.
CARD_FIELDS = ('type', 'label', 'card.title', 'card.sub', 'card.wide_sub', 'hero.title', 'hero.meta', 'hero.facts',
               'hero.detail', 'plot', 'tint', 'percent', 'playcount', 'left', 'art.landscape', 'art.fanart',
               'tv.play', 'tv.logo', 'tv.recent', 'tv.tag', 'tv.iplayer')
AHEAD = datetime.timedelta(days=7)
MATCH_WINDOW = datetime.timedelta(minutes=75)
LIVE_MARKS = re.compile(r'ᴸᶦᵛᵉ|\bLIVE\b|\bLive\b')
# The playlist server's lead-in before an event channel's event ("Next:
# Premier League Brentford v Everton at 18:25"): its end is the event's start.
LEAD_IN = re.compile(r'^Next: ')
LEAD_IN_MATCH = re.compile(r'^Next: (?P<match>.+?) at \d{1,2}:\d{2}$')
# The playlist's group of match channels (its team's, each Premier League
# match, Goal Rush): first of the group rows while a match is on, its cards
# titled by the match ("Leeds v Coventry"), not the channel ("Premier League 1").
MATCH_DAY = 'Match day'
NOT_LIVE = re.compile(r'^(Next|Next Game|Coming up|Highlights|Replay)\b|\b(Highlights|Replay|Classic|Greatest)\b', re.I)
FIXTURE = re.compile(r'\s(v\.?|vs\.?|@)\s', re.I)
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
SETTING = re.compile(r'<setting id="(m3uPathType|m3uPath|m3uUrl|epgPathType|epgPath|epgUrl)"(?: default="true")?>([^<]*)</setting>')


# ----- where Kodi's Live TV comes from -----

def sources(addon_data):
    """(playlist, guide) locations of IPTV Simple's enabled instance with
    channels: a path or a URL each, or None."""
    for path in sorted(glob.glob(os.path.join(addon_data, 'pvr.iptvsimple', 'instance-settings-*.xml'))):
        try:
            with open(path, encoding='utf-8') as handle:
                settings = dict(SETTING.findall(handle.read()))
        except OSError:
            continue
        playlist = settings.get('m3uUrl') if settings.get('m3uPathType') == '1' else settings.get('m3uPath')
        guide = settings.get('epgUrl') if settings.get('epgPathType') == '1' else settings.get('epgPath')
        if playlist:
            return playlist, guide
    return None, None


def read(location, timeout=60):
    """The bytes at a path or URL (http, or Kodi's special:// paths),
    unpacked if gzipped (a provider's xmltv.php)."""
    if not location:
        return b''
    if location.startswith(('http://', 'https://')):
        import requests
        response = requests.get(location, timeout=timeout)
        response.raise_for_status()
        data = response.content
    else:
        import xbmcvfs
        with open(xbmcvfs.translatePath(location), 'rb') as handle:
            data = handle.read()
    if data[:2] == b'\x1f\x8b':
        import gzip
        data = gzip.decompress(data)
    return data


def playlist_names(text):
    """{guide id: channel name} from an M3U playlist."""
    names = {}
    for line in text.splitlines():
        if line.startswith('#EXTINF'):
            match = re.search(r'tvg-id="([^"]*)"', line)
            name = line.rpartition(',')[2].strip()
            if match and match.group(1) and name:
                names.setdefault(match.group(1), name)
    return names


PICTURE_ID = re.compile(r'/img/([0-9a-f-]{36})\.jpg')


# The tints last read (picture_tints): Recents' catch-up and kept highlights
# take their pictures' from them (the service builds both pages).
TINTS = {}


def picture_tints(playlist):
    """The playlist server's page tints for its cached pictures ({programme id:
    ARGB}, its /tints.json), as Home's backdrops take a title's colour; {} for
    another playlist or when the server has none. Kept in TINTS."""
    from urllib.parse import urlsplit
    if not (playlist or '').startswith(('http://', 'https://')):
        return {}
    parts = urlsplit(playlist)
    try:
        import json
        found = json.loads(read('%s://%s/tints.json' % (parts.scheme, parts.netloc), timeout=5))
    except Exception:
        return {}
    if not isinstance(found, dict):
        return {}
    TINTS.clear()
    TINTS.update(found)
    return found


def add_tints(cards, tints):
    """Each card with a cached picture takes that picture's tint (the TV
    page's backdrop colour, as Home's)."""
    for row in cards.values():
        for card in row if isinstance(row, list) else ():
            found = PICTURE_ID.search(card.get('art.landscape') or card.get('art.fanart') or '')
            if found and tints.get(found.group(1)) and not card.get('tint'):
                card['tint'] = tints[found.group(1)]


def playlist_uhd(text):
    """The channels an M3U playlist plays in UHD (the playlist server marks
    them realtime="false", as Kodi passes their audio through), as
    "|Sky Sports Main Event|Sky Sports F1|": Skyline's guide shows UHD for
    them, else HD (String.Contains with the channel's name)."""
    names = [line.rpartition(',')[2].strip() for line in text.splitlines()
             if line.startswith('#EXTINF') and 'realtime="false"' in line]
    return '|%s|' % '|'.join(n for n in names if n) if any(names) else ''


def length(seconds):
    """A programme's length, as Sky's: '30m', '2h', '1h 30m'."""
    minutes = max(0, int(round(seconds / 60.0)))
    hours, rest = divmod(minutes, 60)
    if not hours:
        return '%dm' % rest
    return '%dh %dm' % (hours, rest) if rest else '%dh' % hours


def all_groups(text):
    """{channel name: its group} from an M3U playlist, every channel's."""
    groups = {}
    for line in text.splitlines():
        if line.startswith('#EXTINF'):
            match = re.search(r'group-title="([^"]*)"', line)
            name = line.rpartition(',')[2].strip()
            if match and name:
                groups.setdefault(name, match.group(1))
    return groups


def playlist_groups(text):
    """{channel name: its group} from an M3U playlist (group-title); a channel
    the playlist server marks tvpage="no" (its IPTV_TV_PAGE_SKIP groups: in the
    guide, not on the TV page) is left out, so its group has no row."""
    groups = {}
    for line in text.splitlines():
        if line.startswith('#EXTINF') and 'tvpage="no"' not in line:
            match = re.search(r'group-title="([^"]*)"', line)
            name = line.rpartition(',')[2].strip()
            if match and match.group(1) and name:
                groups.setdefault(name, match.group(1))
    return groups


# The guide's zone offsets ("+0000", "+0100"), each made once (guide_time).
_ZONES = {}


def guide_time(value):
    """An XMLTV time ("20261107150000 +0000") as an aware datetime, or None.
    Read by hand, not with strptime: Kodi's embedded Python can lose
    _strptime after its first use (channels.utc_seconds), and the TypeError
    that gives, caught here, dropped every programme from the TV page with
    nothing logged. By hand it's also five times quicker (0.5 against 2.7 µs;
    a guide has two times for each of tens of thousands of programmes)."""
    try:
        digits = value[:14]
        if len(digits) != 14 or not digits.isdigit():
            return None
        offset = value[14:].strip() or '+0000'
        zone = _ZONES.get(offset)
        if zone is None:
            sign = -1 if offset.startswith('-') else 1
            zone = datetime.timezone(sign * datetime.timedelta(hours=int(offset[1:3]), minutes=int(offset[3:5])))
            _ZONES[offset] = zone
        return datetime.datetime(int(digits[:4]), int(digits[4:6]), int(digits[6:8]), int(digits[8:10]),
                                 int(digits[10:12]), int(digits[12:]), tzinfo=zone)
    except (ValueError, IndexError, TypeError):
        return None


def live(title, categories):
    """Whether a programme is shown as it happens (not a replay or a trailer)."""
    if NOT_LIVE.search(title or ''):
        return False
    return bool(LIVE_MARKS.search(title or '')) or any((c or '').strip().lower() == 'live' for c in categories)


def programmes(data, names, now, pictures=None, ended=None):
    """The live programmes of the playlist's channels on now or in AHEAD:
    [{name, title, desc, start, stop, icon}]; into pictures (if given),
    {channel name: the picture of what it shows now}, live or not; and into
    ended (if given), every programme that ended within TEAM_BACK, each with
    live (whether it was shown as it happened), for the Catch up row and My
    teams' catch-up."""
    out = []
    events = ET.iterparse(io.BytesIO(data), events=('start', 'end'))
    _, root = next(events)  # the guide's <tv>, which every element read so far hangs on
    for event, element in events:
        if event != 'end' or element.tag != 'programme':
            continue
        name = names.get(element.get('channel'))
        start, stop = guide_time(element.get('start') or ''), guide_time(element.get('stop') or '')
        title = element.findtext('title') or ''
        if pictures is not None and name and start and stop and start <= now < stop:
            picture = element.find('icon')
            if picture is not None and picture.get('src'):
                pictures[name] = picture.get('src')
        if ended is not None and name and start and stop and now - max(SPORT_BACK, TEAM_BACK) < stop <= now \
                and stop - start >= SHORTEST:
            icon = element.find('icon')
            ended.append({'name': name, 'title': title, 'desc': element.findtext('desc') or '', 'start': start,
                          'stop': stop, 'icon': icon.get('src') if icon is not None else '',
                          'live': live(title, [c.text for c in element.findall('category')])})
        if name and start and stop and stop > now and start < now + AHEAD \
                and live(title, [c.text for c in element.findall('category')]):
            icon = element.find('icon')
            out.append({'name': name, 'title': title, 'desc': element.findtext('desc') or '',
                        'start': start, 'stop': stop, 'icon': icon.get('src') if icon is not None else ''})
        # Off the root too: a cleared programme stayed on it as an empty
        # element until the parse ended (4 MB of a 52,000-programme guide).
        element.clear()
        root.clear()
    return out


# ----- matches -----

def team_names(setting):
    """The teams in the add-on's setting: one a line, or comma or semicolon separated."""
    return [t.strip() for t in re.split(r'[,;\n]', setting or '') if t.strip()]


# Words that make a team's name part of another's in front of it: "England"
# in "New England Patriots" (NFL) or "New England Revolution" (MLS).
OTHER_BEFORE = re.compile(r'\bNew\s+$')
# Words after a team's name that are the programme's, not another team's
# ("Brighton v Newcastle Highlights", Sky's "Higlights" and "Hlts" too).
PROGRAMME_WORDS = {'highlights', 'higlights', 'hlts', 'live', 'preview', 'review', 'replay', 'classic',
                   'classics', 'goals', 'extra', 'tv'}


def mentions(title, team, teams=()):
    """Whether title names the team: as a whole word, and not as the start
    of another team's name ("Newcastle" in "Newcastle Jets", or "Newcastle
    United Women"), unless that longer name is one of the teams too; nor as
    the end of one ("England" in "New England Patriots")."""
    for found in re.finditer(r'(?<!\w)%s(?!\w)' % re.escape(team), title, re.I):
        before = OTHER_BEFORE.search(title[:found.start()])
        if before and not any(t.lower() == (before.group(0) + team).lower() for t in teams):
            continue  # another team's name
        following = re.match(r'\s+([A-Z][\w.]*)', title[found.end():])
        if following and following.group(1).lower().strip('.') not in PROGRAMME_WORDS:
            longer = (team + ' ' + following.group(1)).lower()
            if not any(t.lower() == longer or t.lower().startswith(longer + ' ') for t in teams):
                continue  # another team's name
        return True
    return False


def clean(title):
    """A programme's title as a card shows it: no live marks, competition
    prefixes, round or season tails, or a feed's language."""
    text = LIVE_MARKS.sub('', title)
    if ' : ' in text or ': ' in text:
        head, _, tail = text.rpartition(' : ') if ' : ' in text else text.rpartition(': ')
        if FIXTURE.search(tail):
            text = tail
    text = re.sub(r'\s*\((?:MW|GW|Round|R)\s*\d+\)', '', text)
    text = re.sub(r'\s+-\s+[^-]*\d{4}(?:/\d{2,4})?\s*$', '', text)
    return ' '.join(text.split()).strip(' -:')


def feed_rank(name):
    """Lower first: UHD feeds, then English, then other languages last."""
    upper = name.upper()
    rank = 0
    if 'UHD' in upper or '4K' in upper:
        rank -= 2
    if re.search(r'ESPAÑOL|SPANISH|\(ES\)|FRANÇAIS|DEUTSCH|ITALIANO|PORTUGU', upper):
        rank += 5
    if upper.startswith(('NOWHK', 'HK:', 'SG:', 'MY|', 'ASTRO')):
        rank += 1
    return rank


def same_title(entry):
    return re.sub(r'[^a-z0-9]', '', clean(entry['title']).lower())


def group(entries, same=None):
    """Entries for the same match as one: a team's kicking off within
    MATCH_WINDOW of each other, or (same) those with the same key."""
    matches = []
    for entry in sorted(entries, key=lambda e: e['start']):
        for match in matches:
            if (same(match['entries'][0]) == same(entry)) if same else \
                    abs(match['start'] - entry['start']) <= MATCH_WINDOW:
                match['entries'].append(entry)
                break
        else:
            matches.append({'start': entry['start'], 'entries': [entry]})
    for match in matches:
        names = []
        ranked = sorted(match['entries'], key=lambda e: (feed_rank(e['name']), e['start'], e['name']))
        for entry in ranked:
            if entry['name'] not in names:
                names.append(entry['name'])
        match['channels'] = names
        # Its times are the best feed's (an event channel's end is a guess).
        match['start'], match['stop'] = ranked[0]['start'], ranked[0]['stop']
        titles = [clean(e['title']) for e in match['entries']]
        fixtures = [t for t in titles if FIXTURE.search(t)] or titles
        match['title'] = min(fixtures, key=len)
        match['desc'] = next((e['desc'] for e in match['entries'] if e['desc']), '')
        match['icon'] = next((e['icon'] for e in match['entries'] if e['icon']), '')
    return matches


def team_matches(entries, teams):
    """Every match naming any of the teams (a team's names all count as it:
    "Newcastle United", "Newcastle Utd"), kick-off order."""
    return group([e for e in entries if any(mentions(e['title'], t, teams) or mentions(e['desc'], t, teams)
                                            for t in teams)])


# ----- TheSportsDB (sportsdb.py): a card's backdrop -----

def team_in(title, known):
    """The known team (sportsdb.team_record) a title names, the home side's
    first: "Newcastle United @ Fulham" is Fulham's, "Fulham v Newcastle" too."""
    if not known or not title:
        return None
    text = clean(title)
    parts = FIXTURE.split(text, maxsplit=1)
    sides = [text]
    if len(parts) == 3:
        left, sep, right = parts
        sides = [right, left] if sep.strip() == '@' else [left, right]
    every = [name for team in known for name in team['names']]
    for side in sides:
        for team in known:
            if any(mentions(side, name, every) for name in team['names']):
                return team
    return None


def team_art(team, title):
    """A team's backdrop (one of its fanart, the same for a title each time),
    as card fields."""
    import zlib
    fanart = team.get('fanart') or []
    return {'art.fanart': fanart[zlib.crc32(title.encode('utf-8')) % len(fanart)]} if fanart else {}


def league_in(title, leagues):
    """The league (sportsdb.league_record) a title names ("Premier League :
    Fulham v Newcastle"), or None."""
    for league in leagues or ():
        if league['fanart'] and any(re.search(r'(?<!\w)%s(?!\w)' % re.escape(name), title or '', re.I)
                                    for name in league['names']):
            return league
    return None


def backdrop(card, title, known=(), leagues=()):
    """A card's backdrop, best first: the programme's own picture (what the
    card shows, so the page's backdrop matches it), else a known team's
    fanart, else its league's fanart. A team's fanart can be another sport's
    (England's football team behind England's T20 cricket)."""
    if card.get('art.fanart'):
        return card
    team = team_in(title, known)
    if team:
        card.update(team_art(team, title))
    else:
        league = league_in(title, leagues)
        if league:
            import zlib
            card['art.fanart'] = league['fanart'][zlib.crc32(title.encode('utf-8')) % len(league['fanart'])]
    return card


def reminder_ids(ids):
    """A reminder's channels as Kodi ids (strings of digits). The banner and
    the options panel saved one channel's id as a bare string ("123"), which
    watch() then took for channels 1, 2 and 3: such a string is one id."""
    if isinstance(ids, (str, int)):
        ids = [ids]
    return [str(i) for i in ids or () if str(i).isdigit()]


def same_match(start, ids, title, other_start, other_ids, other_title):
    """Whether two kick-offs (a reminder's and a card's, or two reminders')
    are one match: near in time (a fixture's kick-off and its channel's start
    differ a little), and on a channel in common or between the same sides
    (sides(); a title naming fewer of them counts, "PSG v Inter" for "PSG v
    Inter Milan"). By time alone, any match near another was it: setting the
    15:30 match's reminder removed the 15:00 one's and set nothing, and every
    card near a reminder said it had one. A side with neither channels nor
    title (an older caller's reminder times) can't be told apart: near in
    time is enough for it, as before."""
    try:
        if abs(int(start) - int(other_start)) > MATCH_WINDOW.total_seconds():
            return False
    except (TypeError, ValueError):
        return False
    ids, other_ids = set(reminder_ids(ids)), set(reminder_ids(other_ids))
    words, other_words = sides(title), sides(other_title)
    if not (ids or words) or not (other_ids or other_words):
        return True
    if ids & other_ids:
        return True
    shared = words & other_words
    return bool(shared) and (len(shared) >= 2 or shared == words or shared == other_words)


def reminded_near(start, reminded, ids=None, title=None):
    """Whether a reminder is set for this match (kicking off at start,
    seconds; on channels ids, called title): one of reminded, the reminders
    ({start: {'title', 'ids'}}, load_reminders()), for the same match
    (same_match). Given only the reminders' times, or no ids or title, any
    reminder near in time counts."""
    for key in reminded:
        reminder = reminded[key] if isinstance(reminded, dict) else None
        reminder = reminder if isinstance(reminder, dict) else {}
        if same_match(key, reminder.get('ids'), reminder.get('title'), start, ids, title):
            return True
    return False


# ----- cards -----

def when(moment, now):
    local = moment.astimezone()
    today = now.astimezone().date()
    if local.date() == today:
        return 'Today %s' % kodi.clock(local)
    if local.date() == today + datetime.timedelta(days=1):
        return 'Tomorrow %s' % kodi.clock(local)
    return '%s %s' % (local.strftime('%a %d %b'), kodi.clock(local))


def left(stop, now):
    """A programme on now's time left, as YouTube TV's guide: '35 min left'
    (mapping.time_left's words), or '' when it has ended or isn't known."""
    if not stop or stop <= now:
        return ''
    from .mapping import time_left
    return time_left({'position': 1, 'total': 1 + (stop - now).total_seconds()})


def starts_in(start, now):
    """How long until a programme starts: 'Starts in 58 min', 'Starts in
    1 h 5 min', or '' when it has started or isn't known."""
    if not start or start <= now:
        return ''
    return 'Starts in %s' % left(start, now)[:-len(' left')]


def broadcast_stop(on):
    """When a Kodi broadcast (broadcastnow) ends, as an aware datetime, or
    None. Not strptime (guide_time): channels.utc_seconds."""
    from .channels import utc_seconds
    try:
        return datetime.datetime.fromtimestamp(utc_seconds(on['endtime']), datetime.timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def percent(start, stop, now):
    span = (stop - start).total_seconds()
    return str(int(max(0, min(100, (now - start).total_seconds() * 100 / span)))) if span > 0 else ''


def match_card(match, channels, now, reminded=(), known=(), thumb='', leagues=()):
    """A match's card: watch it when it's on, else a reminder; its backdrop
    (backdrop()), and thumb (its fixture's picture) for a card without one."""
    card = guide_match_card(match, channels, now, reminded)
    if card:
        if not card['art.landscape'] and thumb:  # the card's picture and the page's backdrop alike
            card['art.landscape'] = card['art.fanart'] = thumb
        backdrop(card, match['title'], known, leagues)
    return card


SIDE_COMMON = {'league', 'premier', 'test', 'cup', 'final', 'match', 'live', 'international', 'series',
               'women', 'men', 'highlights', 'day', 'round', 'football', 'cricket', 'rugby'}


def sides(title):
    """A fixture's distinctive words ("2nd T20: Australia v England" ->
    {australia, england}), to find another meeting of the same sides."""
    return {w for w in re.findall(r'[a-z]{4,}', (title or '').lower()) if w not in SIDE_COMMON}


def share_pictures(cards):
    """A card without a picture takes the picture of another card of the
    same sides (2nd T20: Australia v England's for Australia v England), as
    its card and backdrop."""
    pictured = [(sides(c.get('card.title')), c['art.landscape']) for c in cards if c.get('art.landscape')]
    for card in cards:
        if card.get('art.landscape'):
            continue
        words = sides(card.get('card.title'))
        picture = next((p for found, p in pictured if len(words & found) >= 2), '')
        if picture:
            card['art.landscape'] = card['art.fanart'] = picture
    return cards


def fixture_thumb(fixtures, title, start, window):
    """A fixture's picture for a guide match: the fixture at its time, else
    the nearest with the same sides (TheSportsDB's are the two badges, right
    for any meeting of them); '' when none."""
    thumb = next((f.get('thumb') or '' for _, f in fixtures if abs(f['start'] - start) <= window and f.get('thumb')), '')
    if thumb:
        return thumb
    words = sides(title)
    same = [(abs(f['start'] - start), f['thumb']) for _, f in fixtures
            if f.get('thumb') and len(words & sides(f.get('title'))) >= 2]
    return min(same)[1] if same else ''


def guide_match_card(match, channels, now, reminded=()):
    ids = [str(channels[n]['channelid']) for n in match['channels'] if n in channels]
    if not ids:
        return None
    on = match['start'] <= now < match['stop']
    count = len(ids)
    feeds = '%d channel%s' % (count, '' if count == 1 else 's')
    key = '%d' % int(match['start'].timestamp())
    if on:
        sub = feeds  # Skyline's LIVE tag (tv.tag) says it's on
        action = ('%s?mode=play_channel&id=%s' % (PLUGIN, ids[0]) if count == 1 else
                  '%s?mode=tv_watch&ids=%s' % (PLUGIN, ','.join(ids)))
    else:
        # The time alone, as Sky OS 2.0's UPCOMING cards (the channels came after it and
        # pushed it to "Today 17:45 · 1 ch..." on a card).
        sub = when(match['start'], now)
        if reminded_near(int(key), reminded, ids, match['title']):
            sub += ' · reminder set'
        action = '%s?mode=tv_remind&start=%s&ids=%s&title=%s' % (PLUGIN, key, ','.join(ids), quote(match['title']))
    logo = channels[match['channels'][0]].get('icon', '') if match['channels'][0] in channels else ''
    art = match.get('icon') or ''
    # label and type: a skin's list item shows only with them (rows.py's cards
    # have both); Skyline doesn't pass type on for the TV page's cards.
    return {'type': 'tv', 'label': match['title'], 'card.title': match['title'], 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': match['title'], 'hero.meta': '%s – %s' % (when(match['start'], now),
                                                                   kodi.clock(match['stop'].astimezone())),
            'hero.facts': '  ·  '.join(part for part in (
                '%s – %s' % (when(match['start'], now), kodi.clock(match['stop'].astimezone())),
                match['channels'][0] if match['channels'][0] in channels else '') if part),
            'hero.detail': '  ·  '.join(n for n in match['channels'] if n in channels),
            'plot': match.get('desc', ''), 'percent': percent(match['start'], match['stop'], now) if on else '',
            'left': left(match['stop'], now) if on else '',
            'art.landscape': art, 'art.fanart': art, 'tv.logo': logo, 'tv.play': action,
            # Sky OS 2.0's tag on the card: LIVE (red) while it's on, UPCOMING (grey) before.
            'tv.tag': 'LIVE' if on else 'UPCOMING'}


def times(on):
    """'17:30 – 20:15' from a Kodi broadcast's start and end (UTC), or ''.
    Not strptime (guide_time): channels.utc_seconds."""
    from .channels import utc_seconds
    try:
        start, stop = (utc_seconds(on[key]) for key in ('starttime', 'endtime'))
    except (KeyError, TypeError, ValueError):
        return ''
    return '%s – %s' % (kodi.clock(start), kodi.clock(stop))


def channel_card(channel, now, picture='', known=(), leagues=()):
    """A channel's card: what's on it, and its backdrop (backdrop())."""
    card = plain_channel_card(channel, now, picture)
    return backdrop(card, (channel.get('broadcastnow') or {}).get('title') or '', known, leagues)


def fixture_card(fixture, team, now, reminded=(), unknown='channel not known yet'):
    """A known team's next fixture the guide doesn't list yet: a reminder
    (no channels to offer: when it's due, the guide opens)."""
    start = datetime.datetime.fromtimestamp(fixture['start'], datetime.timezone.utc)
    sub = '%s · %s' % (when(start, now), unknown)
    if reminded_near(fixture['start'], reminded, (), fixture['title']):
        sub += ' · reminder set'
    facts = '  ·  '.join(part for part in (when(start, now), fixture.get('league'), fixture.get('venue')) if part)
    card = {'type': 'tv', 'label': fixture['title'], 'card.title': fixture['title'], 'card.sub': sub,
            'card.wide_sub': sub, 'hero.title': fixture['title'], 'hero.meta': when(start, now), 'hero.facts': facts,
            'plot': '', 'percent': '', 'art.landscape': fixture.get('thumb') or '', 'art.fanart': '',
            'tv.logo': team.get('badge') or '',
            'tv.play': '%s?mode=tv_remind&start=%d&ids=&title=%s' % (PLUGIN, fixture['start'], quote(fixture['title'])),
            'tv.tag': 'UPCOMING'}
    card.update(team_art(team, fixture['title']))
    return card


def without_marks(title):
    """A programme's title without its live mark ("ᴸᶦᵛᵉ", which Kodi's fonts
    draw badly)."""
    return ' '.join(LIVE_MARKS.sub('', title or '').split())


def plain_channel_card(channel, now, picture=''):
    on = channel.get('broadcastnow') or {}
    title = on.get('title') or ''
    progress = on.get('progresspercentage')
    # A lead-in counts down to its event, which starts when it ends: no
    # progress bar or time left, which would read as the event's.
    lead_in = bool(LEAD_IN.match(title))
    # The hero: the programme's whole title, as the guide gives it ("Saturday
    # Night Football : Nottingham Forest v Manchester City"), as the TV page's
    # hero shows what's playing (without_marks, the service's tv.playing_title).
    return {'type': 'tv', 'label': channel.get('label') or '', 'card.title': channel.get('label') or '', 'card.sub': title,
            'card.wide_sub': title,
            'hero.title': without_marks(title) or channel.get('label') or '',
            'hero.meta': channel.get('label') or '',
            'hero.facts': '  ·  '.join(part for part in (channel.get('label') or '', '' if lead_in else times(on)) if part),
            'plot': on.get('plot') or '',
            'percent': str(int(progress)) if progress and not lead_in else '',
            'left': starts_in(broadcast_stop(on), now) if lead_in else left(broadcast_stop(on), now),
            # The programme's picture, else (tv.logo) the channel's logo, which a
            # skin centres: a logo cropped to fill a landscape card is a mess.
            'art.landscape': picture, 'art.fanart': picture, 'tv.logo': channel.get('icon') or '',
            'tv.play': '%s?mode=play_channel&id=%s' % (PLUGIN, channel.get('channelid'))}


def catchup_card(entry, channel, now):
    """A programme that has ended, played from its channel's catch-up."""
    title = without_marks(entry['title']) or channel.get('label') or ''
    local = entry['start'].astimezone()
    day = 'Today' if local.date() == now.astimezone().date() else local.strftime('%a')
    span = '%s %s – %s' % (day, kodi.clock(local), kodi.clock(entry['stop'].astimezone()))
    sub = '%s · %s' % (channel.get('label') or '', span)
    art = entry.get('icon') or ''
    return {'type': 'tv', 'label': title, 'card.title': title, 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': title, 'hero.meta': channel.get('label') or '',
            'hero.facts': '  ·  '.join(part for part in (channel.get('label') or '', span) if part),
            'plot': entry.get('desc') or '', 'percent': '', 'left': 'Catch up',
            'art.landscape': art, 'art.fanart': art, 'tv.logo': channel.get('icon') or '',
            'tv.play': '%s?mode=play_catchup&channel=%s&start=%d' % (PLUGIN, channel.get('channelid'),
                                                                     int(entry['start'].timestamp()))}


def team_catchup(ended, channels, teams, now):
    """My teams' catch-up cards: the matches (shown live) and highlights
    that mentioned a team (title or description, as its live cards) and
    ended within TEAM_BACK, on a channel with catch-up; not archive replays
    or filler. A programme shown more than once (highlights' repeats, a
    match's feeds) is one card, its latest showing on its best feed; newest
    first, at most TEAM_CATCHUP."""
    archive = {name: c for name, c in channels.items() if c.get('hasarchive')}
    mine = [e for e in ended if e['name'] in archive and now - e['stop'] <= TEAM_BACK and not LEAD_IN.match(e['title'])
            and (e.get('live') or HIGHLIGHTS.search(e['title']))
            and any(mentions(e['title'], t, teams) or mentions(e['desc'], t, teams) for t in teams)]
    picks = []
    for match in group(mine, same_title):
        latest = max(e['start'] for e in match['entries'])
        best = min((e for e in match['entries'] if latest - e['start'] <= MATCH_WINDOW),
                   key=lambda e: (feed_rank(e['name']), e['name']))
        picks.append(dict(best, title=match['title'] or best['title']))
    picks.sort(key=lambda e: e['stop'], reverse=True)
    return [catchup_card(e, archive[e['name']], now) for e in picks[:TEAM_CATCHUP]]


def catchup(ended, channels, recent, now):
    """The Catch up row: live matches that ended within SPORT_BACK (one card a
    match, its best feed with catch-up), then what the recent channels showed
    within RECENT_BACK; only on channels with catch-up, newest first."""
    archive = {name: c for name, c in channels.items() if c.get('hasarchive')}
    picks = []
    sport = [e for e in ended if e.get('live') and e['name'] in archive and now - e['stop'] <= SPORT_BACK]
    for match in group(sport, same_title):
        best = next(e for e in sorted(match['entries'], key=lambda e: (feed_rank(e['name']), e['name'])))
        picks.append(dict(best, title=match['title'] or best['title']))
    recent_names = [c.get('label') for c in recent if c.get('label') in archive][:RECENT_CATCHUP]
    picks += [e for e in ended if e['name'] in recent_names and now - e['stop'] <= RECENT_BACK
              and not e.get('live')]
    seen, cards = set(), []
    for entry in sorted(picks, key=lambda e: e['stop'], reverse=True):
        key = (entry['name'], int(entry['start'].timestamp()))
        if key in seen:
            continue
        seen.add(key)
        cards.append(catchup_card(entry, archive[entry['name']], now))
    return cards[:CARDS]


def quote(text):
    from urllib.parse import quote as url_quote
    return url_quote(text, safe='')


def group_rows(channels, groups, now, pictures, known=(), leagues=()):
    """{group row: [card]} and {group row: title}: each of the guide's
    groups (the playlist's, in its order; groups: {channel name: group}),
    every channel in it by number, with what's on, up to GROUP_ROWS. A
    group with nothing on any of its channels has no row: the Match day
    channel's guide is empty between its team's matches."""
    order = []
    for group in (groups or {}).values():
        if group and group not in order:
            order.append(group)
    in_group = {group: [c for name, c in channels.items() if (groups or {}).get(name) == group] for group in order}
    order = [group for group in order if any((c.get('broadcastnow') or {}).get('title') for c in in_group[group])]
    if MATCH_DAY in order and any(on_now(c) for c in in_group[MATCH_DAY]):
        order.remove(MATCH_DAY)
        order.insert(0, MATCH_DAY)
    cards, titles = {}, {}
    for key, group in zip(GROUP_ROWS, order):
        members = in_group[group]
        if group == MATCH_DAY:  # the team's channel between its matches has nothing on
            members = [c for c in members if (c.get('broadcastnow') or {}).get('title')]
        members.sort(key=lambda c: (c.get('channelnumber') or 10 ** 6, c.get('label') or ''))
        cards[key] = [channel_card(c, now, pictures.get(c.get('label'), ''), known, leagues) for c in members[:CARDS]]
        if group == MATCH_DAY:
            cards[key] = [match_day_card(card) for card in cards[key]]
        titles[key] = group
    return cards, titles


def on_now(channel):
    """Whether a channel has a programme on now, not a lead-in to one."""
    title = (channel.get('broadcastnow') or {}).get('title') or ''
    return bool(title) and not LEAD_IN.match(title)


def match_day_card(card):
    """A Match day channel's card titled by its match (a lead-in's too:
    "Next: Ipswich v Aston Villa at 17:30"), its channel below. Its picture
    is the guide's (the playlist server gives every match one)."""
    title = without_marks(card.get('card.sub') or '')
    found = LEAD_IN_MATCH.match(title)
    title = found.group('match') if found else title
    if not title:
        return card
    channel = card.get('card.title') or ''
    return dict(card, **{'label': title, 'card.title': title, 'card.sub': channel, 'card.wide_sub': channel})


def upcoming(entries, channels, now, reminded=(), known=(), leagues=(), groups=None):
    """Coming up live's cards: the live programmes starting after now and
    within UPCOMING_AHEAD, the same event on several channels as one card
    (by its title), soonest first."""
    cards = []
    for match in upcoming_matches(entries, now, groups):
        card = match_card(match, channels, now, reminded, known, '', leagues)
        if card:
            cards.append(card)
        if len(cards) >= CARDS:
            break
    return cards


def upcoming_matches(entries, now, groups=None, ahead=UPCOMING_AHEAD):
    """The live programmes starting after now and within ahead, the same
    event on several channels as one match (group()), soonest first: Coming
    up live's, and the Sports Hub's On TV (sportshub.py, two days ahead)."""
    # News channels' programmes are all live ("Lunchtime"): not events to look out for.
    groups = groups or {}
    soon = [e for e in entries if now < e['start'] <= now + ahead
            and 'news' not in (groups.get(e['name']) or '').lower()]
    # One event's titles differ by a competition in front ("Premier League :
    # Brentford v Everton", an event channel's "Premier League Brentford v
    # Everton"): the same event if one's title ends the other's, near in time.
    keys = {id(e): same_title(e) for e in soon}
    for e in soon:
        for other in soon:
            shorter = keys[id(other)]
            if shorter and len(shorter) < len(keys[id(e)]) and keys[id(e)].endswith(shorter) \
                    and abs(other['start'] - e['start']) <= MATCH_WINDOW:
                keys[id(e)] = shorter
    return group(soon, same=lambda e: keys[id(e)])


def rows(channel_list, entries, teams, now, reminded=(), pictures=None, known=(), fixtures=(),
         unknown='channel not known yet', leagues=(), groups=None, ended=(), removed=None):
    """{row: [card]} for the TV page. known: TheSportsDB's teams (theirs and
    the viewer's); fixtures: [(team, fixture)], the viewer's teams' next ones,
    a card each until the guide lists them. groups: {channel name: its
    playlist group}, for the group rows (group_rows); TITLES: their titles."""
    pictures = pictures or {}
    channels = {c.get('label'): c for c in channel_list if not c.get('hidden')}
    window = MATCH_WINDOW.total_seconds()
    team_cards = []
    for match in team_matches(entries, teams):
        start = match['start'].timestamp()
        thumb = fixture_thumb(fixtures, match['title'], start, window)
        card = match_card(match, channels, now, reminded, known, thumb, leagues)
        if card:
            team_cards.append((start, card))
    listed = [start for start, _ in team_cards]
    seen = set()
    for team, fixture in fixtures:
        if fixture['title'] in seen or any(abs(fixture['start'] - start) <= window for start in listed):
            continue
        seen.add(fixture['title'])
        team_cards.append((fixture['start'], fixture_card(fixture, team, now, reminded, unknown)))
    team_cards = share_pictures([card for _, card in sorted(team_cards, key=lambda pair: pair[0])])
    # Removed from Recent channels (long press: plugin's forget_channel) until watched again.
    removed = removed or {}
    def kept(channel):  # Kodi's own time can be a date string (no database read): then never removed
        when, gone = channel.get('lastplayed'), removed.get(str(channel.get('channelid')))
        return not (isinstance(when, (int, float)) and isinstance(gone, (int, float)) and when <= gone)
    recent = sorted((c for c in channels.values() if c.get('lastplayed') and kept(c)),
                    key=lambda c: c['lastplayed'], reverse=True)
    def recent_card(channel):  # a Match day channel's as in its row: the match, with a picture
        card = channel_card(channel, now, pictures.get(channel.get('label'), ''), known, leagues)
        if (groups or {}).get(channel.get('label')) == MATCH_DAY:
            card = match_day_card(card)
        return dict(card, **{'tv.recent': str(channel.get('channelid'))})
    team_cards += team_catchup(ended, channels, teams, now) if teams else []
    out = {TEAMS_ROW: team_cards[:CARDS], RECENT_ROW: [recent_card(c) for c in recent[:CARDS]],
           CATCHUP_ROW: catchup(ended, channels, recent, now)}
    out[UPCOMING_ROW] = upcoming(entries, channels, now, reminded, known, leagues, groups)
    cards, titles = group_rows(channels, groups, now, pictures, known, leagues)
    out.update(cards)
    out[TITLES] = titles
    return out


TITLES = 'titles'  # rows()' {group row: its title}, beside the rows' cards
# Every channel's group (the TV page's leaves some out), from the last
# gather: the service's Sports Hub button (sportshub.sporty) asks it.
GROUPS = {}


def saved_titles(path=None):
    """The group rows' titles as last gathered, for the layout ({row: title})."""
    import json
    try:
        with open(path or os.path.join(kodi.profile_dir(), TITLES_FILE), encoding='utf-8') as handle:
            titles = json.load(handle)
        return titles if isinstance(titles, dict) else {}
    except (OSError, ValueError):
        return {}


def save_titles(titles, path=None):
    fileio.write_json(path or os.path.join(kodi.profile_dir(), TITLES_FILE), titles)


# ----- gathering it -----

CHANNEL_PROPERTIES = ['icon', 'lastplayed', 'hidden', 'broadcastnow', 'hasarchive', 'channelnumber']


def kodi_channels():
    """Kodi's TV channels, each's lastplayed when it was last watched (epoch
    seconds, from Kodi's database: JSON-RPC's lacks the preview's fix)."""
    answer = kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv', properties=CHANNEL_PROPERTIES) or {}
    found = answer.get('channels') or []
    from . import channels
    try:
        watched = channels.last_watched()
    except Exception as error:  # Kodi's own times, then
        kodi.log_warning('TV page: last watched: %s' % error)
        return found
    for channel in found:
        channel['lastplayed'] = watched.get(channel.get('channelid'), 0)
    return found


def with_playing(watched, playing, previews, now=None):
    """watched, with the channel playing full screen as watched now: Kodi
    writes a channel's time to its database only as it stops, so the channel
    you're watching was missing from Recent channels until then. A TV page
    preview (still in previews) doesn't count."""
    import time
    if playing is None or str(playing) in (previews or {}):
        return watched
    out = dict(watched)
    out[playing] = int(now or time.time())
    return out


FIXTURES_AHEAD = 30 * 86400  # a next fixture further off than this isn't shown


def sports(teams, now, path):
    """From TheSportsDB: the setting's teams, their next fixtures ([(team,
    fixture)]) and the leagues it knows; none if it can't be asked."""
    from . import sportsdb
    try:
        db = sportsdb.SportsDB(path, now.timestamp())
        known = db.teams(teams)
        fixtures = [(team, fixture) for team in known for fixture in db.next_fixtures(team)
                    if fixture['start'] < now.timestamp() + FIXTURES_AHEAD]
        leagues = db.leagues()
        db.keep()
        return known, fixtures, leagues
    except Exception as error:  # the rows don't need it
        kodi.log_warning('TheSportsDB: %s' % error)
        return [], [], []


def gather(teams, reminded=(), now=None):
    """The TV page's cards, from Kodi's channels and IPTV Simple's playlist and guide."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    channel_list = kodi_channels()
    if not channel_list:
        return {row: [] for row, _ in ROWS}
    from . import channels as channel_store
    try:
        playing = playing_channel()
        times = with_playing({c.get('channelid'): c.get('lastplayed') or 0 for c in channel_list}, playing,
                             channel_store.load_previews())
        for channel in channel_list:
            channel['lastplayed'] = times.get(channel.get('channelid'), 0)
    except Exception as error:  # Kodi's database times, then
        kodi.log_warning('TV page: playing channel: %s' % error)
    playlist, guide = sources(kodi.addon_data_dir())
    entries, pictures, groups, ended = [], {}, {}, []
    if playlist and guide:
        text = read(playlist).decode('utf-8', 'replace')
        names, groups = playlist_names(text), playlist_groups(text)
        GROUPS.clear()
        GROUPS.update(all_groups(text))
        kodi.set_property('tv.uhd', playlist_uhd(text))
        entries = programmes(read(guide), names, now, pictures, ended)
    from .sportsdb import CACHE as SPORTSDB_FILE  # the Sports page's club channels share it
    known, fixtures, leagues = sports(teams, now, os.path.join(kodi.profile_dir(), SPORTSDB_FILE))
    from . import channels
    cards = rows(channel_list, entries, teams, now, reminded, pictures, known, fixtures, kodi.string(30228), leagues,
                 groups, ended, channels.load_removed())
    add_tints(cards, picture_tints(playlist))
    return cards


def fill_reminders(cards, path=None):
    """A reminder set on a fixture before the guide listed it has no
    channels: given them once a My teams card for the same match
    (same_match: another team's match near it is not) has some."""
    from urllib.parse import parse_qs, urlparse
    reminders = load_reminders(path)
    missing = [start for start, reminder in reminders.items() if not reminder_ids(reminder.get('ids'))]
    if not missing:
        return
    changed = False
    for card in cards.get(TEAMS_ROW) or []:
        query = parse_qs(urlparse(card.get('tv.play') or '').query)
        ids = reminder_ids((query.get('ids') or [''])[0].split(','))
        start = (query.get('start') or [''])[0]
        if (query.get('mode') or [''])[0] != 'tv_remind' or not ids or not start.isdigit():
            continue
        title = (query.get('title') or [''])[0] or card.get('card.title') or ''
        for key in missing:
            if same_match(key, (), reminders[key].get('title'), start, ids, title):
                reminders[key]['ids'] = ids
                changed = True
    if changed:
        save_reminders(reminders, path)


# ----- reminders and choosing a feed (the plugin's tv_remind and tv_watch) -----

REMINDERS = 'tv_reminders.json'
REMIND_EARLY = 60  # seconds before kick-off
REMIND_LATE = 15 * 60  # still worth saying after kick-off


def reminders_path():
    return os.path.join(kodi.profile_dir(), REMINDERS)


def load_reminders(path=None):
    import json
    try:
        with open(path or reminders_path(), encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def save_reminders(reminders, path=None):
    path = path or reminders_path()
    fileio.write_json(path, reminders)


def toggle_reminder(start, ids, title, path=None):
    """Set a match's reminder, or remove it if set; whether it's set now.
    ids: the match's channels (a list; one id as a string is taken whole)."""
    reminders = load_reminders(path)
    ids = reminder_ids(ids)
    # Set on the fixture (TheSportsDB's kick-off), removed from the guide's
    # card (its channel's start), or the other way round: the same match
    # (same_match). Another match near it in time keeps its reminder.
    same = [key for key, reminder in reminders.items() if isinstance(reminder, dict)
            and same_match(key, reminder.get('ids'), reminder.get('title'), start, ids, title)]
    removed = load_reminders(removed_path(path))
    if same:
        for key in same:
            removed[key] = reminders.pop(key)  # set_reminder doesn't set it again
        save_reminders(reminders, path)
        save_removed(removed, path)
        return False
    add_reminder(reminders, start, ids, title)
    save_reminders(reminders, path)
    again = {key: reminder for key, reminder in removed.items() if not isinstance(reminder, dict)
             or not same_match(key, reminder.get('ids'), reminder.get('title'), start, ids, title)}
    if again != removed:
        save_removed(again, path)
    return True


def add_reminder(reminders, start, ids, title, **more):
    """The file is keyed by kick-off: another match at the same time takes
    the next free second (its reminder still comes at kick-off)."""
    key = str(start)
    while key in reminders and key.isdigit():
        key = str(int(key) + 1)
    reminders[key] = dict({'title': title, 'ids': ids}, **more)


REMOVED = 'tv_reminders_removed.json'  # reminders removed: set_reminder leaves their matches alone
REMOVED_KEPT = 2 * 86400  # seconds after kick-off a removed one is forgotten


def removed_path(path=None):
    return os.path.join(os.path.dirname(path or reminders_path()), REMOVED)


def save_removed(removed, path=None):
    import time
    now = time.time()
    save_reminders({key: reminder for key, reminder in removed.items()
                    if key.isdigit() and int(key) > now - REMOVED_KEPT}, removed_path(path))


def set_reminder(start, ids, title, path=None):
    """A match's reminder set by itself (sportshub.remind_team): not if one
    is set for it already, nor if one was removed (toggle_reminder keeps
    those). Whether it was set."""
    reminders, ids = load_reminders(path), reminder_ids(ids)
    for kept in (reminders, load_reminders(removed_path(path))):
        if any(isinstance(r, dict) and same_match(key, r.get('ids'), r.get('title'), start, ids, title)
               for key, r in kept.items()):
            return False
    add_reminder(reminders, start, ids, title, auto=1)
    save_reminders(reminders, path)
    return True


def due_reminders(now_seconds, path=None):
    """Reminders whose kick-off is now (taken out of the file), and any
    long past (dropped)."""
    reminders = load_reminders(path)
    due, keep = [], {}
    for start, reminder in reminders.items():
        offset = now_seconds - int(start)
        if offset >= -REMIND_EARLY and offset <= REMIND_LATE:
            # Its channels as a list, even one saved as a bare string (reminder_ids).
            due.append(dict(reminder, start=start, ids=reminder_ids(reminder.get('ids'))))
        elif offset < -REMIND_EARLY:
            keep[start] = reminder
    if keep != reminders:
        save_reminders(keep, path)
    return due


def channel_names(ids):
    names = []
    for channel_id in ids:
        details = kodi.jsonrpc('PVR.GetChannelDetails', channelid=int(channel_id)) or {}  # its label comes always
        names.append((details.get('channeldetails') or {}).get('label') or channel_id)
    return names


def watch(ids):
    """Choose one of a match's channels (English and UHD first) and play it."""
    import xbmcgui
    ids = reminder_ids(ids)
    if not ids:
        return
    choice = 0 if len(ids) == 1 else xbmcgui.Dialog().select(kodi.string(30227), channel_names(ids))
    if choice >= 0:
        kodi.jsonrpc('Player.Open', item={'channelid': int(ids[choice])})


FULL_SCREEN = 'pvrplayback.switchtofullscreenchanneltypes'
PREVIEW_WAIT = 10  # seconds, for the channel to start before the setting goes back
# A provider allowing one stream at a time refused one opened 8 s after the
# last stopped ("Error in the HTTP2 framing layer"): the preview waits until
# STREAM_GAP after a stop, and tries again once, RETRY_AFTER later.
STREAM_GAP = 12
RETRY_AFTER = 8


def wait_after_stop(now_seconds, stopped_at):
    """Seconds to wait before opening a stream, given when the last stopped."""
    try:
        return max(0, STREAM_GAP - (now_seconds - int(stopped_at)))
    except (TypeError, ValueError):
        return 0


def last_channel(channel_list):
    """The channel watched most recently, or None."""
    watched = [c for c in channel_list if c.get('lastplayed') and not c.get('hidden')]
    return max(watched, key=lambda c: c['lastplayed']) if watched else None


TV_PAGE_SHOWN = 'Window.IsActive(home) + String.IsEqual(Window(Home).Property(silo.page),tv)'


def preview():
    """Skyline's TV page: the last channel watched, playing in the page's
    preview box. Kodi switches to full screen as a channel starts (its PVR
    setting): off for this one start, as it was once the channel plays."""
    import xbmc
    if xbmc.getCondVisibility('Player.HasMedia'):
        kodi.log('TV preview: something is playing already')
        return
    channel = last_channel(kodi_channels())
    if not channel:
        kodi.log('TV preview: no channel watched yet')
        return
    import time
    monitor = xbmc.Monitor()
    wait = wait_after_stop(time.time(), kodi.get_property('stopped_at'))
    kodi.log('TV preview: %s, after %d s' % (channel.get('label'), wait))
    # waitForAbort(0) waits for ever (no timeout): only when there's a wait.
    if wait and monitor.waitForAbort(wait):
        return
    open_windowed(channel['channelid'], attempts=2)


# ----- the preview following focus -----

FOLLOW_AFTER = 3  # seconds on a card before the preview changes to its channel


def card_channel(action):
    """The channel a TV page card plays (its tv.play): a channel's, or a live
    match's first (its best feed); None for a reminder."""
    from urllib.parse import parse_qs, urlparse
    query = parse_qs(urlparse(action or '').query)
    mode = (query.get('mode') or [''])[0]
    if mode == 'play_channel':
        found = (query.get('id') or [''])[0]
    elif mode == 'tv_watch':
        found = (query.get('ids') or [''])[0].split(',')[0]
    else:
        return None
    return int(found) if found.isdigit() else None


def playing_channel():
    """The Live TV channel playing, by its Kodi id, or None."""
    for player in kodi.jsonrpc('Player.GetActivePlayers') or []:
        item = (kodi.jsonrpc('Player.GetItem', playerid=player['playerid'], properties=[]) or {}).get('item') or {}
        if item.get('type') == 'channel':
            return item.get('id')
    return None


# Every channel as Live TV's banner, its neighbours' cards and the mini guide
# need it: read once as the channel or programme changes (the service's
# publish_tv_title), where each of them read it again.
LIVE_FIELDS = ['channelnumber', 'icon', 'broadcastnow', 'broadcastnext', 'hidden', 'hasarchive']


def live_channels():
    return (kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv', properties=LIVE_FIELDS)
            or {}).get('channels') or []


NOW_KEEP = 60  # seconds the channels' current pictures are kept (channel_now)
_now_cache = {'at': 0, 'by_name': {}}


def channel_now(name, now=None, found=None):
    """(picture, live) of what a channel shows now, by its name (the banner's
    channel, browsed or playing): the guide's picture and Live category. Every
    channel's, read from Kodi at most each NOW_KEEP seconds (or for a channel
    not seen), so browsing channels in the banner needs no lookup; found:
    Kodi's channels just read (live_channels), kept instead."""
    import time
    now = now or time.time()
    if found or name not in _now_cache['by_name'] or now - _now_cache['at'] >= NOW_KEEP:
        from .channels import is_live
        found = found or (kodi.jsonrpc('PVR.GetChannels', channelgroupid='alltv', properties=['broadcastnow', 'icon'])
                          or {}).get('channels') or []
        _now_cache['by_name'] = {c.get('label'): ((c.get('broadcastnow') or {}).get('thumbnail') or '',
                                                  is_live((c.get('broadcastnow') or {}).get('genre')))
                                 for c in found}
        _now_cache['logos'] = {c.get('label'): c.get('icon') or '' for c in found}
        _now_cache['at'] = now
    return _now_cache['by_name'].get(name, ('', False))


def channel_logo(name, now=None):
    """A channel's logo by its name, from channel_now's cache: Skyline's guide
    shows the focused programme's channel logo, which Kodi 21 gives guide
    programmes no label for (their ListItem.Icon is the picture)."""
    channel_now(name, now)
    return _now_cache.get('logos', {}).get(name, '')


class Follower(object):
    """The TV page's preview follows focus (the service's every second): a
    card rested on for FOLLOW_AFTER plays its channel in the backdrop, as
    Netflix's billboard plays the focused title's trailer."""

    def __init__(self):
        self.channel, self.since, self.switching = None, 0, False

    def focused(self):
        """The focused card's channel, while the TV page's preview plays."""
        import xbmc
        if not xbmc.getCondVisibility(TV_PAGE_SHOWN + ' + VideoPlayer.Content(LiveTV) + !Player.Paused'):
            return None
        row = xbmc.getInfoLabel('Window(Home).Property(silo.row)')
        if not row.isdigit() or not xbmc.getCondVisibility('Control.HasFocus(%s)' % row):
            return None
        return card_channel(xbmc.getInfoLabel('Container(%s).ListItem.Property(home.tv.play)' % row))

    def tick(self, now):
        channel = self.focused()
        if channel != self.channel:
            self.channel, self.since = channel, now
            return
        if channel is None or self.switching or now - self.since < FOLLOW_AFTER:
            return
        self.since = float('inf')  # once for this rest
        import threading
        self.switching = True
        thread = threading.Thread(target=self.switch, args=(channel,), name='silokodi-tv-follow')
        thread.daemon = True
        thread.start()

    def switch(self, channel):
        try:
            if playing_channel() != channel:
                kodi.log('TV preview: following focus to channel %d' % channel)
                from . import channels
                channels.note_preview(channel)  # browsing isn't watching (On now's order)
                open_windowed(channel)
        except Exception as error:  # never let it stop the service
            kodi.log_warning('TV preview follow: %s' % error)
        finally:
            self.switching = False


def open_windowed(channel_id, attempts=1):
    """Play a channel behind the TV page (not full screen: Kodi's PVR setting
    off for this start); True once it shows video."""
    import xbmc
    monitor = xbmc.Monitor()
    # Started: video, from another channel than the one playing before (if any).
    was = xbmc.getInfoLabel('VideoPlayer.ChannelName') if xbmc.getCondVisibility('Player.HasMedia') else ''

    def started():
        return xbmc.getCondVisibility('Player.HasVideo') and (not was or xbmc.getInfoLabel('VideoPlayer.ChannelName') != was)
    before = (kodi.jsonrpc('Settings.GetSettingValue', setting=FULL_SCREEN) or {}).get('value')
    try:
        if before:
            kodi.jsonrpc('Settings.SetSettingValue', setting=FULL_SCREEN, value=0)
        for attempt in range(1, attempts + 1):
            if not xbmc.getCondVisibility(TV_PAGE_SHOWN):
                kodi.log('TV preview: the TV page isn\'t showing any more')
                return False  # the viewer moved on meanwhile
            kodi.jsonrpc('Player.Open', item={'channelid': int(channel_id)})
            for _ in range(PREVIEW_WAIT * 2):
                if started() or monitor.waitForAbort(0.5):
                    break
            if started() or attempt == attempts or monitor.waitForAbort(RETRY_AFTER):
                break
        return started()
    finally:
        if before:
            kodi.jsonrpc('Settings.SetSettingValue', setting=FULL_SCREEN, value=before)
