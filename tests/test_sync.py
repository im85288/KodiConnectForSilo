# -*- coding: utf-8 -*-
import os

import pytest

from resources.lib.silokodi import mapping
from resources.lib.silokodi import rows as rows_module
from resources.lib.silokodi import sync as sync_module
from resources.lib.silokodi.api import ApiError
from resources.lib.silokodi.sync import Syncer
from resources.lib.silokodi.syncdb import SyncDB

from silo_fakes import FakeSilo, episode, movie, series

PORT = 57578


@pytest.fixture
def silo():
    fake = FakeSilo()
    fake.add_movie(movie('movie-1', 'Heat'))
    fake.add_movie(movie('movie-2', 'Thief', imdb_id='tt0083190', cast=[], crew=[]))
    fake.add_show(series('series-1'), {1: [episode('series-1', 1, 1, played=True),
                                           episode('series-1', 1, 2, position=600)],
                                       2: [episode('series-1', 2, 1)]})
    return fake


@pytest.fixture
def syncer(silo, open_kodi, tmp_path):
    return Syncer(silo, SyncDB(str(tmp_path)), open_kodi, PORT)


def test_first_sync_writes_movies_into_kodi(syncer, query):
    assert syncer.sync() is True
    rows = query('SELECT idMovie, c00, c14, c15, c06, c12, premiered, c22 FROM movie ORDER BY c00')
    assert [r[1] for r in rows] == ['Heat', 'Thief']
    heat = rows[0]
    assert heat[2] == 'Crime / Drama'
    assert heat[3] == 'Michael Mann' and heat[4] == 'Michael Mann'
    assert heat[5] == 'R' and heat[6] == '1995-12-15'
    assert heat[7] == mapping.MOVIES_PATH
    files = query('SELECT strFilename FROM files f JOIN movie m ON m.idFile = f.idFile WHERE m.c00 = ?', ('Heat',))
    assert files[0][0] == mapping.MOVIES_PATH + '?mode=play&id=movie-1&type=movie'
    # Library features skins rely on.
    assert query("SELECT type, value FROM uniqueid WHERE media_type = 'movie' AND media_id = ? ORDER BY type",
                 (heat[0],)) == [('imdb', 'tt0113277'), ('tmdb', '949')]
    # The hero's extras, for the rows Kodi lists itself.
    extras = dict(query("SELECT type, url FROM art WHERE media_type = 'movie' AND media_id = ? "
                        "AND type LIKE 'silo%'", (heat[0],)))
    # Its Dolby Vision profile with it (Kodi's stream details don't hold one), kept
    # apart from the badges: a skin adds it only when it shows the profile.
    assert extras == {'silogenre': 'Crime', 'silocast': 'Al Pacino, Robert De Niro', 'silobadge1': '4K',
                      'silobadge2': 'DOLBY VISION', 'silobadge3': 'TRUEHD 7.1', 'silodv': '8.1'}
    assert query("SELECT rating, votes FROM rating WHERE media_id = ? AND media_type = 'movie'", (heat[0],)) \
        == [(8.3, 673852)]
    assert query("SELECT name FROM tag JOIN tag_link USING (tag_id) WHERE media_id = ? AND media_type = 'movie'",
                 (heat[0],)) == [('Movies',)]
    assert query('SELECT idMedia, itemType, idType FROM videoversion') != []


def test_artwork_uses_stable_local_urls(syncer, query):
    syncer.sync()
    art = dict(query("SELECT type, url FROM art WHERE media_type = 'movie' AND media_id = "
                     "(SELECT idMovie FROM movie WHERE c00 = 'Heat')"))
    assert art['poster'] == 'http://127.0.0.1:57578/art/movie-1/poster'
    assert art['fanart'] == 'http://127.0.0.1:57578/art/movie-1/fanart'
    # The signed Silo URL is kept in the add-on's own database for the relay.
    assert syncer.db.art('movie-1', 'poster') == '/api/v2/artwork/abc/w500.r1.webp?sig=1'
    actor = query("SELECT a.name, art.url FROM actor a JOIN art ON art.media_id = a.actor_id "
                  "AND art.media_type = 'actor'")
    assert actor == [('Al Pacino', 'http://127.0.0.1:57578/art/person%3A7/thumb')]


def test_stream_details_show_4k_dolby_vision(syncer, query):
    syncer.sync()
    video = query("SELECT strVideoCodec, iVideoWidth, iVideoHeight, strHdrType, fVideoAspect FROM streamdetails "
                  "WHERE iStreamType = 0 AND idFile = (SELECT idFile FROM movie WHERE c00 = 'Heat')")
    assert video == [('hevc', 3840, 1600, 'dolbyvision', 2.4)]
    audio = query("SELECT strAudioCodec, iAudioChannels FROM streamdetails WHERE iStreamType = 1 AND idFile = "
                  "(SELECT idFile FROM movie WHERE c00 = 'Heat')")
    assert audio == [('truehd', 8)]


def test_tv_shows_seasons_and_episodes(syncer, query):
    syncer.sync()
    show = query('SELECT idShow, c00, c14, c08 FROM tvshow')
    assert show == [(show[0][0], 'Severance', 'Apple TV+', 'Drama')]
    assert query('SELECT season, name FROM seasons ORDER BY season') == [(1, 'Season 1'), (2, 'Season 2')]
    episodes = query('SELECT c12, c13, c00, idShow, idSeason FROM episode ORDER BY c12, c13')
    assert [(e[0], e[1], e[2]) for e in episodes] == [('1', '1', 'Episode 1'), ('1', '2', 'Episode 2'),
                                                      ('2', '1', 'Episode 1')]
    season_ids = dict(query('SELECT season, idSeason FROM seasons'))
    assert episodes[2][4] == season_ids[2]
    # Episodes live under the show's path, so Kodi links them to it.
    path = query('SELECT p.strPath FROM path p JOIN tvshowlinkpath l ON l.idPath = p.idPath')
    assert path == [(mapping.show_path('series-1'),)]
    assert query('SELECT COUNT(*) FROM files f JOIN episode e ON e.idFile = f.idFile '
                 'JOIN tvshowlinkpath l ON l.idPath = f.idPath')[0][0] == 3


def test_watch_state_written(syncer, query):
    syncer.sync()
    states = query('SELECT e.c13, f.playCount, b.timeInSeconds FROM episode e JOIN files f ON f.idFile = e.idFile '
                   'LEFT JOIN bookmark b ON b.idFile = f.idFile WHERE e.c12 = 1 ORDER BY e.c13')
    assert states == [('1', 1, None), ('2', None, 600.0)]


def test_movie_resume_comes_from_item_details(silo, syncer, query):
    silo.movies['movie-2']['user_data']['position_seconds'] = 900.0
    syncer.sync()
    resume = "SELECT b.timeInSeconds FROM bookmark b JOIN movie m ON m.idFile = b.idFile WHERE m.c00 = 'Thief'"
    assert query(resume) == [(900.0,)]
    # Cards have no positions: a later sync must not wipe the resume point.
    syncer.sync()
    assert query(resume) == [(900.0,)]


def test_second_sync_fetches_nothing_when_unchanged(syncer, silo):
    syncer.sync()
    silo.calls = []
    assert syncer.sync() is False
    assert [c for c in silo.calls if c[0] != 'catalog'] == []


def test_watch_state_change_updates_without_refetching(syncer, silo, query):
    syncer.sync()
    silo.movies['movie-1']['user_state'] = {'played': True}
    silo.calls = []
    syncer.sync()
    assert [c for c in silo.calls if c[0] != 'catalog'] == []
    assert query("SELECT f.playCount FROM files f JOIN movie m ON m.idFile = f.idFile WHERE m.c00 = 'Heat'") \
        == [(1,)]


def test_a_watch_state_change_names_only_that_title_for_the_cache(syncer, silo, query):
    syncer.sync()
    assert len(syncer.touched) == 6 and not syncer.rewrote  # the first sync wrote every title
    syncer.rewrote, syncer.touched = False, set()
    silo.movies['movie-1']['user_state'] = {'played': True}
    syncer.sync()
    heat = query("SELECT idMovie FROM movie WHERE c00 = 'Heat'")[0][0]
    assert not syncer.rewrote and syncer.touched == {('movie', heat)}


def test_rewriting_a_title_names_it_and_removing_one_forgets_all(syncer, silo, query):
    syncer.sync()
    syncer.touched = set()
    silo.movies['movie-1']['title'] = 'Heat (Director\'s Definitive Edition)'
    syncer.sync()
    heat = query("SELECT idMovie FROM movie WHERE c00 LIKE 'Heat%'")[0][0]
    assert syncer.touched == {('movie', heat)} and not syncer.rewrote
    del silo.movies['movie-1']
    syncer.sync()
    assert syncer.rewrote


def test_changed_metadata_rewrites_the_same_row(syncer, silo, query):
    syncer.sync()
    before = query("SELECT idMovie, idFile FROM movie WHERE c00 = 'Heat'")
    silo.movies['movie-1']['title'] = 'Heat (Director\'s Definitive Edition)'
    silo.movies['movie-1']['cast'] = []
    syncer.sync()
    after = query("SELECT idMovie, idFile, c00 FROM movie WHERE c00 LIKE 'Heat%'")
    assert [(r[0], r[1]) for r in after] == before
    assert after[0][2].startswith('Heat (Director')
    assert query('SELECT COUNT(*) FROM movie')[0][0] == 2
    # Al Pacino is no longer credited anywhere, so the actor row and photo went too.
    assert query("SELECT name FROM actor WHERE name = 'Al Pacino'") == []


def test_signed_artwork_urls_changing_daily_do_not_count_as_changes(syncer, silo):
    syncer.sync()
    silo.movies['movie-1']['poster_url'] = '/api/v2/artwork/abc/w500.r1.webp?sig=tomorrow'
    silo.calls = []
    syncer.sync()
    assert [c for c in silo.calls if c[0] == 'item'] == []


def test_fields_silo_adds_to_cards_do_not_count_as_changes(syncer, silo):
    # As Silo did in October 2026: the parents' artwork and thumbhashes on every episode card.
    syncer.sync()
    for episodes in silo.episodes_of.values():
        for e in episodes:
            e.update(season_poster_url='/api/v2/artwork/s1/w500.webp?sig=x', season_poster_thumbhash='abc',
                     backdrop_is_episode_still=True)
    silo.movies['movie-1']['poster_thumbhash'] = 'xyz'
    silo.calls = []
    assert syncer.sync() is False
    assert [c for c in silo.calls if c[0] != 'catalog'] == []


def test_rows_saved_with_the_old_fingerprint_are_upgraded_not_rewritten(syncer, silo):
    syncer.sync()
    cards = {c['content_id']: c for library, kind in (('1', 'movie'), ('2', 'series'), ('2', 'episode'))
             for c in silo.catalog(library, kind)}
    syncer.db.set_fingerprints([(cid, mapping.legacy_fingerprint(card)) for cid, card in cards.items()])
    silo.calls = []
    assert syncer.sync() is False
    assert [c for c in silo.calls if c[0] != 'catalog'] == []
    assert all(syncer.db.get(cid)['fingerprint'] == mapping.fingerprint(card) for cid, card in cards.items())


@pytest.mark.parametrize('silo_has, shown', [
    ('-16', '16+'), ('-12', '12+'), ('TV-14', 'TV-14'), ('PG-13', 'PG-13'), ('16+', '16+'), ('16', '16'), ('', ''), (None, None)])
def test_an_age_rating_with_a_minus_reads_as_that_age_and_over(silo_has, shown):
    assert mapping.age_rating(silo_has) == shown
    for fields in (mapping.show_fields, mapping.movie_fields, mapping.request_summary):
        assert fields({'content_rating': silo_has})['mpaa'] == (shown or '')


def test_a_show_saved_with_a_minus_rating_is_written_again_and_no_other(syncer, silo, query, monkeypatch):
    silo.shows['series-1']['content_rating'] = '-16'
    silo.movies['movie-1']['content_rating'] = 'PG-13'
    with monkeypatch.context() as before:
        before.setattr(mapping, 'age_rating', lambda value: value)
        syncer.sync()
    assert query('SELECT c13 FROM tvshow') == [('-16',)]
    silo.calls = []
    syncer.sync()
    assert query('SELECT c13 FROM tvshow') == [('16+',)]
    assert {c[1] for c in silo.calls if c[0] == 'item'} == {'series-1'}
    silo.calls = []
    assert syncer.sync() is False
    assert [c for c in silo.calls if c[0] != 'catalog'] == []


def test_a_new_episode_still_is_dropped_from_kodis_image_cache(syncer, silo):
    syncer.sync()
    syncer.art_changed = set()
    first = silo.episodes_of[('series-1', 1)][0]
    # A custom still: Silo's episode card shows it as the poster too.
    first.update(still_url='/api/v2/artwork/custom-e1.webp?sig=7', poster_url='/api/v2/artwork/custom-e1.webp?sig=7')
    syncer.sync()
    assert syncer.art_changed == {mapping.art_url(PORT, first['content_id'], 'thumb')}


def test_only_a_new_image_counts_as_changed_art_not_a_new_signature(tmp_path):
    db = SyncDB(str(tmp_path))
    assert db.set_art('item', {'thumb': '/api/v2/artwork/a.webp?sig=1'}) == []
    assert db.set_art('item', {'thumb': '/api/v2/artwork/a.webp?sig=2'}) == []
    assert db.set_art('item', {'thumb': '/api/v2/artwork/b.webp?sig=2', 'fanart': '/f.webp'}) == ['thumb']


def test_removed_titles_leave_kodi(syncer, silo, query):
    syncer.sync()
    del silo.movies['movie-2']
    silo.episodes_of[('series-1', 2)] = []
    syncer.sync()
    assert [r[0] for r in query('SELECT c00 FROM movie')] == ['Heat']
    assert query('SELECT COUNT(*) FROM episode')[0][0] == 2
    assert query("SELECT COUNT(*) FROM uniqueid WHERE media_type = 'movie'")[0][0] == 2  # Heat's two ids
    del silo.shows['series-1']
    syncer.sync()
    assert query('SELECT COUNT(*) FROM tvshow')[0][0] == 0
    assert query('SELECT COUNT(*) FROM episode')[0][0] == 0
    assert query('SELECT COUNT(*) FROM seasons')[0][0] == 0
    assert query("SELECT COUNT(*) FROM files WHERE strFilename LIKE '%type=episode%'")[0][0] == 0
    assert query("SELECT COUNT(*) FROM path WHERE strPath = ?", (mapping.show_path('series-1'),))[0][0] == 0


def test_excluded_library_is_removed(syncer, query):
    syncer.sync()
    syncer.sync(excluded=('2',))
    assert query('SELECT COUNT(*) FROM tvshow')[0][0] == 0
    assert query('SELECT COUNT(*) FROM movie')[0][0] == 2


def test_new_episode_fetches_only_its_season(syncer, silo, query):
    syncer.sync()
    silo.episodes_of[('series-1', 2)].append(episode('series-1', 2, 2))
    silo.calls = []
    syncer.sync()
    assert [c for c in silo.calls if c[0] != 'catalog'] == [('season_episodes', 'series-1', 2)]
    assert query('SELECT COUNT(*) FROM episode')[0][0] == 4


def test_films_synced_before_the_profile_are_written_once_more(syncer, silo, query):
    syncer.sync()
    heat = query("SELECT idMovie FROM movie WHERE c00 = 'Heat'")[0][0]
    # A library synced by an older version: no profile yet, and its films unchanged since.
    syncer.db._write("DELETE FROM meta WHERE key = 'dv_profile_v3:1'")
    with syncer.writing() as kodi:
        kodi.cursor.execute("DELETE FROM art WHERE media_id = ? AND type = 'silodv'", (heat,))
    syncer.sync()
    assert query("SELECT url FROM art WHERE media_id = ? AND type = 'silodv'", (heat,)) == [('8.1',)]
    assert syncer.db.meta('dv_profile_v3:1') is True
    silo.calls[:] = []
    syncer.sync()  # once only: unchanged films are not fetched again
    assert not [c for c in silo.calls if c[0].startswith('item')]


