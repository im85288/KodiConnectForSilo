import datetime
import time
from urllib.parse import parse_qs, urlsplit

from resources.lib.silokodi import banner, iplayer, tvrows

MOTD = {'programme_episodes': {'elements': [
    {'id': 'm0035abc', 'subtitle': 'Nottingham Forest v Chelsea Highlights', 'release_date': '27 Nov 2026',
     'images': {'standard': 'https://ichef.bbci.co.uk/images/ic/{recipe}/p0aaa.jpg'},
     'synopses': {'small': 'Cut straight to the action.'},
     'versions': [{'duration': {'text': '8 mins'}, 'availability': {'end': '2026-12-04T20:00:00Z'}}]},
    {'id': 'm0035day', 'subtitle': '22/11/2026', 'release_date': '22 Nov 2026',
     'images': {'standard': 'https://ichef.bbci.co.uk/images/ic/{recipe}/p0day.jpg'},
     'versions': [{'duration': {'text': '1 hr 20 mins'}}]},
    {'id': 'm00359vw', 'subtitle': 'Newcastle United v Arsenal Highlights', 'release_date': '21 Nov 2026',
     'images': {'standard': 'https://ichef.bbci.co.uk/images/ic/{recipe}/p0pp8qyf.jpg'},
     'versions': [{'duration': {'text': '8 mins'}}]},
    {'id': 'm0035jet', 'subtitle': 'Newcastle Jets v Sydney FC Highlights', 'release_date': '20 Nov 2026'}]}}


def highlights():
    """Each match's highlights, newest first (the TV page's row takes these of episodes())."""
    return [i for i in iplayer.episodes() if i['match']]


def test_match_of_the_day_highlights_newest_first(monkeypatch):
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: MOTD)
    items = highlights()
    assert [i['match'] for i in items] == ['Nottingham Forest v Chelsea', 'Newcastle United v Arsenal',
                                           'Newcastle Jets v Sydney FC']
    assert items[0]['picture'] == 'https://ichef.bbci.co.uk/images/ic/832x468/p0aaa.jpg'
    assert items[0]['day'] == datetime.date(2026, 11, 27) and items[0]['length'] == '8 mins'


def test_the_teams_matches_lead_the_highlights_not_another_teams(monkeypatch):
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: MOTD)
    teams = ['Newcastle United', 'England']
    ordered = iplayer.team_first(highlights(), teams, tvrows.mentions)
    assert [i['match'] for i in ordered] == ['Newcastle United v Arsenal', 'Nottingham Forest v Chelsea',
                                             'Newcastle Jets v Sydney FC']


def test_the_full_programmes_have_their_own_row(monkeypatch):
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: MOTD)
    monkeypatch.setattr(iplayer, 'installed', lambda: True)
    monkeypatch.setattr(iplayer, 'continue_watching', lambda: [])
    monkeypatch.setattr(iplayer, 'uhd_programmes', lambda: [])
    rows = iplayer.rows(['Newcastle United'], tvrows.mentions)
    assert [c['card.title'] for c in rows['iplayer_league']][:2] == ['Newcastle United v Arsenal',
                                                                    'Nottingham Forest v Chelsea']
    assert [(c['card.title'], c['card.sub'], c['left']) for c in rows['iplayer_motd']] == [
        ('Match of the Day', 'Sunday 22 November', '1 hr 20 mins')]
    assert 'iplayer_team' not in rows


def test_a_highlight_card_plays_through_iplayer_www(monkeypatch):
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: MOTD)
    card = iplayer.highlight_card(highlights()[1], today=datetime.date(2026, 11, 22))
    assert card['card.title'] == 'Newcastle United v Arsenal'
    assert card['card.sub'] == 'Match of the Day  ·  Yesterday'
    assert card['left'] == '8 mins'
    play = parse_qs(urlsplit(card['tv.play']).query)
    assert play['mode'] == ['iplayer']
    www = urlsplit(play['path'][0])
    assert www.netloc == 'plugin.video.iplayerwww'
    query = parse_qs(www.query)
    assert query['url'] == ['https://www.bbc.co.uk/iplayer/episode/m00359vw'] and query['mode'] == ['202']


def test_continue_watching_from_iplayer_www(monkeypatch):
    listing = {'files': [
        {'label': 'Kin - [I]49 min left[/I]', 'file': 'plugin://plugin.video.iplayerwww/?mode=202&url=x',
         'art': {'thumb': 'https://ichef/kin.jpg'}, 'plot': 'Drama.'},
        {'label': 'The Traitors - [I]next episode[/I]', 'file': 'plugin://plugin.video.iplayerwww/?mode=202&url=y',
         'art': {'fanart': 'https://ichef/traitors.jpg'}},
        {'label': '', 'file': ''}]}
    monkeypatch.setattr(iplayer.kodi, 'jsonrpc', lambda method, **params: listing)
    items = iplayer.continue_watching()
    assert [(i['title'], i['left']) for i in items] == [('Kin', '49 min left'), ('The Traitors', 'next episode')]
    card = iplayer.continue_card(items[0])
    assert card['left'] == '49 min left' and card['art.landscape'] == 'https://ichef/kin.jpg'


