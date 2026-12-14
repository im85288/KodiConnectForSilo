# -*- coding: utf-8 -*-
import time

from resources.lib.silokodi import sportshub

PAGE = ('"title":{"content":"2026/27 U21 Match Highlights"}..."contentId":"PLu21"..."title":{"content":"Share"}'
        '"title":{"content":"2026/27 Press Conferences"}..."contentId":"PLpress"'
        '"title":{"content":"2026/27 Match Highlights"}..."title":{"content":"Add to queue"}..."contentId":"PLnow"'
        '"title":{"content":"2025/26 Match Highlights"}..."contentId":"PLlast"')

FEED = """<feed><title>2026/27 Match Highlights</title>
<entry><yt:videoId>aaa</yt:videoId><title>Brighton &amp; Hove Albion 0 Newcastle United 1 | EXTENDED Premier League Highlights</title>
<published>2026-12-01T10:00:00+00:00</published></entry>
<entry><yt:videoId>bbb</yt:videoId><title>Ipswich Town 0 Newcastle United 3 | Premier League Highlights</title>
<published>2026-12-12T18:00:00+00:00</published></entry>
</feed>"""


DECEMBER_2026 = time.mktime((2026, 12, 14, 12, 0, 0, 0, 0, -1))


def playlists(*titles):
    return ''.join('"title":{"content":"%s"}..."contentId":"PL%d"' % (t, n) for n, t in enumerate(titles))


def test_season_playlist_is_the_newest_first_team_one():
    assert sportshub.season_playlist(PAGE, DECEMBER_2026) == 'PLnow'
    assert sportshub.season_playlist('', DECEMBER_2026) is None


def test_season_playlist_as_other_clubs_name_it():
    assert sportshub.season_playlist(playlists("WOMEN'S HIGHLIGHTS 2026/27", "MEN'S HIGHLIGHTS 26/27"),
                                     DECEMBER_2026) == 'PL1'  # Arsenal's
    assert sportshub.season_playlist(playlists('Highlights 2025/26', 'Highlights 2026/27'),
                                     DECEMBER_2026) == 'PL1'  # Liverpool's, last season first
    assert sportshub.season_playlist(playlists('2026/27 HIGHLIGHTS'), DECEMBER_2026) == 'PL0'  # Ipswich's
    assert sportshub.season_playlist(playlists('\ud83c\udfa5 Highlights 2026/27'), DECEMBER_2026) == 'PL0'
    assert sportshub.season_playlist(playlists('England MU17 - Euro Highlights 2026/27', 'Goals 2026/27'),
                                     DECEMBER_2026) is None


def test_seasons():
    assert sportshub.seasons(DECEMBER_2026) == ('2026/27', '26/27')
    assert sportshub.seasons(time.mktime((2027, 5, 1, 12, 0, 0, 0, 0, -1))) == ('2026/27', '26/27')
    assert sportshub.seasons(time.mktime((2027, 8, 1, 12, 0, 0, 0, 0, -1))) == ('2027/28', '27/28')


def test_youtube_address_and_channel_id():
    answer = {'teams': [{'strSport': 'Soccer', 'strTeam': 'Newcastle Jets', 'strYoutube': 'youtube.com/jets'},
                        {'strSport': 'Soccer', 'strTeam': 'Newcastle United',
                         'strYoutube': 'www.youtube.com/user/NUFCOfficial1892'}]}
    assert sportshub.youtube_address(answer, 'Newcastle United') == 'https://www.youtube.com/user/NUFCOfficial1892'
    assert sportshub.youtube_address({'teams': None}, 'Arsenal') is None
    assert sportshub.channel_id('..."externalId":"UCywGl_BPp9QhD0uAcP2HsJw"...') == 'UCywGl_BPp9QhD0uAcP2HsJw'
    assert sportshub.channel_id('nothing') is None


def test_uploads_only_first_team_highlights():
    feed = (FEED.replace('</feed>', '')
            + '<entry><yt:videoId>ccc</yt:videoId><title>Eddie Howe press conference</title></entry>'
            + '<entry><yt:videoId>ddd</yt:videoId><title>U21 Highlights | Newcastle 2 Leeds 1</title></entry></feed>')
    now = time.mktime((2026, 12, 13, 20, 0, 0, 0, 0, -1))
    assert [c['play'][-3:] for c in sportshub.youtube_clips(feed, now, only_highlights=True)] == ['bbb', 'aaa']
    assert len(sportshub.youtube_clips(feed, now)) == 4


def test_main_team_is_the_first_club():
    england = ('England', {'id': '448', 'league': 'uefa.nations'})
    newcastle = ('Newcastle United', {'id': '361', 'league': 'eng.1'})
    assert sportshub.main_team([england, newcastle]) == newcastle
    assert sportshub.main_team([newcastle, england]) == newcastle
    assert sportshub.main_team([england]) == england
    assert sportshub.main_team([]) == ('', None)