def test_dolby_vision_episodes_get_their_profile_from_their_details(syncer, silo, query):
    dv = episode('series-1', 2, 2)
    dv['overlay_summary'] = {'hdr': 'Dolby Vision'}  # all a season listing says
    dv['versions'] = [{'file_id': 'f2', 'resolution': '2160p',
                       'video_tracks': [{'codec': 'hevc', 'dv_profile': 7, 'dv_bl_compat_id': 6}]}]
    plain = episode('series-1', 2, 3)
    plain['overlay_summary'] = {'hdr': 'Dolby Vision'}  # its details name no profile
    silo.episodes_of[('series-1', 2)] += [dv, plain]
    syncer.sync()
    assert query("SELECT url FROM art WHERE media_type = 'episode' AND type = 'silodv'") == [('7.6',)]
    assert syncer.db.meta('dv_none') == [plain['content_id']]
    silo.calls[:] = []
    syncer.sync()  # neither is asked again
    assert not [c for c in silo.calls if c[0] == 'item']


def test_episode_profiles_stop_when_silo_refuses_and_resume_next_sync(syncer, silo, query, monkeypatch):
    from resources.lib.silokodi import sync as sync_module
    from resources.lib.silokodi.api import ApiError
    monkeypatch.setattr(sync_module, 'EPISODE_DV_BATCH', 1)
    monkeypatch.setattr(sync_module, 'EPISODE_DV_PAUSE', 0)
    for number in (2, 3):
        e = episode('series-1', 2, number)
        e['overlay_summary'] = {'hdr': 'Dolby Vision'}
        e['versions'] = [{'file_id': 'f%d' % number, 'video_tracks': [{'dv_profile': 8, 'dv_bl_compat_id': 1}]}]
        silo.episodes_of[('series-1', 2)].append(e)
    real_item, refused = silo.item, []

    def rate_limited(content_id):
        if '-s2e' in content_id and not refused:  # the first episode's details
            refused.append(content_id)
            raise ApiError(429, 'rate_limited', 'Too many requests')
        return real_item(content_id)
    silo.item = rate_limited
    syncer.sync()  # the first batch is refused: it stops there
    assert query("SELECT COUNT(*) FROM art WHERE media_type = 'episode' AND type = 'silodv'") == [(0,)]
    syncer.sync()  # next time, both
    assert query("SELECT COUNT(*) FROM art WHERE media_type = 'episode' AND type = 'silodv'") == [(2,)]


def with_trailer(item, key):
    item['videos'] = [{'kind': 'trailer', 'site': 'youtube', 'site_key': key, 'is_official': True}]
    return item


def trailers_in(query):
    return dict(query('SELECT c00, c19 FROM movie') + query('SELECT c00, c16 FROM tvshow'))


def details_asked(silo):
    return [call for call in silo.calls if call[0] == 'item']


YOUTUBE = 'plugin://plugin.video.youtube/play/?video_id='


def test_films_and_shows_are_written_with_their_trailers(syncer, silo, query):
    with_trailer(silo.movies['movie-1'], 'abc-_1')
    with_trailer(silo.shows['series-1'], 'xyz')
    syncer.sync()
    # Thief has none: empty, as Kodi's own scan leaves it.
    assert trailers_in(query) == {'Heat': YOUTUBE + 'abc-_1', 'Thief': None, 'Severance': YOUTUBE + 'xyz'}
    assert syncer.db.meta('trailers_left') == []  # nothing to go back for
    silo.calls[:] = []
    syncer.sync()
    assert not details_asked(silo)


@pytest.fixture
def before_trailers(syncer, silo, query, monkeypatch):
    """A library written before trailers were synced, which now has them."""
    monkeypatch.setattr(sync_module, 'EPISODE_DV_PAUSE', 0)
    syncer.sync()
    syncer.db.set_meta('trailers_left', None)
    for number, item in enumerate((silo.movies['movie-1'], silo.movies['movie-2'], silo.shows['series-1'])):
        with_trailer(item, 't%d' % number)
    silo.calls[:] = []


def test_titles_synced_before_get_only_their_trailer_once(before_trailers, syncer, silo, query, monkeypatch):
    written = []
    monkeypatch.setattr(syncer, 'write_movie', lambda *args: written.append(args))
    monkeypatch.setattr(syncer, 'write_show', lambda *args: written.append(args))
    others = query('SELECT idMovie, idFile, c00, c01, c05, c09, c18, c21 FROM movie')
    assert syncer.sync() is True  # Kodi's lists are told
    assert trailers_in(query) == {'Heat': YOUTUBE + 't0', 'Thief': YOUTUBE + 't1', 'Severance': YOUTUBE + 't2'}
    assert not written and query('SELECT idMovie, idFile, c00, c01, c05, c09, c18, c21 FROM movie') == others
    assert len(details_asked(silo)) == 3
    silo.calls[:] = []
    assert syncer.sync() is False
    assert not details_asked(silo)


def test_trailers_carry_on_where_silo_refused(before_trailers, syncer, silo, query, monkeypatch):
    monkeypatch.setattr(sync_module, 'EPISODE_DV_BATCH', 1)
    real_item, refused = silo.item, []

    def rate_limited(content_id):
        if content_id == 'movie-2' and not refused:
            refused.append(content_id)
            raise ApiError(429, 'rate_limited', 'Too many requests')
        return real_item(content_id)
    silo.item = rate_limited
    syncer.sync()
    assert trailers_in(query) == {'Heat': YOUTUBE + 't0', 'Thief': None, 'Severance': None}
    assert syncer.db.meta('trailers_left') == ['series-1', 'movie-2']  # the refused one last
    silo.calls[:] = []
    syncer.sync()
    assert trailers_in(query) == {'Heat': YOUTUBE + 't0', 'Thief': YOUTUBE + 't1', 'Severance': YOUTUBE + 't2'}
    assert len(details_asked(silo)) == 2  # not the one that has its trailer


def test_a_title_gone_since_needs_no_trailer(before_trailers, syncer, silo, query):
    del silo.movies['movie-2']
    syncer.sync()
    assert trailers_in(query) == {'Heat': YOUTUBE + 't0', 'Severance': YOUTUBE + 't2'}
    assert syncer.db.meta('trailers_left') == []


def taglines(query):
    return dict(query("SELECT c00, url FROM art JOIN tvshow ON idShow = media_id "
                      "WHERE media_type = 'tvshow' AND type = 'silotagline'"))


def test_a_show_is_written_with_its_tagline_and_keeps_it(syncer, silo, query):
    silo.shows['series-1']['tagline'] = 'Work is just\nwork.'
    syncer.sync()
    assert taglines(query) == {'Severance': 'Work is just work.'}
    assert query('SELECT c03 FROM movie WHERE c00 = ?', ('Heat',)) == [('A crime saga',)]  # Kodi's own field
    assert query("SELECT COUNT(*) FROM art WHERE media_type = 'movie' AND type = 'silotagline'") == [(0,)]
    silo.calls[:] = []
    syncer.sync()
    assert taglines(query) == {'Severance': 'Work is just work.'} and not details_asked(silo)


def test_shows_synced_before_get_only_their_tagline_once(syncer, silo, query, monkeypatch):
    monkeypatch.setattr(sync_module, 'EPISODE_DV_PAUSE', 0)
    syncer.sync()
    assert taglines(query) == {}
    syncer.db.set_meta('taglines_left', None)
    silo.shows['series-1']['tagline'] = 'Please enjoy each floor equally.'
    real_item, refused = silo.item, []

    def rate_limited(content_id):
        if not refused:
            refused.append(content_id)
            raise ApiError(429, 'rate_limited', 'Too many requests')
        return real_item(content_id)
    silo.item = rate_limited
    syncer.sync()
    assert taglines(query) == {} and syncer.db.meta('taglines_left') == ['series-1']  # asked again at the next sync
    syncer.touched.clear()
    assert syncer.sync() is True  # Kodi's lists are told
    # And the cards: the service forgets the details it has saved of these (it kept showing them with no tagline).
    assert syncer.touched == set(query("SELECT 'tvshow', idShow FROM tvshow"))
    assert taglines(query) == {'Severance': 'Please enjoy each floor equally.'}
    silo.calls[:] = []
    assert syncer.sync() is False and not details_asked(silo)


def test_a_trailer_never_lands_on_another_titles_row(before_trailers, syncer, silo, query):
    # Thief's record names Heat's row, as a failed batch once left some.
    rows = {row['content_id']: row for row in syncer.db.items('movie')}
    syncer.db.put(content_id='movie-2', kind='movie', library_id='1', kodi_id=rows['movie-1']['kodi_id'])
    syncer.db.set_meta('trailers_left', ['movie-2'])
    syncer.fill_trailers()
    assert trailers_in(query)['Heat'] is None


def test_resync_item_from_event(syncer, silo, query):
    syncer.sync()
    silo.movies['movie-1']['overview'] = 'New plot'
    syncer.resync_item('movie-1', '1')
    assert query("SELECT c01 FROM movie WHERE c00 = 'Heat'") == [('New plot',)]
    del silo.movies['movie-1']
    syncer.resync_item('movie-1', '1')
    assert query("SELECT COUNT(*) FROM movie WHERE c00 = 'Heat'") == [(0,)]


def test_a_picture_only_update_reloads_no_rows(syncer, silo, query):
    syncer.sync()
    syncer.resync_item('movie-1', '1')  # first event: nothing recorded yet, rows reload once
    syncer.changed = False
    silo.movies['movie-1']['backdrop_url'] = 'https://silo.test/a/new-background.jpg?sig=1'
    syncer.resync_item('movie-1', '1')
    assert syncer.changed is False  # only the picture: no row reload
    assert syncer.db.art('movie-1', 'fanart') == 'https://silo.test/a/new-background.jpg?sig=1'
    silo.movies['movie-1']['overview'] = 'New plot'
    syncer.resync_item('movie-1', '1')
    assert syncer.changed is True  # what a row shows: reload
    assert query("SELECT c01 FROM movie WHERE c00 = 'Heat'") == [('New plot',)]


def test_a_shows_picture_only_update_reloads_no_rows_but_a_new_episode_does(syncer, silo):
    syncer.sync()
    syncer.resync_item('series-1', '2')
    syncer.changed = False
    silo.shows['series-1']['backdrop_url'] = 'https://silo.test/a/show-background.jpg'
    syncer.resync_item('series-1', '2')
    assert syncer.changed is False
    silo.episodes_of[('series-1', 2)].append(episode('series-1', 2, 2))
    syncer.resync_item('series-1', '2')
    assert syncer.changed is True


def test_progress_from_other_apps_sets_resume(syncer, query):
    syncer.sync()
    syncer.apply_progress([{'media_item_id': 'movie-2', 'position_seconds': 1325.5, 'duration_seconds': 7380,
                            'completed': False, 'updated_at': '2026-10-24T10:00:00Z'}])
    assert query("SELECT b.timeInSeconds, b.totalTimeInSeconds FROM bookmark b JOIN movie m ON m.idFile = b.idFile "
                 "WHERE m.c00 = 'Thief'") == [(1325.5, 7380.0)]


def test_a_second_viewing_keeps_its_place(syncer, query):
    syncer.sync()
    entry = {'media_item_id': 'movie-2', 'position_seconds': 1325.5, 'duration_seconds': 7380,
             'completed': True, 'updated_at': '2026-10-24T10:00:00Z'}
    state = ("SELECT f.playCount, b.timeInSeconds FROM movie m JOIN files f ON f.idFile = m.idFile "
             "LEFT JOIN bookmark b ON b.idFile = m.idFile WHERE m.c00 = 'Thief'")
    syncer.apply_progress([entry])
    assert query(state) == [(1, 1325.5)]
    # Finished again: Silo puts the position back to 0, and the place goes.
    syncer.apply_progress([dict(entry, position_seconds=0)])
    assert query(state) == [(1, None)]


def test_progress_kodi_already_has_changes_nothing(syncer):
    syncer.sync()
    entry = {'media_item_id': 'movie-2', 'position_seconds': 1325.5, 'duration_seconds': 7380,
             'completed': False, 'updated_at': '2026-10-24T10:00:00Z'}
    syncer.apply_progress([entry])
    assert syncer.changed is True
    syncer.changed = False
    syncer.apply_progress([dict(entry, position_seconds=1326)])  # Silo confirming Kodi's own
    assert syncer.changed is False


def test_lost_bookkeeping_does_not_duplicate(syncer, silo, query, tmp_path, open_kodi):
    syncer.sync()
    # The add-on's own database is gone (reinstall): a new sync must reuse Kodi's rows.
    (tmp_path / 'other').mkdir()
    fresh = Syncer(silo, SyncDB(str(tmp_path / 'other')), open_kodi, PORT)
    fresh.sync()
    assert query('SELECT COUNT(*) FROM movie')[0][0] == 2
    assert query('SELECT COUNT(*) FROM tvshow')[0][0] == 1
    assert query('SELECT COUNT(*) FROM episode')[0][0] == 3


def test_progress_moves_within_libraries(silo, open_kodi, tmp_path):
    for number in range(60):
        silo.add_movie(movie('extra-%d' % number, 'Film %d' % number, cast=[], crew=[]))
    seen = []
    Syncer(silo, SyncDB(str(tmp_path)), open_kodi, PORT, progress=lambda p, m: seen.append((p, m))).sync()
    percents = [p for p, _ in seen]
    assert percents == sorted(percents) and percents[-1] == 100
    assert 'Movies: 50 / 62' in [m for _, m in seen]
    assert any(m.startswith('TV: 0 / 2 seasons') for _, m in seen)


# Toy Story's poster thumbhash on a real Silo server, and the tint it gives.
TOY_STORY_TINT = 'FF2C3B42'


def test_ambient_tint_is_the_thumbhash_average_at_silo_luminance():
    from resources.lib.silokodi.mapping import ambient_tint
    tint = ambient_tint('U9cNLQhmeH+HSIhoh3Znd0hwlgVn')
    assert tint == TOY_STORY_TINT
    red, green, blue = (int(tint[i:i + 2], 16) / 255.0 for i in (2, 4, 6))
    assert abs(0.2126 * red + 0.7152 * green + 0.0722 * blue - 0.22) < 0.01
    assert ambient_tint('') == '' and ambient_tint('!!') == '' and ambient_tint(None) == ''


def test_a_cards_tint_is_its_own_pages_colour():
    # From the backdrop, as the page's colours: Home's full-screen artwork and the page it opens have one shade.
    from resources.lib.silokodi import mapping, pagefacts
    poster, backdrop = 'U9cNLQhmeH+HSIhoh3Znd0hwlgVn', 'HBkSHYSIeHiPiHh8eJd4eTN0EEQG'
    tint = mapping.card_tint({'poster_thumbhash': poster, 'backdrop_thumbhash': backdrop})
    page = pagefacts.tints(backdrop)['base']
    assert tint != TOY_STORY_TINT
    assert all(abs(int(tint[i:i + 2], 16) - int(page[i:i + 2], 16)) <= 4 for i in (2, 4, 6)), (tint, page)
    # A server that gives none, or none that can be read, for the backdrop: the poster's.
    assert mapping.card_tint({'poster_thumbhash': poster}) == TOY_STORY_TINT
    assert mapping.card_tint({'poster_thumbhash': poster, 'backdrop_thumbhash': '!!'}) == TOY_STORY_TINT
    assert mapping.card_tint({}) == ''