def test_a_guide_programme_is_found_by_channel_and_start(monkeypatch):
    start = int(datetime.datetime(2026, 11, 27, 22, 30, tzinfo=datetime.timezone.utc).timestamp())
    broadcasts = {'broadcasts': {'elements': [
        {'scheduled_start': '2026-11-27T22:00:00.000Z', 'episode': {'id': 'p1', 'title': 'BBC News'}},
        {'scheduled_start': '2026-11-27T22:30:00.000Z',
         'episode': {'id': 'm0035nn', 'title': 'Newsnight', 'subtitle': '27/11/2026',
                     'images': {'standard': 'https://ichef/{recipe}/n.jpg'}}}]}}
    asked = []
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: asked.append(path) or broadcasts)
    assert iplayer.find_episode('BBC News', start)[:2] == ('m0035nn', 'Newsnight - 27/11/2026')
    assert asked == ['channels/bbc_news24/broadcasts']
    assert iplayer.find_episode('BBC News', start + 3 * 3600) is None
    assert iplayer.find_episode('Sky News', start) is None


def test_the_guides_date_label():
    assert iplayer.guide_start('27/11/2026 22:40') == int(time.mktime((2026, 11, 27, 22, 40, 0, 0, 0, -1)))
    assert iplayer.guide_start('') is None


def test_the_banner_offers_iplayer_for_a_bbc_programme_without_catch_up():
    assert banner.hint('past', False, False, iplayer=True) == 'OK  Watch on iPlayer'
    assert banner.hint('past', True, False, iplayer=True) == 'OK  Start over'
    assert banner.hint('past', False, False) == 'Not on catch-up'


def test_no_rows_without_iplayer_www(monkeypatch):
    monkeypatch.setattr(iplayer, 'installed', lambda: False)
    assert iplayer.rows(['Newcastle United'], tvrows.mentions) == {}


def test_a_continue_watching_card_knows_its_programme_for_remove(monkeypatch):
    asked = []

    def get(path, **query):
        asked.append(path)
        return {'episodes': [{'id': 'm0035mc', 'tleo_id': 'b006wnfw'}]}
    monkeypatch.setattr(iplayer, 'get', get)
    path = iplayer.episode_path('m0035mc', 'MasterChef')
    assert iplayer.programme_of(path) == 'b006wnfw' and asked == ['episodes/m0035mc']
    assert iplayer.programme_of('plugin://plugin.video.iplayerwww/?mode=202&url=x') == ''
    card = iplayer.continue_card({'title': 'MasterChef', 'left': '', 'path': path, 'plot': '', 'picture': '',
                                  'programme': 'b006wnfw', 'position': 900, 'total': 3600})
    assert card['tv.iplayer'] == 'b006wnfw' and card['percent'] == '25'


def test_continue_watching_resumes_where_it_was_left(monkeypatch):
    asked = []
    monkeypatch.setattr(iplayer.kodi, 'jsonrpc', lambda method, **params: asked.append(params))
    iplayer.play('plugin://plugin.video.iplayerwww/?url=x&mode=202&resume_time=3725.5&total_time=5000')
    assert asked[-1]['options'] == {'resume': {'hours': 1, 'minutes': 2, 'seconds': 5, 'milliseconds': 0}}
    iplayer.play('plugin://plugin.video.iplayerwww/?url=x&mode=202&resume_time=&total_time=')
    assert 'options' not in asked[-1]


def test_most_popular_on_iplayer(monkeypatch):
    answer = {'group_episodes': {'elements': [
        {'id': 'm0035sh', 'title': 'Shetland', 'subtitle': 'Series 11: Episode 1',
         'images': {'standard': 'https://ichef/{recipe}/s.jpg'}, 'versions': [{'duration': {'text': '59 mins'}}]},
        {'id': 'm0035ee', 'title': 'EastEnders', 'subtitle': '26/11/2026'},
        {'title': 'No id'}]}}
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: answer)
    cards = [iplayer.popular_card(i) for i in iplayer.popular()]
    assert [(c['card.title'], c['card.sub'], c['left']) for c in cards] == [
        ('Shetland', 'Series 11: Episode 1', '59 mins'), ('EastEnders', '26/11/2026', '')]
    assert 'm0035sh' in cards[0]['tv.play']


def uhd_listing(*programmes):
    return {'category_programmes': {'count': len(programmes), 'elements': list(programmes)}}


