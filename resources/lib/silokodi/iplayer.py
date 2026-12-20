# -*- coding: utf-8 -*-
"""BBC iPlayer on Skyline's TV page and in its guide, played by the iPlayer WWW
add-on (plugin.video.iplayerwww, from Kodi's repository).

This add-on only reads iPlayer's public catalogue (ibl.api.bbc.co.uk: what is
on and its pictures, as the playlist's guide pictures do) and hands playback to
iPlayer WWW, which fetches the stream: it never asks the BBC for a stream itself.

- Highlights: Match of the Day's highlights of each Premier League match
  ("Newcastle United v Arsenal Highlights"), on iPlayer for about a week,
  the user's teams' (the My teams setting) first; and the full programmes.
- Continue watching: the BBC account's list, as iPlayer WWW reads it signed in.
- Ultra HD: the programmes whose episodes iPlayer has in UHD (ibl marks each
  version uhd/hdr), newest first; iPlayer WWW plays the best it can get.
- Watch on iPlayer: a BBC programme the guide has without catch-up, found on
  iPlayer by its channel and start time.
"""
import datetime
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from . import dates, kodi

ADDON = 'plugin.video.iplayerwww'
PLUGIN = 'plugin://plugin.video.kodiconnectforsilo/'
IBL = 'https://ibl.api.bbc.co.uk/ibl/v1/'
MATCH_OF_THE_DAY = 'b007t9y1'
HIGHLIGHTS = re.compile(r'^(?P<match>.+?)\s+Highlights$', re.I)
PICTURE = '832x468'
# The guide's BBC channels (Kodi's names) and the BBC's ids for their schedules.
CHANNELS = {'BBC One': 'bbc_one_london', 'BBC Two': 'bbc_two_england', 'BBC News': 'bbc_news24',
            'BBC Three': 'bbc_three', 'BBC Four': 'bbc_four'}
NEAR = 300  # seconds between the guide's start and the BBC's
KEEP = 15 * 60
# Match of the Day's list, asked again sooner: each match's highlights go up during
# the evening, and the row should have them soon after iPlayer does.
HIGHLIGHTS_KEEP = 3 * 60
# The categories scanned for Ultra HD programmes (ibl has no UHD list; one
# scan is ~27 calls, ~10 s, so it is kept UHD_KEEP).
UHD_CATEGORIES = ('drama-and-soaps', 'films', 'documentaries', 'science-and-nature', 'history', 'comedy',
                  'entertainment', 'sport', 'music', 'arts', 'food', 'lifestyle')
UHD_PAGE = 200
UHD_KEEP = 6 * 3600
UHD_CARDS = 30
UHD = {}
AGENT = {'User-Agent': 'Mozilla/5.0 (Linux; Kodi) KodiConnectForSilo'}
CACHE = {}  # address: (when, answer, kept for): what get() keeps, each until its own keep
SESSIONS = []  # one requests.Session for ibl: a call reuses its connection (each was a new TLS handshake)
# Episode pid: its programme (ibl's tleo_id), for the service's life: an episode's never changes, and
# Continue watching's were asked again every KEEP. At most PROGRAMMES_MOST (past that it starts again).
PROGRAMMES = {}
PROGRAMMES_MOST = 1000


def installed():
    """Whether iPlayer WWW is installed and enabled (it plays everything here)."""
    try:
        details = kodi.jsonrpc('Addons.GetAddonDetails', addonid=ADDON, properties=['enabled']) or {}
    except Exception:
        return False
    return bool((details.get('addon') or {}).get('enabled'))


def session():
    if not SESSIONS:
        import requests
        made = requests.Session()
        made.headers.update(AGENT)
        SESSIONS[:] = [made]
    return SESSIONS[0]


def get(path, keep=KEEP, store=True, **query):
    """An ibl answer, kept keep seconds; {} when it can't be read. store False: read and not
    kept (the UHD scan's pages: 200 programmes each, and UHD keeps what it needs of them).
    Answers past their keep go as another is kept (all were kept for good)."""
    url = IBL + path + ('?' + urlencode(query) if query else '')
    now = time.time()
    kept = CACHE.get(url)
    if kept and now - kept[0] < keep:
        return kept[1]
    try:
        answer = session().get(url, timeout=15).json()
    except Exception as error:
        kodi.log_warning('iPlayer: %s: %s' % (path, error))
        answer = {}
    if store:
        for old, (at, _, kept_for) in list(CACHE.items()):
            if now - at >= kept_for:
                CACHE.pop(old, None)
        CACHE[url] = (now, answer, keep)
    return answer