def test_home_rows_map_to_library_items(syncer, query):
    from resources.lib.silokodi.sync import home_row_items
    syncer.sync()
    movie_id = query("SELECT idMovie FROM movie WHERE c00 = 'Heat'")[0][0]
    show_id = query('SELECT idShow FROM tvshow')[0][0]
    next_episode = query("SELECT e.idEpisode FROM episode e JOIN files f ON f.idFile = e.idFile "
                         "WHERE f.strFilename LIKE '%series-1-s1e2%'")[0][0]
    cards = [{'content_id': 'movie-1', 'type': 'movie', 'poster_thumbhash': 'U9cNLQhmeH+HSIhoh3Znd0hwlgVn'},
             {'content_id': 'series-1', 'type': 'series', 'play_content_id': 'series-1-s1e2'},
             {'content_id': 'ebook-9', 'type': 'ebook'}]
    # In "what next" rows a show card is its next episode; elsewhere it is the show.
    assert home_row_items({'section_type': 'continue_watching', 'items': cards}, 'continue_watching', syncer.db) \
        == [{'type': 'movie', 'kodi_id': movie_id, 'tint': TOY_STORY_TINT, 'dismiss': True},
            {'type': 'episode', 'kodi_id': next_episode, 'tint': '', 'dismiss': True, 'next': True}]
    assert home_row_items({'section_type': 'collection', 'items': cards}, 'popular-imdb', syncer.db) \
        == [{'type': 'movie', 'kodi_id': movie_id, 'tint': TOY_STORY_TINT},
            {'type': 'tvshow', 'kodi_id': show_id, 'tint': ''}]


def test_continue_watching_episodes_carry_silos_series_backdrop(syncer, query):
    from resources.lib.silokodi.sync import home_row_items
    syncer.sync()
    card = {'content_id': 'series-1', 'type': 'series', 'play_content_id': 'series-1-s1e2',
            'backdrop_url': '/api/v2/artwork/season-1-backdrop.webp?sig=1'}
    [item] = home_row_items({'section_type': 'next_up', 'items': [card]}, 'next_up', syncer.db)
    assert item['backdrop'] == card['backdrop_url'] and item['content_id'] == 'series-1-s1e2'
    # Elsewhere a show card is the show, with its own art.
    [item] = home_row_items({'section_type': 'collection', 'items': [card]}, 'popular', syncer.db)
    assert 'backdrop' not in item


def test_a_card_takes_the_series_art_given_instead_of_the_still():
    details = {'title': 'Episode 2', 'art': {'thumb': 'still.jpg', 'tvshow.fanart': 'show.jpg'}}
    assert rows_module.card('episode', details)['art.landscape'] == 'still.jpg'
    assert rows_module.card('episode', details, landscape='row-art.jpg')['art.landscape'] == 'row-art.jpg'


def test_last_played_comes_from_watch_history(silo, syncer, query):
    syncer.sync()
    silo.history_entries = [
        {'content_id': 'series-1', 'type': 'series',
         'watch': {'media_item_id': 'series-1-s1e1', 'watched_at': '2026-10-20T20:00:00Z'}},
        {'content_id': 'movie-1', 'type': 'movie', 'watch': {'media_item_id': 'movie-1', 'watched_at': '2026-10-01T19:00:00Z'}},
        {'content_id': 'movie-1', 'type': 'movie', 'watch': {'media_item_id': 'movie-1', 'watched_at': '2025-01-01T19:00:00Z'}},
    ]
    since = syncer.sync_history()
    assert since == '2026-10-20T20:00:00Z'
    heat = "SELECT f.lastPlayed FROM files f JOIN movie m ON m.idFile = f.idFile WHERE m.c00 = 'Heat'"
    assert query(heat) == [(mapping.kodi_datetime('2026-10-01T19:00:00Z'),)]  # the latest of the two
    # Episodes get theirs too (Kodi derives a show's date from them).
    assert query("SELECT f.lastPlayed FROM files f JOIN episode e ON e.idFile = f.idFile WHERE e.c12 = '1' AND e.c13 = '1'") \
        == [(mapping.kodi_datetime('2026-10-20T20:00:00Z'),)]
    # A later check reads only newer entries...
    silo.history_entries.insert(0, {'content_id': 'movie-2', 'type': 'movie',
                                    'watch': {'media_item_id': 'movie-2', 'watched_at': '2026-10-24T21:00:00Z'}})
    assert syncer.sync_history(since) == '2026-10-24T21:00:00Z'
    # ...and a full resync, whose cards have no dates, keeps them.
    syncer.db.forget_fingerprints()
    syncer.sync()
    assert query(heat) == [(mapping.kodi_datetime('2026-10-01T19:00:00Z'),)]


def test_a_running_sync_waits_between_batches(silo, open_kodi, tmp_path):
    waits = []
    Syncer(silo, SyncDB(str(tmp_path)), open_kodi, PORT, wait_while_busy=lambda: waits.append(1)).sync()
    assert waits  # called between batches, so playback can pause it


def test_skin_layout_follows_silo_home_and_libraries():
    from resources.lib.silokodi.sync import MAX_ROWS, skin_layout
    home = [{'id': 'continue_watching', 'title': 'Continue Watching', 'section_type': 'continue_watching'},
            {'id': 'abc 1', 'title': 'Popular on IMDb', 'section_type': 'collection'}]
    libraries = [{'id': '1', 'name': 'Movies', 'type': 'movies'}, {'id': '2', 'name': 'Shows', 'type': 'series'}]
    library_sections = {'1': [{'id': 'recent', 'title': 'Recently Added', 'section_type': 'recently_added'}],
                        '2': [{'id': 's%d' % n, 'title': 'Row %d' % n} for n in range(20)]}
    layout = skin_layout(home, libraries, library_sections)
    assert layout['silo.pages'] == 'home,movies,series'
    assert layout['silo.home.count'] == '2'
    assert layout['silo.home.1.style'] == 'landscape' and layout['silo.home.2.style'] == 'poster'
    assert layout['silo.home.2.path'] == 'plugin://plugin.video.kodiconnectforsilo/?mode=widget&section=abc%201'
    # Recently Added is a row Kodi's library can list in Silo's order: native.
    assert layout['silo.movies.1.path'] == sync_module.native_path(
        {'section_type': 'recently_added'}, libraries[0])
    assert layout['silo.series.count'] == str(MAX_ROWS)
    # Unused slots are cleared, so rows removed in Silo don't linger in the skin.
    assert layout['silo.home.3.title'] == '' and layout['silo.home.%d.path' % MAX_ROWS] == ''


def test_skin_layout_without_movie_libraries_has_no_movies_page():
    from resources.lib.silokodi.sync import skin_layout
    layout = skin_layout([], [{'id': '2', 'type': 'series'}], {'2': [{'id': 'x', 'title': 'X'}]})
    assert layout['silo.pages'] == 'home,series'
    assert layout['silo.movies.count'] == '0'


def test_only_added_or_removed_titles_ask_for_a_library_update(silo, syncer):
    syncer.sync()
    assert syncer.added_or_removed  # the first sync adds everything
    syncer.added_or_removed = False
    silo.movies['movie-1']['user_state'] = {'played': True}
    silo.movies['movie-2']['title'] = 'Thief (1981)'
    syncer.sync()
    assert syncer.changed and not syncer.added_or_removed  # updates only
    del silo.movies['movie-2']
    syncer.sync()
    assert syncer.added_or_removed
    syncer.added_or_removed = False
    silo.episodes_of[('series-1', 2)].append(episode('series-1', 2, 2))
    syncer.sync()
    assert syncer.added_or_removed


def test_similar_path_encodes_the_genre_and_leaves_the_title_out():
    import json as json_module
    from urllib.parse import unquote
    from resources.lib.silokodi.mapping import similar_path
    path = similar_path('tvshow', 'Action & Adventure', 'Vigil')
    assert path.startswith('videodb://tvshows/titles/?xsp=') and '&' not in path and ' ' not in path
    rules = json_module.loads(unquote(path.split('=', 1)[1]))
    assert rules['type'] == 'tvshows' and rules['rules']['and'] == [
        {'field': 'genre', 'operator': 'is', 'value': ['Action & Adventure']},
        {'field': 'title', 'operator': 'isnot', 'value': ['Vigil']}]


def test_an_episode_page_has_its_series_more_like_this():
    from resources.lib.silokodi.mapping import similar_path, skyline_properties
    show = {'title': 'Vigil', 'genre': ['Crime', 'Drama']}
    props = skyline_properties('episode', {'season': 1, 'episode': 2, 'title': 'Two'}, show)
    assert props['silo.similar'] == similar_path('tvshow', 'Crime', 'Vigil')
    assert 'silo.similar' not in skyline_properties('episode', {'season': 1, 'episode': 2}, None)


def test_content_id_comes_from_play_urls_and_show_folders():
    from resources.lib.silokodi.mapping import SHOWS_PATH, content_id_from_path, play_url
    assert content_id_from_path(play_url(SHOWS_PATH + 'series-1/', 'episode-1-3-3', 'episode')) == 'episode-1-3-3'
    assert content_id_from_path(SHOWS_PATH + 'series-tvdb-384968/') == 'series-tvdb-384968'
    assert content_id_from_path('videodb://movies/titles/') is None


def test_collection_cards_follow_silos_groups_and_skip_empty_ones():
    from resources.lib.silokodi.sync import collection_cards
    tab = {'collections': [{'id': 'a', 'title': 'IMDb Popular', 'poster_url': 'https://x/a.jpg', 'item_count': 63}],
           'groups': [{'name': 'Lists', 'collections': [{'id': 'b', 'title': 'Oscars', 'item_count': 98},
                                                       {'id': 'e', 'title': 'Empty', 'item_count': 0}]}],
           'ungrouped': {'collections': [{'id': 'a', 'title': 'IMDb Popular', 'poster_url': 'https://x/a.jpg',
                                          'item_count': 63}]}}
    assert collection_cards(tab) == [{'id': 'b', 'title': 'Oscars', 'poster': '', 'count': 98},
                                     {'id': 'a', 'title': 'IMDb Popular', 'poster': 'https://x/a.jpg', 'count': 63}]


def test_skin_layout_links_each_page_to_its_collections():
    from resources.lib.silokodi.sync import skin_layout
    props = skin_layout([], [{'id': 1, 'type': 'movies'}, {'id': 4, 'type': 'movies'}], {})
    assert props['silo.movies.collections'] == \
        'plugin://plugin.video.kodiconnectforsilo/?mode=collections&libraries=1%2C4'
    assert props['silo.series.collections'] == ''


def test_request_cards_show_silos_state_and_tmdb_art():
    from resources.lib.silokodi.mapping import request_card
    result = {'media_type': 'movie', 'tmdb_id': 949, 'title': 'Heat', 'year': 1995, 'poster_path': '/p.jpg',
              'backdrop_path': '/b.jpg', 'vote_average': 7.94, 'availability': 'missing',
              'request': {'requestable': True}}
    card = request_card(result)
    assert card['poster'] == 'https://image.tmdb.org/t/p/w500/p.jpg' and card['rating'] == 7.9
    assert card['requestable'] and card['state'] == '' and card['label'] == ''
    mine = {'media_type': 'series', 'tmdb_id': 1, 'title': 'Vigil', 'state': 'processing', 'status': 'queued',
            'outcome': 'active'}
    assert request_card(mine)['label'] == 'Queued' and not request_card(mine)['requestable']
    assert request_card(mine)['long'] == 'Queued for download' and request_card(mine)['tint'] == 'FF38BDF8'
    held = dict(result, availability='available', library_content_id='movie-1', request={})
    assert request_card(held)['label'] == 'In library' and request_card(held)['content_id'] == 'movie-1'


def test_yours_splits_requests_on_the_way_from_those_you_can_watch():
    from resources.lib.silokodi import service as service_module

    class Client(object):
        def my_requests(self):
            return [{'media_type': 'movie', 'tmdb_id': 1, 'title': 'Dune', 'state': 'processing', 'status': 'queued'},
                    {'media_type': 'series', 'tmdb_id': 2, 'title': 'Industry', 'library_content_id': 'show-2'},
                    {'media_type': 'movie', 'tmdb_id': 3, 'title': 'Heat', 'state': 'available'}]

    class Db(object):
        def get(self, content_id):
            return {'kind': 'tvshow', 'kodi_id': 7}
    service = service_module.Service.__new__(service_module.Service)
    service.client, service.db = Client(), Db()
    assert [c['title'] for c in service.request_cards('mine:active')] == ['Dune']
    assert [c['title'] for c in service.request_cards('mine:available')] == ['Industry', 'Heat']
    assert len(service.request_cards('mine')) == 3


def test_requests_page_has_yours_on_the_way_first_and_those_you_can_watch_last():
    from resources.lib.silokodi import service as service_module

    def rows(order, filled):
        page = {'row_order': [{'key': key, 'type': kind, 'title': key.title()} for key, kind in order],
                'items': [{'key': key, 'results': [1]} for key in filled]}
        service = service_module.Service.__new__(service_module.Service)
        service.client = type('Client', (), {'discover_page': lambda self: page,
                                             'my_requests': lambda self: [{'title': 'Dune'}]})()
        return service.request_rows()
    found = rows([('trending', 'titles'), ('empty', 'titles'), ('studios', 'studios')], ['trending'])
    assert [row[0] for row in found] == ['mine:active', 'trending', 'brands:studios', 'mine:available']
    assert [row[3] if len(row) > 3 else '' for row in found] == ['yours', '', '', 'yours']
    # However many rows the server has, yours are among those published.
    many = ['row%d' % number for number in range(20)]
    found = rows([(key, 'titles') for key in many], many)
    assert len(found) == service_module.PUBLISHED_ROWS['requests'] and found[-1][0] == 'mine:available'


def test_request_progress_reads_as_silos_tv_app():
    progress = mapping.request_progress
    assert progress('pending')['label'] == 'Pending' and progress('pending')['tint'] == 'FFF59E0B'
    assert progress('processing', 'downloading')['label'] == 'Downloading'
    assert progress('processing')['label'] == 'On the way'
    assert progress('partially_available')['label'] == 'Partly in library'
    assert (progress('available')['done'], progress('available')['step']) == (4, 0)
    assert progress('failed')['long'] == 'Request failed' and progress('declined')['tint'] == 'FFFB7185'
    # No state (an older server): status and outcome decide.
    assert progress('', 'completed', 'active')['label'] == 'In library'
    assert progress('', 'queued', 'declined')['label'] == 'Declined'
    # A title nobody asked for: nothing to show, it can just be requested.
    assert progress('', requestable=True) is None
    assert progress('', available=True)['label'] == 'In library'


def test_request_body_carries_the_title_as_silo_needs_it():
    from resources.lib.silokodi.mapping import request_body
    detail = {'media_type': 'series', 'tmdb_id': 5, 'title': 'Vigil', 'year': '2021', 'tvdb_id': 9, 'imdb_id': '',
              'poster_path': '/p.jpg', 'seasons': [{'season_number': 1}]}
    assert request_body(detail) == {'media_type': 'series', 'tmdb_id': 5, 'title': 'Vigil', 'year': 2021,
                                    'tvdb_id': 9, 'poster_path': '/p.jpg'}