def test_youtube_clips_latest_first():
    now = time.mktime((2026, 12, 13, 20, 0, 0, 0, 0, -1))
    clips = sportshub.youtube_clips(FEED, now)
    assert [c['title'] for c in clips] == ['Ipswich 0–3 Newcastle', 'Brighton 0–1 Newcastle']
    assert clips[0]['sub'] == 'Highlights  ·  YouTube  ·  Yesterday'
    assert clips[1]['sub'] == 'Extended highlights  ·  YouTube  ·  1 Dec'
    assert clips[0]['play'].endswith('mode=youtube&id=bbb')
    assert clips[0]['picture'] == 'https://i.ytimg.com/vi/bbb/maxresdefault.jpg'


def test_only_my_teams_clips():
    clips = [{'title': 'Ipswich Town v Newcastle United'}, {'title': 'Manchester City v Chelsea'}]
    assert sportshub.mine(clips, ['Newcastle United']) == clips[:1]
    assert sportshub.mine(clips, []) == []


def test_scoreline():
    assert sportshub.scoreline('Newcastle United 2 Manchester United 1') == 'Newcastle 2–1 Man Utd'
    assert sportshub.scoreline('Coventry City 4 Newcastle United 1') == 'Coventry 4–1 Newcastle'
    assert sportshub.scoreline('Arrivals in Ipswich') == 'Arrivals in Ipswich'
    # Other clubs' titles.
    assert sportshub.scoreline('HIGHLIGHTS | Real Madrid 5-0 Osasuna | LaLiga') == 'Real Madrid 5–0 Osasuna'
    assert sportshub.scoreline('Highlights: Liverpool 0-0 Leeds United') == 'Liverpool 0–0 Leeds'
    assert sportshub.scoreline('HIGHLIGHTS | TOWN 0 NEWCASTLE 3') == 'Town 0–3 Newcastle'
    assert sportshub.scoreline('ODEGAARD SEND US SIX POINTS CLEAR | HIGHLIGHTS | Arsenal vs Bournemouth (4-1) | PL') \
        == 'Arsenal 4–1 Bournemouth'
    assert sportshub.scoreline('Ipswich Town 0 Newcastle United 3 | EXTENDED Premier League Highlights') \
        == 'Ipswich 0–3 Newcastle'
    assert sportshub.scoreline('WEST LONDON IS RED & WHITE! Brentford BEAT Fulham 2-0! | MATCH HIGHLIGHTS') \
        == 'WEST LONDON IS RED & WHITE! Brentford BEAT Fulham 2-0!'


def test_backdrop_is_a_photo_of_one_of_our_players():
    news = {'articles': [
        {'images': [{'type': 'header', 'width': 1296, 'url': 'u/fernandes.jpg',
                     'caption': 'A dejected Bruno Fernandes of Manchester United', 'alt': '', 'name': ''}]},
        {'images': [{'type': 'Media', 'width': 576, 'url': 'u/small.jpg', 'name': 'Barnes'}]},
        {'images': [{'type': 'header', 'width': 1296, 'url': 'u/mfp.jpg', 'alt': 'Matias Fernandez-Pardo celebrates.',
                     'name': 'Matias Fernandez-Pardo [1296x729]'}]}]}
    surnames = sportshub.squad({'athletes': [{'lastName': 'Fernandez-Pardo'}, {'lastName': 'Barnes'},
                                             {'displayName': 'Bruno Guimarães'}]})
    assert surnames == ['Barnes', 'Fernandez-Pardo', 'Guimarães']
    assert sportshub.backdrop_photo(sportshub.news_photos(news), surnames) == 'u/mfp.jpg'
    assert sportshub.backdrop_photo(sportshub.news_photos(news), ['Isak']) == ''


def test_sportsdb_spellings():
    assert sportshub.sportsdb_names('AFC Bournemouth') == ['AFC Bournemouth', 'Bournemouth']
    assert sportshub.sportsdb_names('Brighton & Hove Albion') == ['Brighton & Hove Albion', 'Brighton and Hove Albion']
    assert sportshub.sportsdb_names('Arsenal') == ['Arsenal']


def test_chosen_team_first_and_clubs():
    assert sportshub.with_chosen('Arsenal', ['Newcastle United', 'arsenal', 'England']) == \
        ['Arsenal', 'Newcastle United', 'England']
    assert sportshub.with_chosen('', ['England']) == ['England']
    answer = {'sports': [{'leagues': [{'teams': [
        {'team': {'id': '361', 'displayName': 'Newcastle United',
                  'logos': [{'href': 'https://a.espncdn.com/i/teamlogos/soccer/500/361.png'}]}},
        {'team': {'id': '359', 'displayName': 'Arsenal', 'logos': []}}]}]}]}
    clubs = sportshub.league_clubs(answer)
    assert [c['name'] for c in clubs] == ['Arsenal', 'Newcastle United']
    assert clubs[1]['badge'].endswith('/500/361.png&h=96&w=96')
    assert sportshub.team_badge({'id': '361'}) == clubs[1]['badge']
    assert sportshub.team_badge(None) == ''


def test_load_team(tmp_path):
    path = tmp_path / 'sports_team.json'
    assert sportshub.load_team(str(path)) == ''
    path.write_text('{"team": "Newcastle United"}')
    assert sportshub.load_team(str(path)) == 'Newcastle United'