def programme(pid, title, count, *, uhd=True, hdr=False, start='2026-11-22T06:00:00Z'):
    return {'id': pid, 'title': title, 'count': count, 'labels': {'category': 'Nature'},
            'images': {'standard': 'https://ichef/{recipe}/%s.jpg' % pid}, 'synopses': {'small': 'Oceans.'},
            'initial_children': [{'id': pid + 'e', 'subtitle': 'Series 1: 6. Future Seas', 'versions': [
                {'kind': 'original', 'uhd': uhd, 'hdr': hdr, 'duration': {'text': '58 mins'},
                 'availability': {'start': start}}]}]}


def test_ultra_hd_programmes_newest_first_each_once(monkeypatch):
    answers = {'science-and-nature': uhd_listing(programme('m002zl60', 'Blue Planet III', 6),
                                                 programme('p0f0t5dp', 'Wild Isles', 5, start='2023-03-12T20:00:00Z'),
                                                 programme('b0hd', 'In HD only', 3, uhd=False)),
               'films': uhd_listing(programme('m002m3tl', 'Mr Burton', 1, hdr=True, start='2026-01-01T00:00:00Z')),
               'documentaries': uhd_listing(programme('m002zl60', 'Blue Planet III', 6))}
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: answers.get(path.split('/')[1], {}))
    monkeypatch.setattr(iplayer, 'UHD', {})
    items = iplayer.uhd_programmes()
    assert [i['title'] for i in items] == ['Blue Planet III', 'Mr Burton', 'Wild Isles']
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: {})
    assert iplayer.uhd_programmes() is items  # kept UHD_KEEP


def test_a_uhd_series_opens_its_episodes_and_a_film_plays():
    series = iplayer.uhd_programme(programme('m002zl60', 'Blue Planet III', 6))
    card = iplayer.uhd_card(series)
    assert (card['card.sub'], card['left'], card['hero.meta']) == ('Ultra HD', '6 episodes', 'BBC iPlayer')
    www = parse_qs(urlsplit(parse_qs(urlsplit(card['tv.play']).query)['path'][0]).query)
    assert www['mode'] == ['121'] and www['url'] == ['m002zl60']
    film = iplayer.uhd_card(iplayer.uhd_programme(programme('m002m3tl', 'Mr Burton', 1, hdr=True)))
    assert (film['card.sub'], film['left']) == ('Ultra HD  ·  HDR', '58 mins')
    www = parse_qs(urlsplit(parse_qs(urlsplit(film['tv.play']).query)['path'][0]).query)
    assert www['mode'] == ['202'] and www['url'] == ['https://www.bbc.co.uk/iplayer/episode/m002m3tle']


def test_match_of_the_day_is_asked_again_sooner_than_other_lists(monkeypatch):
    asked = []
    monkeypatch.setattr(iplayer, 'CACHE', {})

    class Answer(object):
        def json(self):
            return {}

    class Session(object):
        def get(self, url, **kwargs):
            asked.append(url)
            return Answer()
    monkeypatch.setattr(iplayer, 'SESSIONS', [Session()])
    clock = [1000.0]
    monkeypatch.setattr(iplayer.time, 'time', lambda: clock[0])
    iplayer.episodes()
    iplayer.popular()
    clock[0] += iplayer.HIGHLIGHTS_KEEP + 1
    iplayer.episodes()
    iplayer.popular()
    assert sum('b007t9y1' in u for u in asked) == 2 and sum('popular' in u for u in asked) == 1


def test_played_highlights_get_the_watched_tick(tmp_path):
    import sqlite3
    db = sqlite3.connect(str(tmp_path / 'MyVideos131.db'))
    db.execute('CREATE TABLE files (idFile INTEGER, strFilename TEXT, playCount INTEGER)')
    played = iplayer.episode_path('m00359yg', 'Match of the Day - Brighton v Newcastle Highlights')
    db.executemany('INSERT INTO files VALUES (?, ?, ?)', [
        (1, played, 1),
        (2, 'plugin://plugin.video.iplayerwww/?url=https%3A%2F%2Fwww.bbc.co.uk%2Fiplayer%2Fepisode%2Fm0035xx&mode=202', None),
        (3, 'plugin://plugin.video.other/?url=https%3A%2F%2Fwww.bbc.co.uk%2Fiplayer%2Fepisode%2Fm0035yy', 2)])
    db.commit()
    db.close()
    seen = iplayer.watched(str(tmp_path))
    assert seen == {'m00359yg'}
    cards = iplayer.mark_watched([{'tv.play': iplayer.play_command(played)},
                                  {'tv.play': iplayer.play_command(iplayer.episode_path('m0035xx', 'Other'))}], seen)
    assert [c.get('playcount') for c in cards] == ['1', None]