def test_skin_layout_adds_a_requests_page_when_the_profile_can_request():
    from resources.lib.silokodi.sync import skin_layout
    props = skin_layout([], [], {}, [('mine:active', 'Your Requests: In Progress', 'poster', 'yours'),
                                     ('trending_movies', 'Trending Movies')])
    assert props['silo.pages'] == 'home,requests' and props['silo.requests.count'] == '2'
    assert props['silo.requests.2.title'] == 'Trending Movies'
    assert props['silo.requests.2.path'] == 'plugin://plugin.video.kodiconnectforsilo/?mode=requests&row=trending_movies'
    # Whose row it is: your requests', or Discover's (none).
    assert props['silo.requests.1.section'] == 'yours' and props['silo.requests.2.section'] == ''
    assert 'requests' not in skin_layout([], [], {})['silo.pages']


def test_a_rows_path_is_also_published_under_its_style():
    from resources.lib.silokodi import sync
    props = sync.skin_layout([{'id': 'cw', 'title': 'Continue', 'section_type': 'continue_watching'},
                              {'id': 'top', 'title': 'Top'}], [], {})
    assert props['silo.home.1.landscape'] == props['silo.home.1.path'] and props['silo.home.1.poster'] == ''
    assert props['silo.home.1.type'] == 'continue_watching' and props['silo.home.2.type'] == ''
    assert props['silo.home.2.poster'] == props['silo.home.2.path'] and props['silo.home.2.landscape'] == ''
    assert sync.page_of('silo.movies.3.poster') == 'movies'
    assert sync.page_of('silo.movies.3.path') is None and sync.page_of('silo.pages') is None


def test_the_details_cache_looks_up_once_until_told_of_a_change():
    from resources.lib.silokodi.library import DetailsCache
    calls = []

    def fetch(kind, kodi_id, shows):
        calls.append((kind, kodi_id))
        return {'title': '%s %d' % (kind, kodi_id)}, None
    cache = DetailsCache(fetch)
    assert cache.get('episode', 1)['details']['title'] == 'episode 1'
    cache.get('episode', 1)
    cache.get('tvshow', 9)
    assert calls == [('episode', 1), ('tvshow', 9)]
    cache.forget('episode', 1)  # Kodi changed an uncached-show episode: shows are read again
    cache.get('episode', 1)
    cache.get('tvshow', 9)
    assert calls[2:] == [('episode', 1), ('tvshow', 9)]
    cache.clear()
    cache.get('episode', 1)
    assert len(calls) == 5


def test_an_episode_change_forgets_only_its_own_show():
    from resources.lib.silokodi.library import DetailsCache
    calls = []

    def fetch(kind, kodi_id, shows):
        calls.append((kind, kodi_id))
        return ({'tvshowid': 9} if kind == 'episode' else {'title': 'show'}), None
    cache = DetailsCache(fetch)
    for key in (('episode', 1), ('tvshow', 9), ('tvshow', 10)):
        cache.get(*key)
    cache.forget('episode', 1)
    for key in (('episode', 1), ('tvshow', 9), ('tvshow', 10)):
        cache.get(*key)
    assert calls[3:] == [('episode', 1), ('tvshow', 9)]


def test_the_details_cache_survives_a_restart_and_is_rechecked(tmp_path):
    from resources.lib.silokodi.library import DetailsCache
    library = {('episode', 1): {'title': 'Pilot', 'playcount': 0}, ('movie', 2): {'title': 'Heat'}}

    def fetch(kind, kodi_id, shows):
        details = library.get((kind, kodi_id))
        return (dict(details) if details else None), None
    path = str(tmp_path / 'details.json')
    before = DetailsCache(fetch)
    before.get('episode', 1)
    before.get('movie', 2)
    assert before.dirty
    before.save(path)
    assert not before.dirty

    after = DetailsCache(fetch)
    assert after.load(path) == 2
    assert after.get('episode', 1)['details']['title'] == 'Pilot'
    assert not after.recheck()  # nothing changed while Kodi was off
    library[('episode', 1)]['playcount'] = 1
    del library[('movie', 2)]
    assert after.recheck()
    assert after.get('episode', 1)['details']['playcount'] == 1
    assert ('movie', 2) not in after.titles
    assert DetailsCache(fetch).load(str(tmp_path / 'missing.json')) == 0


def test_episode_badges_take_silos_hdr_and_audio_labels():
    details = mapping.episode_stream_details({
        'files': [{'codec_video': 'hevc', 'hdr': True, 'audio_channels': 6, 'resolution': '2160p'}],
        'overlay_summary': {'hdr': 'HDR10+', 'audio': 'EAC3', 'audio_channels': '5.1'}})
    assert details['video'][0]['hdr'] == 'hdr10plus' and details['audio'][0]['codec'] == 'eac3'
    # As Kodi's JSON-RPC hands the stored details back (hdr is read as hdrtype):
    stored = {'video': [{'height': 2160, 'hdrtype': details['video'][0]['hdr']}], 'audio': details['audio']}
    assert mapping.quality_badges(stored) == ['4K', 'HDR10+', 'EAC3 5.1']
    # Without the summary, as before.
    plain = mapping.episode_stream_details({'files': [{'codec_video': 'hevc', 'hdr': True, 'audio_channels': 6}]})
    assert plain['video'][0]['hdr'] == 'hdr10' and plain['audio'][0]['codec'] == ''


def test_tech_lines_and_both_ratings():
    lines = mapping.tech_lines({'video': [{'height': 2160, 'hdrtype': 'hdr10plus'}],
                                'audio': [{'codec': 'eac3', 'channels': 6, 'language': 'eng'}],
                                'subtitle': [{'language': 'eng'}, {'language': 'fre'}, {'language': 'eng'}]})
    assert lines == {'silo.version': '4K · HDR10+', 'silo.audio': 'English · EAC3 · 5.1',
                     'silo.subtitles': 'English, French'}
    assert mapping.tech_lines({})['silo.subtitles'] == 'None'
    assert mapping.ratings({'rating_imdb': 8.7, 'rating_tmdb': 8}) == [('imdb', 8.7, 0), ('themoviedb', 8.0, 0)]
    props = mapping.skyline_properties('episode', {'season': 7, 'episode': 6, 'ratings': {}},
                                       {'ratings': {'imdb': {'rating': 8.7}, 'themoviedb': {'rating': 8.0}}})
    assert props['silo.rating.imdb'] == '8.7' and props['silo.rating.tmdb'] == '8.0'


def test_home_cards_carry_silos_text_and_resolved_art():
    from resources.lib.silokodi import rows
    episode = rows.card('episode', {
        'episodeid': 7, 'title': 'Zone of Death', 'showtitle': 'Marshals', 'season': 1, 'episode': 2,
        'firstaired': '2026-03-08', 'resume': {'position': 600, 'total': 2400}, 'playcount': 0,
        'art': {'thumb': 'still.jpg', 'tvshow.poster': 'poster.jpg', 'tvshow.fanart': 'fanart.jpg',
                'tvshow.clearlogo': 'logo.png'}}, {'mpaa': 'TV-14', 'genre': ['Drama']}, 'FF223344')
    assert episode['type'] == 'episode' and episode['dbid'] == '7'
    assert episode['card.title'] == 'Marshals' and episode['card.sub'] == 'S1 E2'
    assert episode['card.wide_sub'] == 'S1 E2 · Zone of Death' and episode['hero.title'] == ''
    assert episode['hero.meta'] == 'S1 E2 · Zone of Death' and episode['percent'] == '25'
    assert episode['hero.facts'] == 'S1 E2 · Zone of Death' and episode['rating.imdb'] == ''
    assert (episode['art.poster'], episode['art.landscape'], episode['art.fanart'], episode['art.clearlogo']) == \
        ('poster.jpg', 'still.jpg', 'fanart.jpg', 'logo.png')
    assert episode['mpaa'] == 'TV-14' and episode['tint'] == 'FF223344'
    movie = rows.card('movie', {'movieid': 3, 'title': 'Heat', 'year': 1995, 'art': {'poster': 'p.jpg'}})
    assert movie['card.title'] == 'Heat' and movie['card.sub'] == '1995' and movie['hero.title'] == 'Heat'
    props = rows.row_properties(2, [movie])
    assert props['silo.home.2.1.label'] == 'Heat' and props['silo.home.2.cards'] == '1'
    assert props['silo.home.2.2.label'] == '' and 'silo.home.2.%d.label' % rows.CARDS in props


def test_quickstart_sets_home_from_what_the_service_saved(tmp_path):
    from resources.lib.silokodi import quickstart
    from resources.lib.silokodi.syncdb import SyncDB
    assert quickstart.saved(str(tmp_path)) == ({}, {})
    db = SyncDB(str(tmp_path))
    db.set_meta('layout', {'silo.pages': 'home,movies', 'silo.home.1.landscape': 'plugin://x/?a=1',
                           'silo.movies.1.poster': 'plugin://x/?b=2', 'silo.movies.1.title': 'Recently Added'})
    db.set_meta('home_cards', {'silo.home.1.1.label': 'Heat'})
    db.close()
    props = quickstart.home_properties(*quickstart.saved(str(tmp_path)))
    assert props['silo.home.1.landscape'] == 'plugin://x/?a=1' and props['silo.movies.1.poster'] == ''
    assert props['silo.movies.1.title'] == 'Recently Added' and props['silo.home.1.1.label'] == 'Heat'


def test_a_requestable_title_card_and_page_prefixes():
    from resources.lib.silokodi import rows
    card = rows.request_card({'type': 'series', 'tmdb': 95396, 'title': 'Severance', 'year': 2022, 'rating': 8.4,
                              'label': 'Requested', 'overview': 'Work.', 'poster': 'p.jpg', 'backdrop': 'b.jpg'})
    assert card['type'] == 'request' and card['request.tmdb'] == '95396' and card['card.sub'] == 'SHOW · 2022'
    assert card['request.state'] == 'Requested' and card['request.library'] == ''
    assert card['hero.meta'] == '2022 · [COLOR 66EDEDED]TMDB[/COLOR] [B]8.4[/B]' and card['art.fanart'] == 'b.jpg'
    assert (card['hero.facts'], card['rating.tmdb']) == ('2022', '8.4')
    props = rows.row_properties(3, [card], 'requests')
    assert props['silo.requests.3.1.request.type'] == 'series' and props['silo.requests.3.cards'] == '1'
    # A Requests row has the skin's 12 slots, not Home's 25.
    props = rows.row_properties(3, [card] * 20, 'requests', 12)
    assert props['silo.requests.3.cards'] == '12' and 'silo.requests.3.12.type' in props
    assert 'silo.requests.3.13.type' not in props


def test_library_rows_kodi_can_order_load_natively():
    from resources.lib.silokodi import sync
    import json
    from urllib.parse import unquote
    movies = {'id': 1, 'type': 'movies', 'name': 'Films'}
    path = sync.native_path({'section_type': 'continue_watching'}, movies)
    assert path.startswith('videodb://movies/titles/?xsp=')
    query = json.loads(unquote(path.split('xsp=', 1)[1]))
    assert 'order' not in query and 'limit' not in query  # Kodi's list sorts, then cuts
    assert {'field': 'inprogress', 'operator': 'true', 'value': []} in query['rules']['and']
    assert {'field': 'tag', 'operator': 'is', 'value': ['Films']} in query['rules']['and']
    shows = {'id': 2, 'type': 'series', 'name': 'TV'}
    assert sync.native_path({'section_type': 'recently_added'}, shows).startswith('videodb://tvshows/titles/')
    assert sync.native_path({'section_type': 'continue_watching'}, shows) is None  # Silo's next-up
    assert sync.native_path({'section_type': 'recommended_for_you'}, movies) is None
    entry = sync.row_entry({'id': 'x', 'section_type': 'random', 'title': 'Random'}, '1', movies)
    assert entry['path'].startswith('videodb://')
    assert (entry['sort'], entry['order'], entry['limit']) == ('random', 'ascending', '25')
    plugin = sync.row_entry({'id': 'y', 'section_type': 'imdb_popular', 'title': 'IMDb'}, '1', movies)
    # Kodi's playlist order keeps Silo's (and isn't reloaded on every playback start and stop).
    assert (plugin['sort'], plugin['order'], plugin['limit']) == ('playlist', 'ascending', '')


def test_an_empty_kodi_library_row_gets_no_path(monkeypatch):
    from resources.lib.silokodi import kodi, service as service_module
    set_props = {}

    class Window(object):
        def __init__(self, *args):
            pass

        def setProperty(self, key, value):
            set_props[key] = value

    monkeypatch.setattr(service_module.xbmcgui, 'Window', Window)
    monkeypatch.setattr(kodi, 'get_property', lambda name: '7')
    asked = []

    def jsonrpc(method, **params):
        asked.append(params['directory'])
        return {'limits': {'total': 0 if 'inprogress' in params['directory'] else 3}}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    service = service_module.Service.__new__(service_module.Service)
    service.viewed_pages, service.loading_until, service.native_counts = {'movies'}, {}, {}
    service.layout = {'silo.movies.1.path': 'videodb://movies/titles/?xsp=inprogress',
                      'silo.movies.1.landscape': 'videodb://movies/titles/?xsp=inprogress',
                      'silo.movies.2.path': 'videodb://movies/titles/?xsp=recent',
                      'silo.movies.2.poster': 'videodb://movies/titles/?xsp=recent',
                      'silo.movies.3.poster': 'plugin://x/?mode=widget'}
    service.apply_layout()
    assert set_props['silo.movies.1.path'] == '' and set_props['silo.movies.1.landscape'] == ''
    assert set_props['silo.movies.2.poster'] == 'videodb://movies/titles/?xsp=recent&refresh=7'
    assert set_props['silo.movies.3.poster'] == 'plugin://x/?mode=widget&refresh=7'
    assert len(asked) == 2  # each path asked once, until the library changes


def test_dolby_vision_hdr10_plus_and_atmos_as_silo_names_them():
    from resources.lib.silokodi import mapping
    # MobLand S2E3 as Silo lists it: Dolby Vision with HDR10+, Atmos in EAC3.
    episode = {'files': [{'resolution': '2160p', 'codec_video': 'hevc', 'hdr': True, 'audio_channels': 6}],
               'overlay_summary': {'hdr': 'DV HDR10+', 'audio': 'Atmos'}}
    details = mapping.episode_stream_details(episode)
    assert details['video'][0]['hdr'] == 'dolbyvision'
    assert details['audio'][0]['codec'] == 'eac3_ddp_atmos'
    version = {'video_tracks': [{'codec': 'hevc', 'width': 3840, 'height': 1600, 'dolby_vision': 'Profile 8',
                                 'video_range_type': 'DOVIWithHDR10Plus'}],
               'audio_tracks': [{'codec': 'eac3', 'profile': 'Dolby Digital Plus + Dolby Atmos', 'channels': 6,
                                 'language': 'en'}]}
    full = mapping.stream_details(version)
    assert full['video'][0]['hdr'] == 'dolbyvision' and full['audio'][0]['codec'] == 'eac3_ddp_atmos'
    assert mapping.hdr_type({'video_range_type': 'HDR10Plus'}, {}) == 'hdr10plus'
    assert mapping.overlay_hdr('HDR10+') == 'hdr10plus' and mapping.overlay_hdr('', 'hdr10') == 'hdr10'
    kodi = {'video': [{'width': 3840, 'height': 1600, 'hdrtype': 'dolbyvision'}],
            'audio': [{'codec': 'eac3_ddp_atmos', 'channels': 6, 'language': 'en'}]}
    assert mapping.quality_badges(kodi) == ['4K', 'DOLBY VISION', 'ATMOS 5.1']
    assert mapping.tech_lines(kodi)['silo.audio'] == 'English · EAC3 Atmos · 5.1'
    assert mapping.tech_lines(kodi)['silo.version'] == '4K · Dolby Vision'



def test_a_second_sync_keeps_the_first_ones_change_pending(syncer):
    # A full resync, then the regular sync queued behind it before the
    # service handled the first one's change: it must still be flagged.
    assert syncer.sync() is True
    assert syncer.sync() is False
    assert syncer.changed is True
    syncer.changed = False  # the service handled it
    assert syncer.sync() is False and syncer.changed is False