def picture(images):
    """An ibl picture (a "{recipe}" address) at the cards' size."""
    found = (images or {}).get('standard') or (images or {}).get('promotional') or ''
    return found.replace('{recipe}', PICTURE) if '{recipe}' in found else found


def episode_path(pid, title, image='', plot=''):
    """iPlayer WWW's own address for an episode, as its lists give it (mode 202
    plays it at once, as its autoplay setting does)."""
    return 'plugin://%s/?%s' % (ADDON, urlencode([
        ('url', 'https://www.bbc.co.uk/iplayer/episode/%s' % pid), ('mode', '202'), ('name', title),
        ('iconimage', image), ('description', plot), ('subtitles_url', ''), ('episode_id', ''),
        ('stream_id', ''), ('resume_time', ''), ('total_time', ''), ('replay_chan_id', '')]))


# A simulcast's service (ibl's) and iPlayer WWW's live channel for it: its HD
# one where there is one (others are the same id).
LIVE_CHANNELS = {'bbc_one_london': 'bbc_one_hd', 'bbc_three': 'bbc_three_hd', 'bbc_four': 'bbc_four_hd',
                 'bbc_scotland': 'bbc_scotland_hd', 'bbc_one_scotland': 'bbc_one_scotland_hd',
                 'bbc_one_wales': 'bbc_one_wales_hd', 'bbc_one_northern_ireland': 'bbc_one_northern_ireland_hd'}


def on_air_service(episode):
    """The service an ibl episode is on now, when its only version is the
    simulcast (it's still being broadcast), else None."""
    versions = episode.get('versions') or []
    if not episode.get('live') or not versions or any(v.get('kind') != 'simulcast' for v in versions):
        return None
    return versions[0].get('service_id') or None


def live_path(path):
    """iPlayer WWW's channel address, from the programme's start, for an
    episode address whose episode is still on air; else None. iPlayer WWW
    asks for an episode's simulcast as on-demand video, whose 1080p sets
    don't serve it, so it played at 720p; its channel route asks for live
    video (1080p)."""
    query = parse_qs(urlsplit(path).query)
    url = ''.join(query.get('url') or [])
    if query.get('mode') != ['202'] or '/iplayer/episode/' not in url:
        return None
    pid = url.rstrip('/').rsplit('/', 1)[-1]
    episodes = get('episodes/%s' % pid, keep=60).get('episodes') or []
    service = on_air_service(episodes[0]) if episodes else None
    if not service:
        return None
    return 'plugin://%s/?%s' % (ADDON, urlencode([
        ('url', LIVE_CHANNELS.get(service, service)), ('mode', '203'), ('name', ''.join(query.get('name') or [])),
        ('iconimage', ''.join(query.get('iconimage') or [])), ('watch_from_start', 'True')]))


def play_command(path):
    """This add-on's mode that plays an iPlayer WWW address (cards run it with
    RunPlugin; iPlayer WWW's items need playing, not running)."""
    return '%s?%s' % (PLUGIN, urlencode({'mode': 'iplayer', 'path': path}))


def released(value):
    """ibl's "21 Nov 2026" as a date, or None (dates.read_day: not strptime)."""
    return dates.read_day(value)


def episodes():
    """Match of the Day on iPlayer, newest first: each match's highlights
    ('match' its name) and the full programmes ('match' ''):
    [{'match', 'pid', 'picture', 'plot', 'day', 'length', 'until'}]."""
    found = []
    elements = (get('programmes/%s/episodes' % MATCH_OF_THE_DAY, keep=HIGHLIGHTS_KEEP, per_page=40, rights='web')
                .get('programme_episodes') or {}).get('elements') or []
    for episode in elements:
        if not episode.get('id'):
            continue
        match = HIGHLIGHTS.match(episode.get('subtitle') or '')
        version = (episode.get('versions') or [{}])[0]
        found.append({'match': match.group('match') if match else '', 'pid': episode['id'],
                      'picture': picture(episode.get('images')),
                      'plot': (episode.get('synopses') or {}).get('small') or '',
                      'day': released(episode.get('release_date')),
                      'length': ((version.get('duration') or {}).get('text') or ''),
                      'until': ((version.get('availability') or {}).get('end') or '')})
    return found