def test_continue_watching_cards_name_their_episode():
    card = iplayer.continue_card({'title': 'MasterChef: The Professionals', 'left': 'next episode', 'path': 'p',
                                  'plot': 'MasterChef: The Professionals - Series 19: Episode 2', 'picture': ''})
    assert (card['card.sub'], card['left']) == ('Series 19: Episode 2', 'Next episode')
    card = iplayer.continue_card({'title': 'Match of the Day', 'left': 'next episode', 'path': 'p',
                                  'plot': 'Match of the Day - Crystal Palace v Hull City Highlights', 'picture': ''})
    assert card['card.sub'] == 'Crystal Palace v Hull City Highlights'
    assert iplayer.continue_card({'title': 'Kin', 'left': '', 'path': 'p', 'plot': 'Drama.', 'picture': ''})[
        'card.sub'] == 'BBC iPlayer'


def test_mark_as_watched_tells_the_bbc_a_play_ended(monkeypatch):
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: {'episodes': [{'id': 'm0035mc', 'versions': [
        {'id': 'p0audio', 'kind': 'audio-described', 'duration': {'value': 'PT58M'}},
        {'id': 'p0main', 'kind': 'original', 'duration': {'value': 'PT58M10.73S'}}]}]})
    sent = []

    class Answer(object):
        status_code = 202
    assert iplayer.tell_bbc_watched(iplayer.episode_path('m0035mc', 'MasterChef'), cookies=object(),
                                    post=lambda url, **kwargs: sent.append((url, kwargs['json'])) or Answer())
    assert sent == [(iplayer.PLAYS, {'action': 'paused', 'id': 'm0035mc', 'offset': 3490, 'version_id': 'p0main'})]
    monkeypatch.setattr(iplayer, 'www_cookies', lambda folder=None: None)  # iPlayer WWW not signed in
    assert not iplayer.tell_bbc_watched(iplayer.episode_path('m0035mc', 'MasterChef'),
                                        post=lambda url, **kwargs: 1 / 0)
    assert iplayer.duration_seconds('PT1H2M3S') == 3723 and iplayer.duration_seconds('') == 0


ON_AIR = {'episodes': [{'id': 'm0035186', 'live': True, 'versions': [
    {'id': 'm0035185', 'kind': 'simulcast', 'service_id': 'bbc_one_london'}]}]}


def test_an_episode_still_on_air_plays_its_hd_channel_from_the_start(monkeypatch):
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: ON_AIR if path == 'episodes/m0035186' else {})
    asked = []
    monkeypatch.setattr(iplayer.kodi, 'jsonrpc', lambda method, **params: asked.append(params))
    iplayer.play(iplayer.episode_path('m0035186', 'Match of the Day - 29/11/2026', 'pic.jpg'))
    query = parse_qs(urlsplit(asked[0]['item']['file']).query)
    assert query['mode'] == ['203'] and query['url'] == ['bbc_one_hd'] and query['watch_from_start'] == ['True']
    assert query['name'] == ['Match of the Day - 29/11/2026'] and 'options' not in asked[0]


def test_an_episode_with_an_on_demand_version_plays_as_before(monkeypatch):
    finished = {'episodes': [{'id': 'm0035186', 'live': False, 'versions': [{'id': 'm0035190', 'kind': 'original'}]}]}
    monkeypatch.setattr(iplayer, 'get', lambda path, **query: finished)
    asked = []
    monkeypatch.setattr(iplayer.kodi, 'jsonrpc', lambda method, **params: asked.append(params))
    path = iplayer.episode_path('m0035186', 'Match of the Day')
    iplayer.play(path)
    assert asked[0]['item']['file'] == path


def test_when_kodi_last_played_each_episode(tmp_path):
    import sqlite3
    db = sqlite3.connect(str(tmp_path / 'MyVideos131.db'))
    db.execute('CREATE TABLE files (idFile INTEGER, strFilename TEXT, playCount INTEGER, lastPlayed TEXT)')
    planet = iplayer.episode_path('m002zl67', 'Blue Planet III - Series 1: 1. Tropical Seas')
    db.executemany('INSERT INTO files VALUES (?, ?, ?, ?)', [
        (1, planet, None, '2026-12-13 23:10:00'), (2, planet + '&x=1', None, '2026-12-17 17:45:01'),
        (3, iplayer.episode_path('m0035xx', 'Other'), 1, None),
        (4, 'plugin://plugin.video.other/?url=https%3A%2F%2Fwww.bbc.co.uk%2Fiplayer%2Fepisode%2Fm0035yy', 2,
         '2026-12-18 20:00:00')])
    db.commit()
    db.close()
    assert iplayer.played_at(str(tmp_path)) == {'m002zl67': '2026-12-17 17:45:01'}  # its newest play
    assert iplayer.played_at(str(tmp_path / 'none')) == {}