def test_library_facts_line():
    from resources.lib.silokodi.service import library_facts
    assert library_facts({'movie': 1087, 'tvshow': 529, 'episode': 28374, 'season': 2125}) == \
        '1,087 movies  ·  529 shows  ·  28,374 episodes'
    assert library_facts({'movie': 1, 'tvshow': 1}) == '1 movie  ·  1 show'
    assert library_facts({}) == ''


def test_switching_profile_keeps_the_current_one_on_cancel(monkeypatch, tmp_path):
    from resources.lib.silokodi import auth
    from resources.lib.silokodi.store import Store
    store = Store(str(tmp_path))
    store.update(profile_id='me', profile_name='Ian')

    class Client(object):
        def profiles(self):
            return [{'id': 'me', 'name': 'Ian'}, {'id': 'aurora', 'name': 'Aurora'}]

    picks = []

    class Dialog(object):
        def select(self, heading, names, preselect=-1):
            picks.append(preselect)
            return answer[0]
    monkeypatch.setattr(auth.xbmcgui, 'Dialog', Dialog)
    answer = [-1]
    assert auth.choose_profile(store, Client(), switching=True) is False
    assert store.get('profile_id') == 'me' and picks == [0]  # the current profile preselected
    answer = [0]
    assert auth.choose_profile(store, Client(), switching=True) is False  # the same one: nothing to do
    answer = [1]
    assert auth.choose_profile(store, Client(), switching=True) is True
    assert store.get('profile_id') == 'aurora' and store.get('profile_name') == 'Aurora'


def test_a_household_profiles_libraries_come_from_its_own_list(syncer, silo):
    # The sync's list needs the primary profile; the layout's doesn't.
    assert [lib['id'] for lib in syncer.libraries(primary=False)] == [lib['id'] for lib in syncer.libraries()]


def test_a_household_profile_keeps_every_title(syncer, silo, query):
    from resources.lib.silokodi.api import ApiError
    syncer.sync()
    assert len(query('SELECT idMovie FROM movie')) == 2
    # As a household profile: /libraries is refused and Silo lists fewer titles.
    def refused():
        raise ApiError(403, 'permission_denied', "Admin access requires the account's primary profile")
    silo.libraries = refused
    del silo.movies['movie-2']
    syncer.sync()
    assert syncer.household is True
    assert len(query('SELECT idMovie FROM movie')) == 2  # Thief stays in Kodi


def test_trailer_key_prefers_an_official_english_youtube_trailer():
    videos = [{'kind': 'featurette', 'site': 'youtube', 'site_key': 'f'},
              {'kind': 'trailer', 'site': 'vimeo', 'site_key': 'v'},
              {'kind': 'trailer', 'site': 'youtube', 'site_key': 'de', 'language': 'de', 'is_official': True},
              {'kind': 'trailer', 'site': 'youtube', 'site_key': 'fan', 'language': 'en'},
              {'kind': 'trailer', 'site': 'youtube', 'site_key': 'en', 'language': 'en', 'is_official': True}]
    assert mapping.trailer_key({'videos': videos}) == 'en'
    assert mapping.trailer_key({'videos': videos[:2]}) == ''
    assert mapping.trailer_key({}) == ''


def test_a_show_is_marked_watched_when_every_episode_is():
    from resources.lib.silokodi.rows import watched_mark
    assert watched_mark('tvshow', {'episode': 8, 'watchedepisodes': 8}) == '1'
    assert watched_mark('tvshow', {'episode': 8, 'watchedepisodes': 7}) == ''
    assert watched_mark('tvshow', {'episode': 0, 'watchedepisodes': 0}) == ''
    assert watched_mark('movie', {'playcount': 2}) == '2'
    assert watched_mark('movie', {}) == ''


def test_the_hero_rating_dims_its_source_and_bolds_its_score():
    assert rows_module.rating_markup('IMDb 6.6') == '[COLOR 66EDEDED]IMDb[/COLOR] [B]6.6[/B]'
    assert rows_module.rating_markup('') == ''


def test_a_films_home_card_has_its_info_line_in_parts():
    from resources.lib.silokodi import rows
    film = rows.card('movie', {'movieid': 3, 'title': 'Heat', 'year': 1995, 'genre': ['Crime', 'Drama'],
                               'ratings': {'imdb': {'rating': 8.3, 'default': True}, 'themoviedb': {'rating': 7.9}}})
    assert film['hero.facts'] == '1995 · Crime'
    assert (film['rating.imdb'], film['rating.tmdb']) == ('8.3', '7.9')


def test_a_failed_batch_leaves_no_records_kodi_has_undone(silo, syncer, query):
    with pytest.raises(RuntimeError):
        with syncer.writing() as kodi:
            syncer.write_movie(kodi, silo.movies['movie-1'], {'id': '1', 'name': 'Movies'})
            raise RuntimeError('killed part way')
    assert query('SELECT COUNT(*) FROM movie') == [(0,)]
    assert syncer.db.get('movie-1') is None


def test_films_sharing_a_kodi_row_get_their_own_again(silo, syncer, query, open_kodi):
    syncer.sync()
    heat, thief = syncer.db.get('movie-1'), syncer.db.get('movie-2')
    with open_kodi() as kodi:  # Thief's row was overwritten by Heat's, as a failed batch used to cause
        kodi.cursor.execute('DELETE FROM movie WHERE idMovie = ?', (thief['kodi_id'],))
    syncer.db.put(**dict(thief, kodi_id=heat['kodi_id']))
    logged = []
    syncer.log = logged.append
    silo.calls = []
    assert syncer.sync() is True
    assert sorted(r[0] for r in query('SELECT c00 FROM movie')) == ['Heat', 'Thief']
    assert len(query('SELECT DISTINCT idFile FROM movie')) == 2
    assert syncer.db.get('movie-1')['kodi_id'] == heat['kodi_id']  # the film that kept the row is untouched
    assert syncer.db.get('movie-2')['kodi_id'] != heat['kodi_id']
    assert ('item', 'movie-1') not in silo.calls
    assert any('Thief' in line for line in logged)
    silo.calls = []
    syncer.sync()  # repaired: nothing left to do
    assert ('item', 'movie-2') not in silo.calls


def test_writes_inside_a_batch_commit_together(tmp_path):
    import sqlite3
    db = SyncDB(str(tmp_path))
    other = sqlite3.connect(db.path)

    def seen():
        return other.execute('SELECT COUNT(*) FROM items').fetchone()[0]
    with db.batch():
        db.put(content_id='a', kind='movie')
        with db.batch():
            db.put(content_id='b', kind='movie')
        assert seen() == 0            # not committed yet
    assert seen() == 2
    db.put(content_id='c', kind='movie')
    assert seen() == 3                # outside a batch, at once


def test_brand_cards_open_silos_browse_pages():
    studio = rows_module.brand_card({'slug': 'pixar', 'display_name': 'Pixar', 'logo_url': 'https://x/p.png'}, 'studio')
    assert studio['type'] == 'brand' and studio['request.more'] == 'browse:studio:pixar'
    assert studio['request.logo'] == 'https://x/p.png' and studio['card.title'] == 'Pixar'
    genre = rows_module.brand_card({'slug': 'action', 'display_name': 'Action', 'gradient_from': '#dc2626',
                                    'gradient_to': '#7f1d1d'}, 'genre')
    assert genre['request.from'] == 'FFDC2626' and genre['request.to'] == 'FF7F1D1D'
    pictured = rows_module.brand_card({'slug': 'pixar', 'display_name': 'Pixar'}, 'studio',
                                      {'backdrop': 'https://x/b.jpg', 'tint': 'FF101820'})
    assert pictured['art.fanart'] == 'https://x/b.jpg' and pictured['tint'] == 'FF101820'


def test_an_available_title_carries_silos_library_tags():
    card = rows_module.request_card({'type': 'movie', 'tmdb': 1, 'title': 'Heat', 'year': 1995, 'state': 'available'})
    assert card['request.library'] == '1' and card['request.state'] == 'Available' and card['card.sub'] == 'MOVIE · 1995'


def test_an_episode_without_videos_shows_its_series_trailers():
    from resources.lib.silokodi import service as service_module
    trailer = {'site': 'youtube', 'site_key': 'abc', 'name': 'Season 2 Trailer'}

    class Client(object):
        def item(self, content_id):
            return {'ep-1': {'id': 'ep-1', 'series_id': 'show-1'},
                    'show-1': {'id': 'show-1', 'videos': [trailer]}}[content_id]
    service = service_module.Service.__new__(service_module.Service)
    service.client = Client()
    assert [video['key'] for video in service.title_videos('ep-1')] == ['abc']
    assert [video['key'] for video in service.title_videos('show-1')] == ['abc']


def publishing_service(monkeypatch, props, folder):
    from resources.lib.silokodi import service as service_module

    class Window(object):
        def __init__(self, *args):
            pass

        def setProperty(self, key, value):
            props[key] = value

        def clearProperty(self, key):
            props.pop(key, None)

    class Db(object):
        def set_meta(self, key, value):
            pass
    monkeypatch.setattr(service_module.xbmcgui, 'Window', Window)
    service = service_module.Service.__new__(service_module.Service)
    import threading
    service.db, service.home_cards, service.cards_lock = Db(), {}, threading.Lock()
    service.discover_rows, service.cards_published, service.priority_cards = {}, 0, False
    service.kept_rows = {}
    service.page_sources = {'home': [('row%d' % n, None) for n in range(1, 21)], 'requests': [],
                            'movies': [('m%d' % n, '1') for n in range(1, 7)],
                            'series': [('s%d' % n, '2') for n in range(1, 7)]}
    service.layout = {'silo.home.%d.title' % n: 'Row %d' % n for n in range(1, 21)}
    service.layout.update({'silo.home.1.type': 'continue_watching', 'silo.series.1.type': 'continue_watching',
                           'silo.home.2.type': 'because_you_watched'})
    service.row_titles = {}
    asked = []

    def page_cards(page, row_id, library_id, keep=False, reused=None):
        asked.append((page, row_id, library_id))
        return [{'type': 'movie', 'label': row_id}]
    service.page_cards = page_cards
    service.row_folder = lambda create=True: str(folder)
    return service, asked


def test_every_row_a_skin_has_slots_for_is_published(monkeypatch, tmp_path):
    props = {}
    service, asked = publishing_service(monkeypatch, props, tmp_path)
    # Silo renamed row 6: its title follows.
    service.row_titles = {(None, 'row6'): 'Because You Watched Heat'}
    service.publish_home_cards()
    # Asked for together, in any order; a library's rows with their library.
    assert sorted(asked) == sorted([('home', 'row%d' % n, None) for n in range(1, 19)]
                                   + [('movies', 'm%d' % n, '1') for n in range(1, 7)]
                                   + [('series', 's%d' % n, '2') for n in range(1, 7)])
    assert props['silo.home.18.cards'] == '1' and 'silo.home.19.cards' not in props  # 18 slots
    # The first four rows inline; the rest as playlist files.
    assert props['silo.movies.4.1.label'] == 'm4' and 'silo.movies.4.file' not in props
    assert 'silo.movies.5.1.label' not in props and props['silo.series.6.cards'] == '1'
    with open(props['silo.movies.5.file'], encoding='utf-8') as handle:
        assert '#EXTINF:-1,m5' in handle.read()
    assert props['silo.home.6.title'] == 'Because You Watched Heat'
    # Unchanged rows keep their files; the files of rows that changed go.
    first = sorted(tmp_path.iterdir())
    service.publish_home_cards()
    assert sorted(tmp_path.iterdir()) == first
    stale = props['silo.home.5.file']
    service.page_cards = lambda page, row_id, library_id, **kwargs: [{'type': 'movie', 'label': row_id + ' new'}]
    service.publish_home_cards()
    assert props['silo.home.5.file'] != stale and os.path.exists(stale)  # a list may still read it
    service.publish_home_cards()
    assert not os.path.exists(stale)


def test_a_stops_publish_asks_only_for_continue_watching_and_keeps_the_rest(monkeypatch, tmp_path):
    props = {}
    service, asked = publishing_service(monkeypatch, props, tmp_path)
    service.publish_home_cards()
    before = dict(props)
    del asked[:]
    service.priority_cards = True
    service.publish_home_cards()
    assert sorted(asked) == [('home', 'row1', None), ('series', 's1', '2')]
    assert props == before  # the others kept what they showed, none cleared


def test_rows_whose_titles_change_only_with_the_catalog_keep_silos_answer(monkeypatch, tmp_path):
    from resources.lib.silokodi import service as service_module
    props = {}
    service, asked = publishing_service(monkeypatch, props, tmp_path)
    service.layout.update({'silo.home.3.type': 'collection', 'silo.home.4.type': 'recently_added',
                           'silo.home.5.type': 'custom_filter', 'silo.home.6.type': 'seasonal_themed'})
    silo = []
    service.widget_items = lambda row_id, library_id=None: silo.append(row_id) or [{'type': 'movie', 'kodi_id': 1}]

    def page_cards(page, row_id, library_id, keep=False, reused=None):
        items = service.silo_row(row_id, library_id, keep, reused)
        return [{'type': 'movie', 'label': '%s %d' % (row_id, len(items))}]
    service.page_cards = page_cards
    now = [1000.0]
    monkeypatch.setattr(service_module.time, 'time', lambda: now[0])
    service.publish_home_cards()
    assert {'row3', 'row4', 'row6'} <= set(silo)
    del silo[:]
    now[0] += 60
    service.publish_home_cards()  # a library update: a resume point, a watched flag
    assert not {'row3', 'row4', 'row6'} & set(silo)  # kept: only the catalog changes them
    assert {'row1', 'row2', 'row5'} <= set(silo)  # Continue Watching, Because You Watched, a filter: asked
    assert props['silo.home.3.1.label'] == 'row3 1'  # the cards built again from the kept answer
    del silo[:]
    now[0] += service_module.ROW_KEEP
    service.publish_home_cards()
    assert 'row3' in silo  # kept no longer than ROW_KEEP
    del silo[:]
    service.forget_rows()  # another profile
    service.publish_home_cards()
    assert 'row3' in silo


def test_rows_wait_for_playback_to_stop_before_reloading(monkeypatch):
    from resources.lib.silokodi import kodi, service as service_module
    monkeypatch.setattr(kodi, 'get_property', lambda name: '8')
    service = service_module.Service.__new__(service_module.Service)
    service.layout, service.refresh_token, service.home_cards_due = {'silo.home.5.poster': 'x'}, '7', 0
    service.cards_published = service.rows_refresh_due = service.rows_refreshed = 0
    service.priority_cards = False
    applied = []
    service.apply_layout = lambda page=None: applied.append(page)
    service.playing = lambda: True
    service.note_refresh()
    assert applied == []          # a film is playing: the rows keep their paths
    service.playing = lambda: False
    service.note_refresh()
    assert applied == []          # stopped: once the burst of changes settles
    service.rows_refresh_due = 1  # ... which it has
    service.priority_cards = True
    service.note_refresh()
    assert applied == []          # but a stop's Continue Watching goes first
    service.priority_cards = False
    service.note_refresh()
    assert applied == [None]      # they reload