def day_name(day, today=None):
    """'Today', 'Yesterday', 'Sat 22 Nov'; '' for no day."""
    return '' if day is None else dates.recent_day(day, today or datetime.date.today(), dates.short_day)


def highlight_card(item, today=None):
    when = day_name(item['day'], today)
    sub = '  ·  '.join(part for part in ('Match of the Day', when) if part)
    path = episode_path(item['pid'], 'Match of the Day - %s Highlights' % item['match'], item['picture'], item['plot'])
    return {'type': 'tv', 'label': item['match'], 'card.title': item['match'], 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': item['match'], 'hero.meta': 'BBC iPlayer', 'hero.facts': '  ·  '.join(
                part for part in ('Match of the Day highlights', item['length'], when) if part),
            'plot': item['plot'], 'percent': '', 'left': item['length'] or 'Highlights',
            'art.landscape': item['picture'], 'art.fanart': item['picture'], 'tv.logo': '',
            'tv.play': play_command(path)}


def programme_card(item, today=None):
    """A full Match of the Day: titled by its day ("Saturday 22 November")."""
    when = day_name(item['day'], today)
    title = 'Match of the Day'
    path = episode_path(item['pid'], '%s - %s' % (title, item['day'].strftime('%d/%m/%Y') if item['day'] else ''),
                        item['picture'], item['plot'])
    sub = dates.long_day(item['day']) if item['day'] else ''
    return {'type': 'tv', 'label': title, 'card.title': title, 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': title, 'hero.meta': 'BBC iPlayer',
            'hero.facts': '  ·  '.join(part for part in (sub, item['length']) if part),
            'plot': item['plot'], 'percent': '', 'left': item['length'] or when,
            'art.landscape': item['picture'], 'art.fanart': item['picture'], 'tv.logo': '',
            'tv.play': play_command(path)}


def team_first(items, teams, mentions):
    """items with the teams' matches first (mentions: tvrows.mentions), each
    part newest first."""
    ours = [i for i in items if any(mentions(i['match'], team, teams) for team in teams)]
    return ours + [i for i in items if i not in ours]


def popular():
    """iPlayer's Most Popular, as its home page has it, most watched first:
    [{'title', 'subtitle', 'pid', 'picture', 'plot', 'length'}]."""
    found = []
    elements = (get('groups/popular/episodes', per_page=20, rights='web').get('group_episodes') or {}) \
        .get('elements') or []
    for episode in elements:
        if not episode.get('id') or not episode.get('title'):
            continue
        version = (episode.get('versions') or [{}])[0]
        found.append({'title': episode['title'], 'subtitle': episode.get('subtitle') or '', 'pid': episode['id'],
                      'picture': picture(episode.get('images')),
                      'plot': (episode.get('synopses') or {}).get('small') or '',
                      'length': ((version.get('duration') or {}).get('text') or '')})
    return found


def popular_card(item):
    sub = item['subtitle'] or 'BBC iPlayer'
    title = ' - '.join(part for part in (item['title'], item['subtitle']) if part)
    return {'type': 'tv', 'label': item['title'], 'card.title': item['title'], 'card.sub': sub, 'card.wide_sub': sub,
            'hero.title': item['title'], 'hero.meta': 'BBC iPlayer',
            'hero.facts': '  ·  '.join(part for part in (item['subtitle'], item['length']) if part),
            'plot': item['plot'], 'percent': '', 'left': item['length'],
            'art.landscape': item['picture'], 'art.fanart': item['picture'], 'tv.logo': '',
            'tv.play': play_command(episode_path(item['pid'], title, item['picture'], item['plot']))}


