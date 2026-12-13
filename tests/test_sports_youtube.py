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


def test_season_playlist_is_the_newest_first_team_one():
    assert sportshub.season_playlist(PAGE) == 'PLnow'
    assert sportshub.season_playlist('') is None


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