def test_the_playing_episode_has_its_series_ratings_and_silos_badges(monkeypatch):
    from resources.lib.silokodi import kodi, service as service_module
    published = {}
    monkeypatch.setattr(kodi, 'set_property', lambda key, value: published.__setitem__(key, value))

    class Db(object):
        def get(self, content_id):
            return {'kind': 'episode', 'kodi_id': 5}

    class Details(object):
        def get(self, kind, kodi_id):
            return {'details': {'season': 3, 'episode': 5, 'firstaired': '2026-07-19', 'ratings': {},
                                'art': {'tvshow.silotint': 'image://FF8C5F4A/'},
                                'streamdetails': {'video': [{'width': 3840, 'height': 2160, 'hdrtype': 'dolbyvision'}],
                                                  'audio': [{'codec': 'eac3_ddp_atmos', 'channels': 6}]}},
                    'show': {'mpaa': 'TV-MA', 'ratings': {'imdb': {'rating': 8.2}, 'themoviedb': {'rating': 8.4}}}}
    service = service_module.Service.__new__(service_module.Service)
    service.db, service.details = Db(), Details()
    service.publish_playing('episode-1')
    assert (published['playing.rating.imdb'], published['playing.rating.tmdb']) == ('8.2', '8.4')
    assert published['playing.badge3'] == 'ATMOS 5.1' and published['playing.mpaa'] == 'TV-MA'
    assert published['playing.air_date'] == '19 Jul 2026'
    assert published['playing.tint'] == 'FF8C5F4A'  # its show's colour, for the pause screen


def test_the_hero_extras_carry_tmdbs_score_for_kodis_lists():
    # Kodi's lists load only a title's default rating (IMDb's when it has one).
    details = {'genre': ['Crime'], 'ratings': {'imdb': {'rating': 8.3}, 'themoviedb': {'rating': 7.94}}}
    extras = mapping.hero_extras('movie', details)
    assert extras['silotmdb'] == '7.9' and extras['silogenre'] == 'Crime'


def test_marking_unwatched_right_after_playback_reaches_silo(monkeypatch):
    from resources.lib.silokodi import kodi, service as service_module
    monkeypatch.setattr(kodi, 'log', lambda *a, **k: None)
    calls = []

    class Client(object):
        def mark_watched(self, content_id):
            calls.append(('watched', content_id))

        def mark_unwatched(self, content_id):
            calls.append(('unwatched', content_id))

    class Db(object):
        def by_kodi(self, kind, kodi_id):
            return {'content_id': 'episode-1', 'state': '1'}

        def set_state(self, content_id, state):
            pass

        def meta(self, key):
            return None
    service = service_module.Service.__new__(service_module.Service)
    service.client, service.db = Client(), Db()
    service.marks = service_module.Marks(service.client, service.db, lambda: 'p1')
    service.recently_played = {'episode-1': service_module.time.time()}   # it just finished playing
    service.kodi_updated({'item': {'type': 'episode', 'id': 7}, 'playcount': 1})
    assert calls == []                      # Kodi's own "watched" after playback
    service.kodi_updated({'item': {'type': 'episode', 'id': 7}, 'playcount': 0})
    assert calls == [('unwatched', 'episode-1')]


def test_artwork_skips_svg_kodi_cannot_draw():
    item = {'content_id': 'series-1', 'poster_url': 'https://image.tmdb.org/t/p/w500/a.webp?sig=1',
            'logo_url': 'https://image.tmdb.org/t/p/w500/b.SVG?sig=2'}
    local, remote = mapping.artwork(item, mapping.SHOW_ART, 57578)
    assert set(local) == set(remote) == {'poster'}


def test_new_episode_is_a_recent_unwatched_air_date():
    from datetime import datetime
    now = datetime(2026, 11, 1, 12, 0, 0)
    assert mapping.new_episode({'newestaired': '2026-10-30'}, now)
    assert mapping.new_episode({'newestaired': '2026-11-01'}, now)
    assert not mapping.new_episode({'newestaired': '2026-10-20'}, now)  # older than a week
    assert not mapping.new_episode({'newestaired': '2026-11-05'}, now)  # not aired yet
    assert not mapping.new_episode({'newestaired': ''}, now)
    assert not mapping.new_episode({}, now)


def test_time_left():
    assert mapping.time_left({'position': 600, 'total': 2520}) == '32 min left'
    assert mapping.time_left({'position': 60, 'total': 3960}) == '1 h 5 min left'
    assert mapping.time_left({'position': 600, 'total': 2520}, short=True) == '32m'
    assert mapping.time_left({'position': 60, 'total': 3960}, short=True) == '1h 5m'
    assert mapping.time_left({'position': 0, 'total': 7200}, short=True) == ''
    assert mapping.time_left({'position': 60, 'total': 3660}) == '1 h left'
    assert mapping.time_left({'position': 2500, 'total': 2520}) == '1 min left'
    assert mapping.time_left({}) == '' and mapping.time_left(None) == ''


def test_dismiss_uses_silos_anchor_for_each_kind_of_card(monkeypatch, tmp_path):
    from resources.lib.silokodi import kodi, recents, service as service_module
    monkeypatch.setattr(kodi, 'profile_dir', lambda: str(tmp_path))  # Recents keeps what's dismissed out too

    class Host(object):
        def __init__(self, cards):
            self.cards, self.calls, self.queued = cards, [], []
            self.db = self
            self.client = self

        def by_kodi(self, kind, kodi_id):
            return {'content_id': 'episode-%d' % (kodi_id - 6)} if kind == 'episode' else None

        def home_sections(self):
            return [{'id': 'pop', 'type': 'collection'}, {'id': 'cw', 'type': 'continue_watching'}]

        def get(self, path):
            assert path == '/home/sections/cw/items'
            return {'items': self.cards}

        def dismiss_home_item(self, surface, item_id, body):
            self.calls.append((surface, item_id, body))

        def enqueue(self, task):
            self.queued.append(task)

        def dismissed(self, *args):
            return service_module.Service.dismissed(self, *args)

    host = Host([{'content_id': 'episode-1', 'series_id': 'series-1', 'progress_updated_at': '2026-10-25T11:57:37.000Z'},
                 {'content_id': 'episode-2', 'play_content_id': 'episode-2', 'series_id': 'series-2'}])
    dismiss = service_module.Service.dismiss
    assert dismiss(host, 'episode', '7') == {'dismissed': 'episode-1'}
    assert dismiss(host, 'episode', '8') == {'dismissed': 'episode-2'}
    assert host.calls == [('continue_watching', 'episode-1', {'progress_updated_at': '2026-10-25T11:57:37.000Z'}),
                          ('next_up', 'episode-2', {'series_id': 'series-2'})]
    assert host.queued == ['homecards', 'homecards']
    assert sorted(recents.load()['hidden']) == ['episode:7', 'episode:8']
    assert 'error' in dismiss(host, 'movie', '3') and 'error' in dismiss(host, 'episode', 'x')
    # Removed in another app already: nothing to tell Silo, but it leaves Recents.
    host.recents_due, calls = False, list(host.calls)
    assert dismiss(host, 'episode', '9') == {'dismissed': 'episode-3'}
    assert host.calls == calls and host.recents_due and 'episode:9' in recents.load()['hidden']


def test_continue_watching_is_kept_for_recents():
    from resources.lib.silokodi import service as service_module

    class Host(object):
        note_watching, watching_now = service_module.Service.note_watching, service_module.Service.watching_now

        def __init__(self, *rows):
            self.home_rows, self.watching, self.recents_due = list(rows), {}, False

    host = Host({'id': 5, 'section_type': 'continue_watching', 'item_limit': 2}, {'id': 6, 'section_type': 'genre'})
    film, episode = {'type': 'movie', 'kodi_id': 3}, {'type': 'episode', 'kodi_id': 9}
    assert host.watching_now() is None
    host.note_watching('6', {'items': [{}]}, [film], 100)
    assert host.watching_now() is None and not host.recents_due  # another row
    # An unstarted next episode doesn't count towards the row's limit.
    page = {'section_type': 'continue_watching', 'items': [{'progress_updated_at': 'x'}, {}]}
    host.note_watching('5', page, [film, episode], 100)
    assert host.watching_now() == {'asked': 100, 'titles': {('movie', 3), ('episode', 9)}, 'full': False}
    assert host.recents_due
    host.recents_due = False
    host.note_watching(5, page, [episode, film], 200)
    assert host.watching_now()['asked'] == 200 and not host.recents_due  # the same titles
    host.note_watching(5, {'section_type': 'continue_watching', 'items': [{'progress_updated_at': 'x'}] * 2}, [episode], 300)
    assert host.recents_due and host.watching_now() == {'asked': 300, 'titles': {('episode', 9)}, 'full': True}
    host.home_rows = []  # taken off the profile's home: it says nothing now
    assert host.watching_now() is None


def test_ranked_rows_default_to_silos_ranked_lists_until_chosen():
    from resources.lib.silokodi import rows
    sections = [{'id': 1, 'title': 'IMDb Popular Shows'}, {'id': 2, 'title': 'Trending This Week Movies'},
                {'id': 3, 'title': 'Popular on Netflix Shows'}]
    assert rows.ranked_rows('', sections) == {'1', '2'}
    assert rows.ranked_rows('3,1', sections) == {'3', '1'}
    assert rows.ranked_rows('none', sections) == set()


def test_a_ranked_home_row_has_its_own_style():
    from resources.lib.silokodi.sync import skin_layout
    home = [{'id': 7, 'title': 'IMDb Popular Shows', 'section_type': 'collection'},
            {'id': 8, 'title': 'Continue Watching', 'section_type': 'continue_watching'},
            {'id': 9, 'title': 'Popular on Netflix Shows', 'section_type': 'collection'}]
    layout = skin_layout(home, [], {}, ranked={'7'})
    assert [layout['silo.home.%d.style' % n] for n in (1, 2, 3)] == ['ranked', 'landscape', 'poster']
    assert layout['silo.home.1.ranked'] == layout['silo.home.1.path'] and layout['silo.home.1.poster'] == ''
    # Ranking a row changes its path, so the row reloads.
    assert 'ranked=1' in layout['silo.home.1.path'] and 'ranked' not in layout['silo.home.3.path']


def test_ranking_rows_give_places_whatever_is_numbered():
    from resources.lib.silokodi import rows
    assert rows.ranking('Trending This Week Shows') and rows.ranking('Popular on Netflix Movies')
    assert rows.ranking('IMDb Popular Shows') and not rows.ranking('Family Halloween') and not rows.ranking(None)


def test_box_sets_become_kodi_movie_sets(silo, syncer, query):
    silo.libraries_list[0]['box_sets_enabled'] = True
    silo.add_movie(movie('movie-3', 'Collateral'))
    silo.box_sets['86'] = {'id': '86', 'title': 'Michael Mann Box Set', 'overview': 'Two films.',
                           'poster_url': 'https://image.tmdb.org/p.jpg', 'members': ['movie-1', 'movie-2'],
                           'first_year': 1981, 'last_year': 1995}
    syncer.sync()
    (set_id, name, overview), = query('SELECT idSet, strSet, strOverview FROM sets')
    assert (name, overview) == ('Michael Mann Box Set', 'Two films.')
    assert query('SELECT c00 FROM movie WHERE idSet = ? ORDER BY c00', (set_id,)) == [('Heat',), ('Thief',)]
    # Every film but the first by title is tagged, for a skin's grid to hide.
    member = "SELECT m.c00 FROM movie m JOIN tag_link l ON l.media_id = m.idMovie AND l.media_type = 'movie' " \
             "JOIN tag t USING (tag_id) WHERE t.name = 'Silo box set member' ORDER BY m.c00"
    assert query(member) == [('Thief',)]
    art = dict(query("SELECT type, url FROM art WHERE media_type = 'set' AND media_id = ?", (set_id,)))
    assert art == {'poster': mapping.art_url(PORT, 'box_set:86', 'poster'), 'silocount': '2 movies',
                   'siloyears': '1981 – 1995', 'silooverview': 'Two films.'}
    # Written by a version that said "2 films": put right without asking Silo again.
    stored = syncer.db.meta('box_sets')
    stored['1']['86'].update(count='2 films', art_version=3)
    syncer.db.set_meta('box_sets', stored)
    syncer.sync()
    assert query("SELECT url FROM art WHERE type = 'silocount'") == [('2 movies',)]
    # Asked about recently: no box set is fetched again, and a rewritten film stays in its set.
    silo.calls = []
    silo.movies['movie-1']['title'] = 'Heat (1995)'
    syncer.sync()
    assert [c for c in silo.calls if c[0] == 'box_set'] == []
    assert query('SELECT COUNT(*) FROM movie WHERE idSet = ?', (set_id,)) == [(2,)]
    assert query(member) == [('Thief',)]  # the rewrite kept the tag
    # A film joins: the next time its films are asked about, the set takes it in.
    silo.box_sets['86']['members'].append('movie-3')
    ask_again(syncer)
    syncer.sync()
    assert query('SELECT COUNT(*) FROM movie WHERE idSet = ?', (set_id,)) == [(3,)]
    # Box sets turned off: the set goes and its films are free.
    silo.libraries_list[0]['box_sets_enabled'] = False
    syncer.sync()
    assert query('SELECT COUNT(*) FROM sets') == [(0,)]
    assert query('SELECT COUNT(*) FROM movie WHERE idSet IS NOT NULL') == [(0,)]
    assert query(member) == []


def ask_again(syncer):
    """As if a day has gone by since the last box set answers."""
    stored = syncer.db.meta('box_set_movies')
    syncer.db.set_meta('box_set_movies', {library: {c: [box, 0] for c, (box, _) in movies.items()}
                                          for library, movies in stored.items()})


def test_an_answer_settles_a_box_sets_other_films(silo, syncer):
    silo.libraries_list[0]['box_sets_enabled'] = True
    silo.box_sets['86'] = {'id': '86', 'title': 'Set', 'members': ['movie-1', 'movie-2']}
    silo.calls = []
    syncer.sync()
    assert len([c for c in silo.calls if c[0] == 'box_set']) == 1


def test_a_box_set_goes_when_silo_stops_listing_its_films(silo, syncer, query):
    silo.libraries_list[0]['box_sets_enabled'] = True
    silo.box_sets['86'] = {'id': '86', 'title': 'Set', 'members': ['movie-1', 'movie-2']}
    syncer.sync()
    assert query('SELECT COUNT(*) FROM sets') == [(1,)]
    del silo.box_sets['86']
    ask_again(syncer)
    syncer.sync()
    assert query('SELECT COUNT(*) FROM sets') == [(0,)]
    assert query('SELECT COUNT(*) FROM movie WHERE idSet IS NOT NULL') == [(0,)]


def test_a_box_set_error_keeps_the_sets_and_doesnt_stop_the_sync(silo, syncer, query):
    silo.libraries_list[0]['box_sets_enabled'] = True
    silo.box_sets['86'] = {'id': '86', 'title': 'Set', 'members': ['movie-1', 'movie-2']}
    syncer.sync()
    ask_again(syncer)
    silo.box_set_error = ApiError(422, 'validation_failed', 'The request did not pass validation')
    silo.add_movie(movie('movie-3', 'Collateral'))
    syncer.sync()  # doesn't raise: Silo's validation error stayed in the box sets
    assert query('SELECT COUNT(*) FROM sets') == [(1,)]
    assert query('SELECT COUNT(*) FROM movie') == [(3,)]


def test_a_sync_asks_about_a_limited_number_of_films(silo, syncer, monkeypatch):
    monkeypatch.setattr(sync_module, 'BOX_SET_CHECKS', 1)
    silo.libraries_list[0]['box_sets_enabled'] = True
    silo.calls = []
    syncer.sync()
    assert len([c for c in silo.calls if c[0] == 'box_set']) == 1
    silo.calls = []
    syncer.sync()  # the film it didn't reach
    assert len([c for c in silo.calls if c[0] == 'box_set']) == 1
    silo.calls = []
    syncer.sync()  # every film asked about recently
    assert [c for c in silo.calls if c[0] == 'box_set'] == []