def uhd_programmes():
    """iPlayer's programmes with Ultra HD episodes, newest first (by when their
    UHD episode arrived): [{'title', 'pid', 'programme', 'episodes', 'subtitle',
    'picture', 'plot', 'length', 'hdr', 'category', 'added'}]; kept UHD_KEEP,
    the last list kept when a scan finds nothing."""
    if UHD.get('at') and time.time() - UHD['at'] < UHD_KEEP:
        return UHD['items']
    found = {}
    for category in UHD_CATEGORIES:
        page = 1
        while True:
            listing = get('categories/%s/programmes' % category, store=False, rights='web', per_page=UHD_PAGE,
                          page=page, sort='title').get('category_programmes') or {}
            for programme in listing.get('elements') or []:
                item = uhd_programme(programme)
                if item and item['programme'] not in found:
                    found[item['programme']] = item
            if not listing.get('elements') or page * UHD_PAGE >= (listing.get('count') or 0):
                break
            page += 1
    items = sorted(found.values(), key=lambda i: (i['added'], i['title']), reverse=True)
    if items or not UHD.get('items'):
        UHD.update(at=time.time(), items=items)
    return UHD['items']


def uhd_programme(programme):
    """A category listing's programme as uhd_programmes has it, or None when
    its episode (ibl's initial child: the newest) isn't Ultra HD."""
    for episode in programme.get('initial_children') or []:
        versions = [v for v in episode.get('versions') or [] if v.get('uhd')]
        if not versions or not episode.get('id') or not programme.get('id'):
            continue
        version = versions[0]
        return {'title': programme.get('title') or episode.get('title') or '', 'pid': episode['id'],
                'programme': programme['id'], 'episodes': programme.get('count') or 1,
                'subtitle': episode.get('subtitle') or '',
                'picture': picture(programme.get('images')) or picture(episode.get('images')),
                'plot': (programme.get('synopses') or {}).get('small') or
                        (episode.get('synopses') or {}).get('small') or '',
                'length': (version.get('duration') or {}).get('text') or '', 'hdr': bool(version.get('hdr')),
                'category': (programme.get('labels') or {}).get('category') or '',
                'added': (version.get('availability') or {}).get('start') or ''}
    return None


def programme_episodes_path(programme, title):
    """iPlayer WWW's list of a programme's episodes (its mode 121)."""
    return 'plugin://%s/?%s' % (ADDON, urlencode({'url': programme, 'mode': '121', 'name': title}))


def uhd_card(item):
    """A film or one-off plays; a series opens its episodes in iPlayer WWW."""
    quality = 'Ultra HD  ·  HDR' if item['hdr'] else 'Ultra HD'
    many = item['episodes'] > 1
    episodes = '%d episodes' % item['episodes'] if many else item['length']
    title = ' - '.join(part for part in (item['title'], item['subtitle']) if part)
    path = programme_episodes_path(item['programme'], item['title']) if many else \
        episode_path(item['pid'], title, item['picture'], item['plot'])
    return {'type': 'tv', 'label': item['title'], 'card.title': item['title'], 'card.sub': quality,
            'card.wide_sub': quality, 'hero.title': item['title'], 'hero.meta': 'BBC iPlayer',
            'hero.facts': '  ·  '.join(part for part in (quality, item['category'], episodes) if part),
            'plot': item['plot'], 'percent': '', 'left': episodes,
            'art.landscape': item['picture'], 'art.fanart': item['picture'], 'tv.logo': '',
            'tv.play': play_command(path)}


TAG = re.compile(r'\s*-\s*\[I\](.*?)\[/I\]\s*$')


def continue_watching():
    """The BBC account's Continue watching, as iPlayer WWW lists it signed in:
    [{'title', 'left', 'path', 'picture', 'plot'}]; [] when it can't (not
    installed or not signed in)."""
    listing = kodi.jsonrpc('Files.GetDirectory', directory='plugin://%s/?%s' % (ADDON, urlencode({
        'url': 'url', 'mode': '107', 'name': 'iPlayer: Continue Watching'})), media='files',
        properties=['art', 'thumbnail', 'plot', 'resume']) or {}
    items = []
    for entry in listing.get('files') or []:
        label = entry.get('label') or ''
        found = TAG.search(label)
        art = entry.get('art') or {}
        path = entry.get('file') or ''
        resume = entry.get('resume') or {}
        items.append({'title': TAG.sub('', label).strip(), 'left': found.group(1).strip() if found else '',
                      'path': path, 'plot': entry.get('plot') or '', 'programme': programme_of(path),
                      'position': resume.get('position') or 0, 'total': resume.get('total') or 0,
                      'picture': art.get('fanart') or art.get('thumb') or entry.get('thumbnail') or ''})
    return [i for i in items if i['title'] and i['path']]