def test_box_set_facts_read_as_silos():
    assert mapping.box_set_facts({'movie_count': 8, 'first_year': 2001, 'last_year': 2011}) == ('8 movies', '2001 – 2011')
    assert mapping.box_set_facts({'movie_count': 1, 'first_year': 2020, 'last_year': 2020}) == ('1 movie', '2020')


def test_episodes_carry_their_air_date_as_a_skin_writes_it(silo, syncer, query):
    syncer.sync()
    dates = query("SELECT a.url, e.c05 FROM art a JOIN episode e ON e.idEpisode = a.media_id "
                  "WHERE a.media_type = 'episode' AND a.type = 'siloaired'")
    assert dates and all(url == mapping.short_date(aired) for url, aired in dates)
    assert mapping.short_date('2026-10-21') == '21 Oct 2026' and mapping.short_date('') == ''


def test_a_full_resync_drops_silos_cached_images_and_shows_progress(monkeypatch):
    from resources.lib.silokodi import kodi
    from resources.lib.silokodi import service as service_module
    calls = []

    def jsonrpc(method, **params):
        calls.append((method, params))
        if method == 'Textures.GetTextures':
            return {'textures': [{'textureid': 4}, {'textureid': 9}]}
    monkeypatch.setattr(kodi, 'jsonrpc', jsonrpc)
    synced, forgot = [], []
    service = service_module.Service.__new__(service_module.Service)
    service.store = type('Store', (), {'signed_in': True})()
    service.db = type('Db', (), {'forget_fingerprints': lambda self: forgot.append(True)})()
    service.port = 57578
    service.playing = lambda: False
    service.pictures = type('Pictures', (), {'look_again': lambda self: None})()
    service.run_sync = lambda show=False: synced.append(show)
    service.marks = type('Marks', (), {'send': lambda self: None})()
    service.do('fullsync')
    assert calls[0] == ('Textures.GetTextures', {'properties': ['url'], 'filter': {
        'field': 'url', 'operator': 'startswith', 'value': 'http://127.0.0.1:57578/art/'}})
    assert [params['textureid'] for method, params in calls[1:]] == [4, 9]
    assert forgot == [True] and synced == [True]
    # The hourly sync leaves the cache alone, and its progress to the setting.
    del calls[:], synced[:]
    service.do('sync')
    assert calls == [] and synced == [False]


def test_a_full_resync_asked_for_during_playback_says_it_waits():
    from resources.lib.silokodi import commands
    queued = []
    service = type('Service', (), {'enqueue': lambda self, task: queued.append(task),
                                   'playing': lambda self: True})()
    assert commands.handle(service, 'fullsync', {}) == {'waiting': True}
    assert queued == ['fullsync']


def test_removing_everything_adds_it_back_at_once_with_fresh_images(monkeypatch):
    from resources.lib.silokodi import kodi
    from resources.lib.silokodi import service as service_module
    calls, removed, queued, cleared = [], [], [], []
    monkeypatch.setattr(kodi, 'jsonrpc', lambda method, **params: calls.append(method) or {})
    service = service_module.Service.__new__(service_module.Service)
    service.store = type('Store', (), {'signed_in': True})()
    service.db = type('Db', (), {'libraries': lambda self: ['1', '2'],
                                 'clear': lambda self: cleared.append(True)})()
    service.syncer = type('Syncer', (), {'remove_library': lambda self, library_id: removed.append(library_id)})()
    service.port = 57578
    service.pictures = type('Pictures', (), {'look_again': lambda self: None})()
    service.enqueue = queued.append
    service.marks = type('Marks', (), {'send': lambda self: None})()
    service.do('reset')
    assert removed == ['1', '2'] and cleared == [True]
    assert calls == ['Textures.GetTextures'] and queued == ['sync']



# ----- labels from a title's best copy (0.18.1) -----

def _widths(query):
    return dict(query("SELECT f.strFilename, s.iVideoWidth FROM streamdetails s JOIN files f USING (idFile) "
                      "WHERE s.iStreamType = 0"))


def test_titles_labelled_from_an_older_1080p_copy_are_relabelled_once(silo, syncer, query):
    # Written before 0.18.1: the 1080p copy came first, so Kodi says 1080p.
    hd = {'file_id': '7', 'resolution': '1080p', 'codec_video': 'h264', 'hdr': False,
          'video_tracks': [{'codec': 'h264', 'width': 1920, 'height': 1080}]}
    uhd = silo.movies['movie-1']['versions'][0]
    silo.movies['movie-1']['versions'] = [hd]
    episode_files = silo.episodes_of[('series-1', 1)][0]['files']
    silo.episodes_of[('series-1', 1)][0]['files'] = [dict(episode_files[0], resolution='1080p', file_id='e7')]
    syncer.sync()
    syncer.db.set_meta(sync_module.RELABELLED, [])  # as if synced by 0.18.0
    widths = _widths(query)
    assert widths[mapping.MOVIES_PATH + '?mode=play&id=movie-1&type=movie'] == 1920
    # Silo lists the copies by file id: the 1080p one is still first.
    silo.movies['movie-1']['versions'] = [hd, uhd]
    silo.episodes_of[('series-1', 1)][0]['files'] = [dict(episode_files[0], resolution='1080p', file_id='e7'),
                                                     episode_files[0]]
    silo.calls[:] = []
    syncer.sync()
    widths = _widths(query)
    assert widths[mapping.MOVIES_PATH + '?mode=play&id=movie-1&type=movie'] == 3840
    assert all(width == 3840 for width in widths.values())
    # Only the mislabelled titles were fetched again: not Thief, already 4K.
    assert ('item', 'movie-1') in silo.calls and ('item', 'movie-2') not in silo.calls
    assert ('season_episodes', 'series-1', 2) not in silo.calls
    # Once: the next sync doesn't ask Silo again.
    silo.calls[:] = []
    syncer.sync()
    assert not [c for c in silo.calls if c[0] in ('ids_with_resolution', 'item')]


def test_a_fresh_library_is_not_checked_for_old_labels(silo, syncer):
    syncer.sync()
    assert not [c for c in silo.calls if c[0] == 'ids_with_resolution']
    assert sorted(syncer.db.meta(sync_module.RELABELLED)) == ['1:movie', '2:episode']


def test_a_started_show_has_its_episodes_left():
    # Silo's watch-status corner: a count only on a show started and not finished.
    from resources.lib.silokodi.rows import episodes_left
    assert episodes_left('tvshow', {'episode': 8, 'watchedepisodes': 2}) == '6'
    assert episodes_left('tvshow', {'episode': 8, 'watchedepisodes': 0}) == ''  # not started
    assert episodes_left('tvshow', {'episode': 8, 'watchedepisodes': 8}) == ''  # the tick instead
    assert episodes_left('movie', {'playcount': 0}) == ''


def test_also_in_lists_the_library_collections_a_title_is_in():
    from resources.lib.silokodi.sync import also_in_cards
    answer = {'items': [
        {'id': 'c1', 'source': 'library', 'title': 'Christmas', 'poster_url': '/api/v2/art/c1?sig=x',
         'item_count': 24, 'library_id': 3},
        {'id': 'c2', 'source': 'user', 'title': 'My list', 'poster_url': '', 'item_count': 5,
         'creator_profile_id': 'p1'},
        {'id': 'c3', 'source': 'library', 'title': 'Empty', 'item_count': 0, 'library_id': 3}],
        'preview_items': []}
    assert also_in_cards(answer, 'https://silo.test/') == [
        {'id': 'c1', 'title': 'Christmas', 'count': 24, 'poster': 'https://silo.test/api/v2/art/c1?sig=x',
         'library': '3'}]
    assert also_in_cards({}, 'https://silo.test') == []


def test_a_watch_state_kodi_already_has_is_not_a_change():
    from resources.lib.silokodi.sync import same_play_state
    assert same_play_state((1, 0), 2, 0)          # watched either way
    assert same_play_state((0, 600.4), 0, 601)    # resume within 2 s
    assert not same_play_state((0, 600), 0, 1200)
    assert not same_play_state((0, 0), 1, 0)       # now watched
    assert same_play_state((0, None), 0, 0)


def test_a_row_file_gives_its_items_the_published_cards_properties(tmp_path):
    cards = [{'type': 'movie', 'dbid': '7', 'label': 'Heat', 'card.title': 'Heat', 'plot': 'One.\nTwo.',
              'art.poster': 'http://x/p.jpg', 'rank': ''},
             {'type': 'request', 'label': 'Dune', 'request.type': 'movie', 'request.tmdb': '438631'}]
    text = rows_module.row_file_text(cards)
    assert text.splitlines() == [
        '#EXTM3U',
        '#EXTINF:-1,Heat', '#KODIPROP:home.type=movie', '#KODIPROP:home.dbid=7', '#KODIPROP:home.label=Heat',
        '#KODIPROP:home.card.title=Heat', '#KODIPROP:home.plot=One.[CR]Two.',
        '#KODIPROP:home.art.poster=http://x/p.jpg',
        'plugin://plugin.video.kodiconnectforsilo/?mode=info&type=movie&dbid=7',
        '#EXTINF:-1,Dune', '#KODIPROP:home.type=request', '#KODIPROP:home.label=Dune',
        '#KODIPROP:home.request.type=movie', '#KODIPROP:home.request.tmdb=438631',
        'plugin://plugin.video.kodiconnectforsilo/?mode=request_info&type=movie&tmdb=438631']
    assert rows_module.row_file_text(cards[:1]).splitlines()[-3:] == rows_module.HIDDEN_ITEM  # a row of one
    props = rows_module.file_row_properties(5, cards, 'home', str(tmp_path))
    assert props['silo.home.5.cards'] == '2' and props['silo.home.5.file'].endswith('.m3u')
    assert rows_module.file_row_properties(5, cards, 'home', str(tmp_path)) == props  # named by content
    assert [p.name for p in tmp_path.iterdir()] == [os.path.basename(props['silo.home.5.file'])]
    assert rows_module.file_row_properties(6, [], 'home', str(tmp_path)) == {'silo.home.6.file': '',
                                                                              'silo.home.6.cards': '0'}


def test_a_row_file_a_power_cut_left_empty_or_short_is_written_again(tmp_path, monkeypatch):
    cards = [{'type': 'movie', 'dbid': str(n), 'label': 'Film %d' % n} for n in (1, 2)]
    folder, flushed = str(tmp_path), []
    monkeypatch.setattr(rows_module.fileio.os, 'fsync', flushed.append)
    path = rows_module.file_row_properties(5, cards, 'series', folder)['silo.series.5.file']
    assert flushed and rows_module.is_whole(path)  # on the storage before anything names it
    with open(path, 'rb') as handle:
        whole = handle.read()
    for left in (b'', whole[:40]):
        with open(path, 'wb') as handle:
            handle.write(left)
        assert not rows_module.is_whole(path)
        assert rows_module.file_row_properties(5, cards, 'series', folder)['silo.series.5.file'] == path
        with open(path, 'rb') as handle:
            assert handle.read() == whole
    # A whole one stays as it is: a list may be reading it.
    os.utime(path, (1, 1))
    rows_module.file_row_properties(5, cards, 'series', folder)
    assert os.path.getmtime(path) == 1 and os.listdir(folder) == [os.path.basename(path)]


def test_an_info_pages_list_waits_for_no_flush_and_is_checked_each_time(tmp_path, monkeypatch):
    flushed = []
    monkeypatch.setattr(rows_module.fileio.os, 'fsync', flushed.append)
    cast = rows_module.cast_entries([{'name': 'Al Pacino', 'role': 'Vincent', 'order': 0}])
    path = rows_module.info_list_path(str(tmp_path), 'cast', cast)
    open(path, 'wb').close()
    assert rows_module.info_list_path(str(tmp_path), 'cast', cast) == path and rows_module.is_whole(path)
    assert not flushed


def test_rows_as_last_published_leave_out_a_file_that_is_missing_or_empty(tmp_path):
    cards = [{'type': 'movie', 'dbid': str(n), 'label': 'Film %d' % n} for n in (1, 2)]
    folder, props = str(tmp_path), {'silo.series.1.cards': '9', 'silo.series.8.file': '', 'silo.series.8.cards': '0'}
    for row in (5, 6, 7):
        props.update(rows_module.file_row_properties(row, cards[::1 if row == 5 else -1] + cards[:row - 5],
                                                     'series', folder))
    assert rows_module.without_broken_files(props) == props
    open(props['silo.series.5.file'], 'wb').close()
    os.remove(props['silo.series.6.file'])
    assert rows_module.without_broken_files(props) == dict(
        props, **{'silo.series.5.file': '', 'silo.series.5.cards': '0',
                  'silo.series.6.file': '', 'silo.series.6.cards': '0'})


def test_an_info_pages_cast_and_videos_are_playlists_and_an_empty_row_the_empty_folder(tmp_path):
    folder = str(tmp_path)
    os.makedirs(os.path.join(folder, rows_module.EMPTY))
    cast = rows_module.cast_entries([{'name': 'Val Kilmer', 'role': 'Chris', 'order': 2, 'thumbnail': 'image://v/'},
                                     {'name': 'Al Pacino', 'role': 'Vincent', 'order': 0}])
    videos = rows_module.video_entries([{'name': 'Trailer', 'key': 'abc', 'thumb': 'http://y/t.jpg'}])
    path = rows_module.info_list_path(folder, 'cast', cast)
    with open(path, encoding='utf-8') as handle:
        assert handle.read().splitlines() == [
            '#EXTM3U',
            '#EXTINF:-1,Al Pacino', '#KODIPROP:silo.role=Vincent',
            'plugin://plugin.video.kodiconnectforsilo/?mode=person&name=Al%20Pacino',
            '#EXTINF:-1,Val Kilmer', '#KODIPROP:silo.role=Chris', '#KODIPROP:silo.thumb=image://v/',
            'plugin://plugin.video.kodiconnectforsilo/?mode=person&name=Val%20Kilmer']
    with open(rows_module.info_list_path(folder, 'videos', videos), encoding='utf-8') as handle:
        # One video: a hidden item after it, or Kodi takes the file for a stream's link.
        assert handle.read().splitlines()[-4:] == [
            'plugin://plugin.video.kodiconnectforsilo/?mode=videos&key=abc',
            '#EXTINF:-1,', '#KODIPROP:node.visible=false', 'plugin://plugin.video.kodiconnectforsilo/']
    # No items: the empty folder, never an empty path that leaves the last page's.
    assert rows_module.info_list_path(folder, 'videos', []) == os.path.join(folder, rows_module.EMPTY) + os.sep
    old = os.path.getmtime(path) + rows_module.INFO_FILES_FOR + 1
    rows_module.prune_info_files(folder, now=old)
    assert sorted(os.listdir(folder)) == [rows_module.EMPTY]


def test_the_info_pages_extras_bring_its_videos_from_the_same_lookup():
    from resources.lib.silokodi import commands, service as service_module
    looked_up = []

    class Client(object):
        def item(self, content_id):
            looked_up.append(content_id)
            return {'content_id': 'show-1', 'type': 'episode',
                    'videos': [{'site': 'youtube', 'site_key': 'abc', 'name': 'Trailer'}]}
    service = service_module.Service.__new__(service_module.Service)
    service.client = Client()
    service.offer_theme = lambda item: None
    service.also_in = lambda content_id: []
    answer = commands.page_answer(service, 'show-1')
    assert [video['key'] for video in answer['videos']] == ['abc'] and looked_up == ['show-1']