EPISODE_PID = re.compile(r'/iplayer/episode/([a-z0-9]+)')


def programme_of(path):
    """The iPlayer programme (its series, or the film itself) an iPlayer WWW
    address plays, as Continue Watching's Remove takes it: ibl's tleo_id for
    the episode; '' when unknown."""
    found = EPISODE_PID.search(''.join(parse_qs(urlsplit(path).query).get('url') or []))
    if not found:
        return ''
    pid = found.group(1)
    if pid not in PROGRAMMES:
        episode = ((get('episodes/%s' % pid, rights='web').get('episodes') or [{}])[0]) or {}
        if not episode.get('tleo_id'):
            return ''  # ibl didn't say: asked again (its {} is kept KEEP)
        if len(PROGRAMMES) >= PROGRAMMES_MOST:
            PROGRAMMES.clear()
        PROGRAMMES[pid] = episode['tleo_id']
    return PROGRAMMES[pid]


def remove_watching(programme):
    """Take a programme off the BBC account's Continue Watching, as iPlayer
    WWW's own Remove does (signed in as the user)."""
    import xbmc
    xbmc.executebuiltin('RunPlugin(plugin://%s/?mode=301&episode_id=%s&url=url)' % (ADDON, programme))


def episode_line(title, plot):
    """Which episode a Continue watching item is (iPlayer WWW's description
    is "Programme - Episode": "Series 19: Episode 2", a match's highlights),
    else ''."""
    prefix = '%s - ' % title
    return plot[len(prefix):].strip() if title and plot.startswith(prefix) else ''


def continue_card(item):
    left = item['left'][:1].upper() + item['left'][1:] if item['left'] else ''
    # As Silo's Continue Watching: the programme, its episode, then where you are.
    sub = episode_line(item['title'], item['plot']) or 'BBC iPlayer'
    return {'type': 'tv', 'label': item['title'], 'card.title': item['title'], 'card.sub': sub,
            'card.wide_sub': sub, 'hero.title': item['title'], 'hero.meta': 'BBC iPlayer',
            'hero.facts': left, 'plot': item['plot'], 'left': left,
            # How far in (the account's resume point, as iPlayer WWW lists it): the card's bar.
            'percent': str(max(1, int(item['position'] * 100 / item['total'])))
            if item.get('total') and item.get('position') else '',
            'art.landscape': item['picture'], 'art.fanart': item['picture'], 'tv.logo': '',
            'tv.play': play_command(item['path']), 'tv.iplayer': item.get('programme') or ''}


def watched(folder=None):
    """The iPlayer episodes Kodi has played to the end (played from iPlayer
    WWW's lists or this add-on's cards): their ids, from Kodi's video
    database (read only); none when it can't be read."""
    import sqlite3
    from . import kodidb
    path, _ = kodidb.find_video_db(folder or kodi.database_dir())
    if not path:
        return set()
    try:
        db = sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=2)
        try:
            names = [row[0] for row in db.execute(
                "SELECT strFilename FROM files WHERE playCount > 0 AND strFilename LIKE ?",
                ('plugin://%s/%%' % ADDON,))]
        finally:
            db.close()
    except sqlite3.Error as error:
        kodi.log_warning('iPlayer: watched: %s' % error)
        return set()
    found = set()
    for name in names:
        url = ''.join(parse_qs(urlsplit(name).query).get('url') or [])
        match = EPISODE_PID.search(url)
        if match:
            found.add(match.group(1))
    return found