def test_main_rating_follows_the_skins_switches(syncer, open_kodi, kodi_db_path, query):
    """Hide IMDb's ratings in Skyline and Kodi's main rating (Browse's Rating
    sort, More Like This) becomes TMDB's, for titles there and new ones."""
    import sqlite3
    assert syncer.sync() is True
    heat, imdb = query("SELECT idMovie, c05 FROM movie WHERE c00 = 'Heat'")[0]
    connection = sqlite3.connect(kodi_db_path)
    tmdb = connection.execute("INSERT INTO rating(media_id, media_type, rating_type, rating, votes) "
                              "VALUES (?, 'movie', 'themoviedb', 7.9, 0)", (heat,)).lastrowid
    connection.commit()
    connection.close()
    main = lambda title: int(query('SELECT c05 FROM movie WHERE c00 = ?', (title,))[0][0])  # noqa: E731
    thief = main('Thief')
    with open_kodi() as video:
        video.set_default_ratings(('themoviedb', 'rottentomatoes', 'imdb'))
    assert main('Heat') == tmdb
    assert main('Thief') == thief  # IMDb's only: it keeps it
    with open_kodi() as video:
        video.set_default_ratings(mapping.RATING_ORDER)
    assert main('Heat') == int(imdb)
    # As titles sync, in the order the service last set.
    assert mapping.ratings({'rating_imdb': 8.7, 'rating_tmdb': 8, 'rating_rt_critic': 91},
                           ('themoviedb', 'rottentomatoes', 'imdb')) \
        == [('themoviedb', 8.0, 0), ('rottentomatoes', 9.1, 0), ('imdb', 8.7, 0)]


def test_an_info_pages_also_in_row_is_poster_cards_that_open_their_collection(tmp_path):
    folder = str(tmp_path)
    entries = rows_module.also_in_entries([{'id': 'c1', 'title': 'Marvel', 'count': 30, 'poster': 'http://s/p.jpg',
                                            'library': '2'}])
    with open(rows_module.info_list_path(folder, 'also', entries), encoding='utf-8') as handle:
        lines = handle.read().splitlines()
    opens = ('plugin://plugin.video.kodiconnectforsilo/?mode=widget&section=collection&library=2&collection=c1'
             '&title=Marvel')
    assert lines[1:8] == ['#EXTINF:-1,Marvel', '#KODIPROP:home.type=collection', '#KODIPROP:home.card.title=Marvel',
                          '#KODIPROP:home.art.poster=http://s/p.jpg', '#KODIPROP:home.card.sub=30 titles',
                          '#KODIPROP:silo.open=' + opens, opens]


def test_collection_playlists(syncer, silo, tmp_path, query, monkeypatch):
    from xml.etree import ElementTree
    from resources.lib.silokodi import kodi
    monkeypatch.setattr(kodi, 'video_playlists', lambda: str(tmp_path))
    cards = [{'id': 1, 'title': 'A & B', 'item_count': 2}, {'id': 2, 'title': 'Crime', 'item_count': 1}]
    listed = []
    monkeypatch.setattr(kodi.xbmcvfs, 'listdir', lambda folder: listed.append(len(list(tmp_path.glob('*.xsp')))))
    silo.get = lambda path: {'collections': cards}  # both libraries'
    silo.pages = lambda path: [{'content_id': 'movie-1'}, {'content_id': 'series-1'}][:2 if '/1/items' in path else 1]
    syncer.sync_collections = True
    syncer.sync()
    tags = "SELECT name, media_type FROM tag JOIN tag_link USING(tag_id) WHERE name LIKE 'Silo • %' ORDER BY 1,2"
    assert query(tags) == [('Silo • A & B', 'movie'), ('Silo • A & B', 'tvshow'), ('Silo • Crime', 'movie')]
    assert sorted(ElementTree.parse(path).findtext('rule/value') for path in tmp_path.glob('*.xsp')) == [
        name for name, kind in query(tags)]
    assert listed == [3, 3]  # by Kodi, once written
    cards.pop()
    cards[0]['title'] = 'New'
    syncer.sync()
    assert len(list(tmp_path.glob('*.xsp'))) == 2
    assert {name for name, kind in query(tags)} == {'Silo • New'}
    syncer.sync_collections = False
    syncer.sync()
    assert not query(tags) and not list(tmp_path.glob('*.xsp'))


TAGS = 'SELECT c00, name FROM tag JOIN tag_link USING (tag_id) JOIN movie ON idMovie = media_id ' \
    "WHERE media_type = 'movie' ORDER BY 1, 2"


@pytest.fixture
def collected(syncer, silo, tmp_path, monkeypatch):
    """Two synced collections, Crime and Heists, both of movie-1; .broken: paths Silo fails on."""
    from resources.lib.silokodi import kodi
    monkeypatch.setattr(kodi, 'video_playlists', lambda: str(tmp_path / 'playlists'))
    silo.broken, silo.members = set(), ['movie-1']

    def answer(path, value):
        if path in silo.broken:
            raise ApiError(404, 'not_found', 'gone')
        return value
    silo.cards = [{'id': 1, 'title': 'Crime', 'item_count': 1}, {'id': 2, 'title': 'Heists', 'item_count': 1}]
    silo.get = lambda path: answer(path, {'collections': silo.cards if path.startswith('/library/1/') else []})
    silo.pages = lambda path: answer(path, [{'content_id': content_id} for content_id in silo.members])
    syncer.sync_collections = True
    syncer.sync()
    return syncer


CRIME, HEISTS = 'Silo • Crime', 'Silo • Heists'


def test_a_renamed_librarys_old_tag_goes_and_a_rewritten_film_keeps_its_collections(collected, silo, query):
    silo.libraries_list[0]['name'] = 'Films'
    collected.db.forget_fingerprints()
    collected.sync_collections = False
    collected.db.set_meta('collection_playlists', None)  # no collection sync: the films' own writes only
    collected.sync()
    assert query(TAGS) == [('Heat', 'Films'), ('Heat', CRIME), ('Heat', HEISTS), ('Thief', 'Films')]


def test_a_library_named_like_a_collection_tag_syncs(syncer, silo, query):
    silo.libraries_list[0]['name'] = 'Silo • Movies'
    for _ in range(2):
        syncer.db.forget_fingerprints()
        syncer.sync()
        assert query(TAGS) == [('Heat', 'Silo • Movies'), ('Thief', 'Silo • Movies')]


def test_a_season_row_to_keep_is_not_removed(syncer, open_kodi, query):
    syncer.sync()
    show_id, season_id = query('SELECT idShow, idSeason FROM seasons WHERE season = 1')[0]
    with open_kodi() as kodi:
        kodi.remove_show_season(show_id, 1, keep={season_id})
    assert query('SELECT idSeason FROM seasons WHERE season = 1') == [(season_id,)]


def test_a_household_profile_removes_no_collection(collected, silo, query, tmp_path):
    before = query(TAGS)

    def refused():
        raise ApiError(403, 'forbidden', 'primary profile only')
    silo.libraries = refused
    everything, silo.user_libraries = silo.user_libraries, lambda: []
    collected.sync()
    assert query(TAGS) == before and len(list((tmp_path / 'playlists').glob('*.xsp'))) == 2
    silo.user_libraries, silo.members = everything, ['movie-2']
    collected.sync()
    assert query(TAGS) == sorted(before + [('Thief', CRIME), ('Thief', HEISTS)])
    collected.sync_collections = False
    collected.sync()
    assert query(TAGS) == [('Heat', 'Movies'), ('Thief', 'Movies')]
    assert not list((tmp_path / 'playlists').glob('*.xsp'))


def test_a_collection_silo_fails_on_stays_and_the_others_sync(collected, silo, query, tmp_path):
    silo.members = ['movie-2']
    silo.broken = {'/library/1/collections/1/items'}
    collected.sync()
    after = [('Heat', 'Movies'), ('Heat', CRIME), ('Thief', 'Movies'), ('Thief', HEISTS)]
    assert query(TAGS) == after
    silo.broken = {'/library/2/collections'}  # which may have more of either
    collected.sync()
    after.insert(3, ('Thief', CRIME))
    assert query(TAGS) == after
    silo.broken = {'/library/1/collections'}
    collected.sync()
    assert query(TAGS) == after and len(list((tmp_path / 'playlists').glob('*.xsp'))) == 2
    silo.broken = set()
    collected.sync()
    assert query(TAGS) == [('Heat', 'Movies'), ('Thief', 'Movies'), ('Thief', CRIME), ('Thief', HEISTS)]


def test_failed_read_after_rename(collected, silo, query, tmp_path):
    silo.cards[0]['title'] = 'Noir'
    silo.broken = {'/library/1/collections/1/items'}
    collected.sync()
    assert ('Heat', CRIME) in query(TAGS)
    assert len(list((tmp_path / 'playlists').glob('*.xsp'))) == 2
    silo.broken.clear()
    collected.sync()
    assert ('Heat', CRIME) not in query(TAGS)
    assert ('Heat', 'Silo • Noir') in query(TAGS)


def test_tags_dont_wait_for_playlists_that_fail(collected, silo, query, monkeypatch, tmp_path):
    from resources.lib.silokodi import sync as sync_module
    folder = tmp_path / 'playlists'

    def refuse(path):
        raise PermissionError('read-only')
    with monkeypatch.context() as patch:
        patch.setattr(sync_module.os, 'remove', refuse)
        collected.sync_collections = False
        collected.sync()
    assert query(TAGS) == [('Heat', 'Movies'), ('Thief', 'Movies')] and len(list(folder.glob('*.xsp'))) == 2
    collected.sync()
    assert not list(folder.glob('*.xsp'))
    folder.rmdir()
    folder.write_text('not a folder')
    collected.sync_collections = True
    collected.sync()
    assert ('Heat', CRIME) in query(TAGS)
    folder.unlink()
    collected.sync()
    assert len(list(folder.glob('*.xsp'))) == 2


def test_a_personal_collection_opens_from_the_catalog(syncer, silo):
    from types import SimpleNamespace
    from resources.lib.silokodi import service
    syncer.sync()

    def pages(path, **params):
        if path != '/catalog':
            raise ApiError(404, 'not_found', 'Collection not found')
        assert (params['source'], params['collection_id']) == ('user_collection', 'c1')
        return iter([{'content_id': 'movie-1', 'type': 'movie', 'poster_url': '/p.jpg'}])
    svc = service.Service.__new__(service.Service)
    svc.client, svc.db, svc.port = SimpleNamespace(pages=pages, server_url='http://s'), syncer.db, 1
    assert [item['kodi_id'] for item in svc.collection_items('1', 'c1')] == [syncer.db.get('movie-1')['kodi_id']]
    assert svc.collection_fan('1', 'c1') == (['http://s/p.jpg'], '', '')


def test_disable_after_partial_write(collected, monkeypatch, tmp_path):
    from resources.lib.silokodi import fileio
    collected.sync_collections = False
    collected.sync()
    folder = tmp_path / 'playlists'
    write = fileio.write_atomic

    def fail_second(path, data):
        if list(folder.glob('*.xsp')):
            raise OSError('disk full')
        write(path, data)

    monkeypatch.setattr(fileio, 'write_atomic', fail_second)
    collected.sync_collections = True
    collected.sync()
    assert len(list(folder.glob('*.xsp'))) == 1
    collected.sync_collections = False
    collected.sync()
    assert not list(folder.glob('*.xsp'))


def test_personal_collections_across_three_libraries(syncer, silo, tmp_path, query, monkeypatch):
    from xml.etree import ElementTree
    from resources.lib.silokodi import kodi

    monkeypatch.setattr(kodi, 'video_playlists', lambda: str(tmp_path))
    silo.libraries_list[0]['box_sets_enabled'] = True
    silo.box_sets['86'] = dict(title='Mann', id='86', members=['movie-1', 'movie-2'])
    silo.libraries_list[1]['name'] = 'TV Shows'
    silo.libraries_list.append(dict(id='3', name='Movies (Archive)', type='movies', enabled=True))
    for n in range(3, 51):
        silo.add_movie(movie('movie-%d' % n, 'Film %d' % n))
    films = list(silo.movies)
    silo.add_movie(movie('archive', 'Archived'))
    silo.add_show(series('series-2'), {1: [episode('series-2', 1, 1)]})
    catalog = silo.catalog

    def by_library(library_id, media_type):
        if media_type != 'movie':
            return catalog(library_id, media_type)
        return [item for item in catalog('1', 'movie')
                if (item['content_id'] == 'archive') == (library_id == '3')]

    silo.catalog = by_library
    bfi = 'BFI - 50 films to see by age 15'
    groups = {'a': films + ['archive'], 'b': ['movie-1'], 'c': ['movie-2', 'archive'],
              'd': ['series-1', 'series-2']}
    names = {'a': bfi, 'b': 'Test Family', 'c': 'Test Favorites', 'd': 'Test Family'}
    cards = [dict(id=k, title=names[k], item_count=len(ids), creator_profile_id='1') for k, ids in groups.items()]
    silo.get = lambda path: {'collections': [], 'groups': [{'collections': cards}]}
    calls = []

    def members(path, source, collection_id):
        assert (path, source) == ('/catalog', 'user_collection')
        calls.append(collection_id)
        return [{'content_id': cid} for cid in groups[collection_id]]

    silo.pages = members
    links = """SELECT name, media_type, media_id FROM tag JOIN tag_link USING(tag_id)
               WHERE name LIKE 'Silo • %'"""

    def check_sync():
        calls.clear()
        syncer.sync()
        assert sorted(calls) == sorted(groups)
        favorites = cards[2]['title']
        expected = {('Silo • ' + bfi, 'movie'): films + ['archive'],
                    ('Silo • Test Family', 'movie'): ['movie-1'],
                    ('Silo • ' + favorites, 'movie'): ['movie-2', 'archive'],
                    ('Silo • Test Family', 'tvshow'): ['series-1', 'series-2']}
        assert sorted(query(links)) == sorted((name, kind, syncer.db.get(cid)['kodi_id'])
                                              for (name, kind), ids in expected.items() for cid in ids)
        playlists = []
        for path in tmp_path.glob('*.xsp'):
            root = ElementTree.parse(path).getroot()
            name = root.findtext('name')
            assert root.tag == 'smartplaylist'
            assert root.find('rule').attrib == {'field': 'tag', 'operator': 'is'}
            assert root.findtext('rule/value') == name
            playlists.append((name, root.get('type')))
        assert sorted(playlists) == sorted((name, kind + 's') for name, kind in expected)

    syncer.sync()
    assert not calls and not query(links) and not list(tmp_path.glob('*.xsp'))
    syncer.sync_collections = True
    check_sync()
    cards[2]['title'] = 'Test Favorites & Friends'
    check_sync()
    syncer.sync_collections = False
    syncer.sync()
    assert not query(links) and not list(tmp_path.glob('*.xsp'))
    syncer.sync_collections = True
    check_sync()
    assert query("SELECT c00 FROM movie JOIN sets USING(idSet) WHERE strSet = 'Mann' ORDER BY c00") == [
        ('Heat',), ('Thief',)]
    assert query("SELECT strFilename FROM files JOIN movie USING(idFile) WHERE c00 = 'Heat'") == [
        (mapping.MOVIES_PATH + '?mode=play&id=movie-1&type=movie',)]


def test_cleanup_preserves_edited_and_unrelated_playlists(collected, tmp_path, query):
    folder = tmp_path / 'playlists'
    edited = next(folder.glob('*.xsp'))
    personal = folder / 'personal.xsp'
    custom = b'<smartplaylist type="movies"><name>My films</name></smartplaylist>'
    edited.write_bytes(custom)
    personal.write_bytes(custom)
    collected.sync()
    assert edited.read_bytes() == custom
    collected.sync_collections = False
    collected.sync()
    assert {p: p.read_bytes() for p in folder.glob('*.xsp')} == {edited: custom, personal: custom}
    assert query(TAGS) == [('Heat', 'Movies'), ('Thief', 'Movies')]