def played_at(folder=None):
    """When Kodi last played each iPlayer episode here ({episode id: Kodi's
    'YYYY-MM-DD HH:MM:SS'}, from its video database, read only); {} when it
    can't be read."""
    import sqlite3
    from . import kodidb
    path, _ = kodidb.find_video_db(folder or kodi.database_dir())
    if not path:
        return {}
    try:
        db = sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=2)
        try:
            rows = db.execute("SELECT strFilename, lastPlayed FROM files WHERE lastPlayed IS NOT NULL "
                              "AND strFilename LIKE ?", ('plugin://%s/%%' % ADDON,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error as error:
        kodi.log_warning('iPlayer: played: %s' % error)
        return {}
    found = {}
    for name, last in rows:
        match = EPISODE_PID.search(''.join(parse_qs(urlsplit(name).query).get('url') or []))
        if match and str(last) > found.get(match.group(1), ''):
            found[match.group(1)] = str(last)
    return found


# Telling the BBC an episode is watched, as iPlayer WWW's own progress reports
# do (its ipwww_progress): a play paused at the episode's end, sent with
# iPlayer WWW's signed-in BBC session (its saved cookies), so the account's
# Continue watching moves on to the next episode. Its cookies are only read,
# never logged or kept.
PLAYS = 'https://user.ibl.api.bbc.co.uk/ibl/v1/user/plays'
WWW_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0'


def duration_seconds(value):
    """An ISO 8601 duration ("PT58M10.73S") in whole seconds, or 0."""
    match = re.match(r'^P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?$', value or '')
    if not match:
        return 0
    hours, minutes, seconds = match.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + int(float(seconds or 0))


def episode_version(pid):
    """(version id, length in seconds) of an episode's main version, or None."""
    episode = ((get('episodes/%s' % pid, rights='web').get('episodes') or [{}])[0]) or {}
    versions = episode.get('versions') or []
    version = next((v for v in versions if v.get('kind') == 'original'), versions[0] if versions else None)
    if not version or not version.get('id'):
        return None
    return version['id'], duration_seconds((version.get('duration') or {}).get('value'))


def www_cookies(folder=None):
    """iPlayer WWW's saved BBC session (its iplayer.cookies), or None."""
    import os
    from http.cookiejar import LWPCookieJar
    path = os.path.join(folder or kodi.addon_data_dir(), ADDON, 'iplayer.cookies')
    if not os.path.exists(path):
        return None
    jar = LWPCookieJar(path)
    try:
        jar.load(ignore_discard=True)
    except Exception:
        return None
    return jar


def tell_bbc_watched(path, post=None, cookies=None):
    """Tell the BBC account an iPlayer WWW address's episode is watched.
    Whether the BBC took it."""
    match = EPISODE_PID.search(''.join(parse_qs(urlsplit(path).query).get('url') or []))
    found = episode_version(match.group(1)) if match else None
    jar = cookies if cookies is not None else www_cookies()
    if not found or not found[1] or jar is None:
        kodi.log('iPlayer: watched not sent to the BBC (%s)' % (
            'no episode' if not found else 'no length' if not found[1] else 'iPlayer WWW not signed in'))
        return False
    if post is None:
        import requests
        post = requests.post
    try:
        answer = post(PLAYS, json={'action': 'paused', 'id': match.group(1), 'offset': found[1],
                                   'version_id': found[0]},
                      headers={'User-Agent': WWW_AGENT}, cookies=jar, timeout=15)
        status = answer.status_code
    except Exception as error:
        kodi.log_warning('iPlayer: watched not sent to the BBC: %s' % type(error).__name__)
        return False
    kodi.log('iPlayer: watched sent to the BBC for %s: HTTP %s' % (match.group(1), status))
    return 200 <= status < 300


def card_episode(card):
    """The iPlayer episode a card plays (its tv.play's iPlayer WWW address), or ''."""
    path = ''.join(parse_qs(urlsplit(card.get('tv.play') or '').query).get('path') or [])
    match = EPISODE_PID.search(''.join(parse_qs(urlsplit(path).query).get('url') or []))
    return match.group(1) if match else ''


def mark_watched(cards, seen):
    """The cards whose episode Kodi has played get its watched tick (playcount)."""
    for card in cards:
        if card_episode(card) in seen:
            card['playcount'] = '1'
    return cards


def rows(teams, mentions):
    """{'iplayer_league', 'iplayer_motd', 'iplayer_continue', 'iplayer_popular',
    'iplayer_uhd'}: the TV page's iPlayer rows' cards (every match's
    highlights, the teams' first; the full programmes; Continue watching; Most
    popular; Ultra HD); all empty without iPlayer WWW."""
    if not installed():
        return {}
    items = episodes()
    try:
        watching = continue_watching()
    except Exception as error:  # the row stays empty
        kodi.log_warning('iPlayer: continue watching: %s' % error)
        watching = []
    matches = [i for i in items if i['match']]
    try:
        seen = watched()
    except Exception as error:  # the cards just have no ticks
        kodi.log_warning('iPlayer: watched: %s' % error)
        seen = set()
    return {'iplayer_league': mark_watched([highlight_card(i) for i in team_first(matches, teams, mentions)], seen),
            'iplayer_motd': mark_watched([programme_card(i) for i in items if not i['match']], seen),
            'iplayer_continue': mark_watched([continue_card(i) for i in watching], seen),
            'iplayer_popular': mark_watched([popular_card(i) for i in popular()], seen),
            'iplayer_uhd': mark_watched([uhd_card(i) for i in uhd_programmes()[:UHD_CARDS]], seen)}


# ----- a BBC programme from the guide -----

def find_episode(channel, start):
    """The iPlayer episode (pid, title, picture, plot) broadcast on channel
    (Kodi's name) at start (epoch seconds), or None."""
    service = CHANNELS.get(channel)
    if not service:
        return None
    day = datetime.datetime.fromtimestamp(start - 6 * 3600).strftime('%Y-%m-%dT00:00')
    elements = ((get('channels/%s/broadcasts' % service, per_page=200, from_date=day)
                 .get('broadcasts') or {}).get('elements') or [])
    best = None
    for broadcast in elements:
        try:
            when = datetime.datetime.fromisoformat((broadcast.get('scheduled_start') or '').replace('Z', '+00:00'))
        except ValueError:
            continue
        gap = abs(when.timestamp() - start)
        episode = broadcast.get('episode') or {}
        if gap <= NEAR and episode.get('id') and (best is None or gap < best[0]):
            best = (gap, episode)
    if not best:
        return None
    episode = best[1]
    title = ' - '.join(part for part in (episode.get('title'), episode.get('subtitle')) if part)
    return episode['id'], title, picture(episode.get('images')), (episode.get('synopses') or {}).get('small') or ''


def on_iplayer(channel):
    """Whether a channel's earlier programmes can be looked for on iPlayer."""
    return channel in CHANNELS and installed()


def play_programme(channel, start):
    """Play a BBC programme from the guide on iPlayer; False (with a notice)
    when iPlayer doesn't have it."""
    found = find_episode(channel, start)
    if not found:
        kodi.notify('Not on BBC iPlayer')
        kodi.log('iPlayer: nothing on %s at %s' % (channel, time.strftime('%d %b %H:%M', time.localtime(start))))
        return False
    pid, title, image, plot = found
    kodi.log('iPlayer: playing %s (%s) for %s at %s' % (pid, title, channel, time.strftime('%H:%M', time.localtime(start))))
    play(episode_path(pid, title, image, plot))
    return True


def resume_at(path):
    """Where an iPlayer WWW address resumes (its resume_time: Continue
    watching's, seconds), or 0."""
    try:
        return max(0.0, float((parse_qs(urlsplit(path).query).get('resume_time') or ['0'])[0] or 0))
    except ValueError:
        return 0.0


def play(path):
    """Play an iPlayer WWW address (its items need playing, not running), or
    open it when it's a list (a programme's episodes). Continue watching's
    resume where the account left off: iPlayer WWW puts the point only on its
    own list's items, so opened by address it's passed as the start."""
    if parse_qs(urlsplit(path).query).get('mode') == ['121']:
        import xbmc
        xbmc.executebuiltin('ActivateWindow(Videos,%s,return)' % path)
        return
    live = live_path(path)
    if live:
        kodi.log('iPlayer: still on air, playing its channel from the start: %s' % parse_qs(urlsplit(live).query)['url'][0])
        kodi.jsonrpc('Player.Open', item={'file': live})
        return
    at = int(resume_at(path))
    if at >= 5:
        kodi.jsonrpc('Player.Open', item={'file': path},
                     options={'resume': {'hours': at // 3600, 'minutes': at % 3600 // 60, 'seconds': at % 60,
                                         'milliseconds': 0}})
        return
    kodi.jsonrpc('Player.Open', item={'file': path})


def guide_start(date_label):
    """The guide's ListItem.Date ("27/11/2026 22:40", day first) as epoch
    seconds, or None (dates.read_day_first: not strptime)."""
    return dates.read_day_first(date_label)
