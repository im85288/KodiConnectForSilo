# -*- coding: utf-8 -*-
"""The sync review's fixes: season bookkeeping, Kodi ids taken by other
titles, realtime events, fingerprints, the details cache, box sets."""
import pytest

from resources.lib.silokodi import sync as sync_module
from resources.lib.silokodi.sync import Syncer
from resources.lib.silokodi.syncdb import SyncDB

from silo_fakes import FakeSilo, episode, season, series

PORT = 57578


@pytest.fixture
def silo():
    fake = FakeSilo()
    fake.add_show(series('series-1', 'Severance'), {1: [episode('series-1', 1, 1)],
                                                     2: [episode('series-1', 2, 1)]})
    return fake


@pytest.fixture
def syncer(silo, open_kodi, tmp_path):
    return Syncer(silo, SyncDB(str(tmp_path)), open_kodi, PORT)


def listed(query, title='Severance'):
    """(season, episode) of a show's episodes as Kodi lists them: its episode
    view only has an episode whose season row is there, and the show's."""
    return query('SELECT e.c12, e.c13 FROM episode e JOIN tvshow t ON t.idShow = e.idShow '
                 'JOIN seasons s ON s.idSeason = e.idSeason AND s.idShow = e.idShow AND s.season = e.c12 '
                 'WHERE t.c00 = ? ORDER BY 1, 2', (title,))


def season_records(syncer, series_id='series-1'):
    return sorted((row['content_id'], row['season_number'], row['kodi_id'])
                  for row in syncer.db.children(series_id, 'season'))


def add_andor(silo):
    silo.add_show(series('series-2', 'Andor', tvdb_id='393189'), {1: [episode('series-2', 1, 1)]})


# ----- the service stopping -----

def test_a_scan_of_silos_cards_stops_part_way_once_the_service_is_stopping():
    # A big library's scan ran on for seconds after Kodi asked the service to
    # stop (its first check came with the first batch): the database was then
    # closed under it, and the sync "crashed".
    stopping, read, waited = [], [], []

    def cards():
        for number in range(10000):
            read.append(number)
            if number == 250:
                stopping.append(True)  # Kodi asks the service to stop
            yield {'content_id': 'c%d' % number}
    syncer = Syncer(None, None, None, PORT, should_stop=lambda: bool(stopping),
                    wait_while_busy=lambda: waited.append(True))
    with pytest.raises(sync_module.Stopped):
        for _ in syncer.scanning(cards()):
            pass
    assert 250 < len(read) <= 251 + sync_module.SCAN_CHECK
    assert waited == []  # a scan doesn't pause for playback part-way through Silo's pages


def test_a_stop_during_the_episode_scan_ends_the_sync_before_it_writes(syncer, silo, query, monkeypatch):
    monkeypatch.setattr(sync_module, 'SCAN_CHECK', 1)
    stopping = []
    catalog = silo.catalog

    def asked(library_id, media_type):
        if media_type == 'episode':
            stopping.append(True)  # Kodi asks the service to stop while the shows are scanned
        return catalog(library_id, media_type)
    silo.catalog = asked
    logged = []
    syncer.should_stop, syncer.log = lambda: bool(stopping), logged.append
    with pytest.raises(sync_module.Stopped):
        syncer.sync()
    # Stopped in the scan: it never finished (its count of the library's titles), nothing was written.
    assert not [line for line in logged if line.startswith('Library TV:')]
    assert query('SELECT c00 FROM tvshow') == [] and listed(query) == []
    assert ('season_episodes', 'series-1', 1) not in silo.calls


# ----- seasons -----

def test_a_season_whose_episode_came_first_is_recorded_once_and_keeps_its_row(syncer, silo, query):
    syncer.sync()
    # Season 3 arrives while the show's card is unchanged: its episode is written first.
    silo.seasons_of['series-1'].append(season('series-1', 3))
    silo.episodes_of[('series-1', 3)] = [episode('series-1', 3, 1)]
    syncer.sync()
    assert [r[0] for r in season_records(syncer) if r[1] == 3] == ['season:series-1:3']
    syncer.resync_item('series-1', '2')  # the show's event lists season 3 under Silo's id
    assert [r[0] for r in season_records(syncer) if r[1] == 3] == ['series-1-s3']
    row = query("SELECT idSeason FROM seasons WHERE season = 3")
    # Season 3's files leave Silo for a while (an upgrade); the season stays listed.
    silo.episodes_of[('series-1', 3)] = []
    syncer.sync()
    syncer.resync_item('series-1', '2')
    assert query("SELECT idSeason FROM seasons WHERE season = 3") == row
    silo.episodes_of[('series-1', 3)] = [episode('series-1', 3, 1)]  # the upgrade lands
    syncer.sync()
    assert listed(query) == [('1', '1'), ('2', '1'), ('3', '1')]


def test_a_season_row_is_never_deleted_while_a_kept_record_names_it(syncer, silo, query):
    syncer.sync()
    first = syncer.db.get('series-1-s1')
    # A record of a season Silo no longer lists that names season 1's row (a stale id).
    syncer.db.put(content_id='old-season-5', kind='season', library_id='2', parent_id='series-1',
                  season_number=5, kodi_id=first['kodi_id'])
    syncer.resync_item('series-1', '2')
    assert syncer.db.get('old-season-5') is None
    assert query('SELECT idSeason, season FROM seasons WHERE idSeason = ?', (first['kodi_id'],)) \
        == [(first['kodi_id'], 1)]
    assert listed(query) == [('1', '1'), ('2', '1')]


def test_a_season_no_longer_listed_and_without_episodes_leaves_kodi(syncer, silo, query):
    syncer.sync()
    del silo.seasons_of['series-1'][1]
    silo.episodes_of[('series-1', 2)] = []
    syncer.sync()
    syncer.resync_item('series-1', '2')
    assert query('SELECT season FROM seasons') == [(1,)]
    assert [r[1] for r in season_records(syncer)] == [1]
    assert query("SELECT COUNT(*) FROM art WHERE media_type = 'season' "
                 "AND media_id NOT IN (SELECT idSeason FROM seasons)") == [(0,)]


def test_a_recorded_season_id_another_show_now_has_is_not_taken_over(syncer, silo, query):
    add_andor(silo)
    syncer.sync()
    andor = syncer.db.get('series-2-s1')
    # As after Kodi freed Severance's season 1 row and Andor's season took the id.
    syncer.db.put(**dict(syncer.db.get('series-1-s1'), kodi_id=andor['kodi_id']))
    syncer.resync_item('series-1', '2')
    assert query('SELECT t.c00, s.season FROM seasons s JOIN tvshow t USING (idShow) WHERE s.idSeason = ?',
                 (andor['kodi_id'],)) == [('Andor', 1)]
    assert syncer.db.get('series-1-s1')['kodi_id'] != andor['kodi_id']
    assert listed(query, 'Andor') == [('1', '1')]
    assert listed(query) == [('1', '1'), ('2', '1')]


def test_a_season_row_kodi_lost_comes_back_with_the_next_write(syncer, silo, query, open_kodi):
    syncer.sync()
    with open_kodi() as kodi:
        kodi.cursor.execute('DELETE FROM seasons WHERE season = 2')
    assert listed(query) == [('1', '1')]
    syncer.resync_item('series-1', '2')
    assert listed(query) == [('1', '1'), ('2', '1')]
    assert len(query('SELECT idSeason FROM seasons WHERE season = 2')) == 1


def test_a_show_removed_in_kodi_gets_its_seasons_back_on_a_full_resync(syncer, silo, query, open_kodi):
    syncer.sync()
    with open_kodi() as kodi:  # Kodi's Remove from library: its triggers drop the seasons
        kodi.cursor.execute('DELETE FROM episode')
        kodi.cursor.execute('DELETE FROM tvshow')
    syncer.db.forget_fingerprints()
    syncer.sync()
    assert listed(query) == [('1', '1'), ('2', '1')]
    assert query("SELECT COUNT(*) FROM art WHERE media_type = 'season' "
                 "AND media_id NOT IN (SELECT idSeason FROM seasons)") == [(0,)]


def test_seasons_recorded_twice_are_merged_once_without_touching_kodi(syncer, silo, query):
    syncer.sync()
    first = syncer.db.get('series-1-s1')
    # The state the old bookkeeping left: Kodi's row recorded under both keys.
    syncer.db.put(**dict(first, content_id='season:series-1:1'))
    syncer.db.set_meta(sync_module.SEASONS_REPAIRED, None)
    before = query('SELECT idSeason, idShow, season, name FROM seasons ORDER BY 1')
    silo.calls = []
    syncer.sync()
    assert [r[0] for r in season_records(syncer)] == ['series-1-s1', 'series-1-s2']
    assert syncer.db.get('series-1-s1')['kodi_id'] == first['kodi_id']
    assert query('SELECT idSeason, idShow, season, name FROM seasons ORDER BY 1') == before
    assert [c for c in silo.calls if c[0] != 'catalog'] == []  # nothing to write again
    syncer.db.put(**dict(first, content_id='season:series-1:1'))
    syncer.sync()  # once only
    assert syncer.db.get('season:series-1:1') is not None


def test_episodes_a_lost_season_row_hid_are_put_back_once(syncer, silo, query, open_kodi):
    add_andor(silo)
    syncer.sync()
    with open_kodi() as kodi:  # what the old bookkeeping could do: a season row deleted
        kodi.cursor.execute("DELETE FROM seasons WHERE season = 2")
    syncer.db.set_meta(sync_module.SEASONS_REPAIRED, None)
    assert listed(query) == [('1', '1')]
    silo.calls = []
    syncer.sync()
    assert listed(query) == [('1', '1'), ('2', '1')]
    assert listed(query, 'Andor') == [('1', '1')]
    fetched = [c for c in silo.calls if c[0] in ('item', 'season_episodes')]
    assert ('item', 'series-1') in fetched and not any('series-2' in c for c in fetched)


# ----- Kodi ids another title took -----

def remove_in_kodi(open_kodi, title='Severance'):
    """Kodi's Remove from library: the show and its episodes (its triggers
    take the seasons); its files stay, as Kodi's own removal leaves them."""
    with open_kodi() as kodi:
        kodi.cursor.execute('SELECT idShow FROM tvshow WHERE c00 = ?', (title,))
        show = kodi.cursor.fetchone()[0]
        kodi.cursor.execute('DELETE FROM episode WHERE idShow = ?', (show,))
        kodi.cursor.execute('DELETE FROM tvshow WHERE idShow = ?', (show,))


def shows_of_episodes(query):
    return sorted(query('SELECT t.c00, e.c12, e.c13 FROM episode e JOIN tvshow t USING (idShow)'))


def test_a_full_resync_leaves_alone_the_rows_another_show_took(syncer, silo, query, open_kodi):
    syncer.sync()
    remove_in_kodi(open_kodi)
    add_andor(silo)
    syncer.sync()  # Andor is handed Severance's freed ids
    assert syncer.db.get('series-2')['kodi_id'] == syncer.db.get('series-1')['kodi_id']
    assert syncer.db.get('series-2-s1e1')['kodi_id'] == syncer.db.get('series-1-s1e1')['kodi_id']
    syncer.db.forget_fingerprints()
    syncer.sync()  # a full resync, to get Severance back
    assert shows_of_episodes(query) == [('Andor', '1', '1'), ('Severance', '1', '1'), ('Severance', '2', '1')]
    assert listed(query, 'Andor') == [('1', '1')]
    assert listed(query) == [('1', '1'), ('2', '1')]


def test_a_new_episode_waits_while_its_shows_kodi_row_is_anothers(syncer, silo, query, open_kodi):
    syncer.sync()
    remove_in_kodi(open_kodi)
    add_andor(silo)
    syncer.sync()
    silo.episodes_of[('series-1', 2)].append(episode('series-1', 2, 2))  # its show's card unchanged
    syncer.sync()
    assert shows_of_episodes(query) == [('Andor', '1', '1')]  # not written into Andor
    syncer.sync()  # the show first, then its episodes
    assert listed(query) == [('1', '1'), ('2', '1'), ('2', '2')]
    assert listed(query, 'Andor') == [('1', '1')]


@pytest.fixture
def films(open_kodi, tmp_path):
    from silo_fakes import movie
    fake = FakeSilo()
    fake.add_movie(movie('movie-1', 'Heat'))
    fake.add_movie(movie('movie-2', 'Thief', imdb_id='tt0083190'))
    syncer = Syncer(fake, SyncDB(str(tmp_path)), open_kodi, PORT)
    syncer.sync()
    return fake, syncer


def hand_on_film_row(syncer, open_kodi):
    """Thief's Kodi row deleted in Kodi, and its recorded id now Heat's (as
    when Kodi hands a freed id to the next film)."""
    heat, thief = syncer.db.get('movie-1'), syncer.db.get('movie-2')
    with open_kodi() as kodi:
        kodi.cursor.execute('DELETE FROM movie WHERE idMovie = ?', (thief['kodi_id'],))
    syncer.db.put(**dict(thief, kodi_id=heat['kodi_id']))
    return heat, thief


def test_an_event_for_a_film_whose_kodi_id_another_has_gives_it_a_row_of_its_own(films, open_kodi, query):
    silo, syncer = films
    heat, thief = hand_on_film_row(syncer, open_kodi)
    syncer.resync_item('movie-2', '1')
    assert sorted(query('SELECT c00 FROM movie')) == [('Heat',), ('Thief',)]
    assert query('SELECT c00 FROM movie WHERE idMovie = ?', (heat['kodi_id'],)) == [('Heat',)]
    assert syncer.db.get('movie-2')['kodi_id'] != heat['kodi_id']


def test_removing_a_film_leaves_the_row_another_film_took(films, open_kodi, query):
    silo, syncer = films
    heat, thief = hand_on_film_row(syncer, open_kodi)
    del silo.movies['movie-2']
    syncer.resync_item('movie-2', '1')  # Silo answers 404: removed
    assert query('SELECT c00 FROM movie') == [('Heat',)]
    assert query('SELECT COUNT(*) FROM files WHERE idFile = ?', (heat['kodi_file_id'],)) == [(1,)]
    assert query('SELECT COUNT(*) FROM files WHERE idFile = ?', (thief['kodi_file_id'],)) == [(0,)]


def test_removing_an_episode_leaves_the_row_another_episode_took(syncer, silo, query, open_kodi):
    syncer.sync()
    first, second = syncer.db.get('series-1-s1e1'), syncer.db.get('series-1-s2e1')
    with open_kodi() as kodi:
        kodi.cursor.execute('DELETE FROM episode WHERE idEpisode = ?', (second['kodi_id'],))
    syncer.db.put(**dict(second, kodi_id=first['kodi_id']))
    syncer.remove_item('series-1-s2e1')
    assert listed(query) == [('1', '1')]


def test_removing_a_show_leaves_the_rows_another_show_took(syncer, silo, query, open_kodi):
    syncer.sync()
    remove_in_kodi(open_kodi)
    add_andor(silo)
    syncer.sync()  # Andor is handed Severance's freed ids
    syncer.remove_item('series-1')
    assert listed(query, 'Andor') == [('1', '1')]
    assert query('SELECT c00 FROM tvshow') == [('Andor',)]
    assert syncer.db.children('series-1') == [] and syncer.db.get('series-1') is None


# ----- realtime events: excluded libraries, household profiles -----

def film_syncer(open_kodi, tmp_path):
    from silo_fakes import movie
    fake = FakeSilo()
    fake.add_movie(movie('movie-1', 'Heat'))
    return fake, Syncer(fake, SyncDB(str(tmp_path)), open_kodi, PORT)


def test_an_event_for_a_film_of_an_excluded_library_writes_nothing(open_kodi, tmp_path, query):
    silo, syncer = film_syncer(open_kodi, tmp_path)
    syncer.sync(excluded=('1',))
    syncer.resync_item('movie-1', '1', excluded=['1'])
    assert query('SELECT COUNT(*) FROM movie') == [(0,)]
    assert syncer.library_by_id('1', ['1']) is None
    silo.libraries_list[0]['enabled'] = False  # nor of a library turned off in Silo
    syncer.resync_item('movie-1', '1')
    assert query('SELECT COUNT(*) FROM movie') == [(0,)]


def test_an_event_on_a_household_profile_finds_its_library_in_its_own_list(open_kodi, tmp_path, query):
    from resources.lib.silokodi.api import ApiError
    silo, syncer = film_syncer(open_kodi, tmp_path)

    def refused():
        raise ApiError(403, 'permission_denied', "Admin access requires the account's primary profile")
    silo.libraries = refused
    syncer.resync_item('movie-1', '1')  # before any sync has found out
    assert query('SELECT c00 FROM movie') == [('Heat',)]
    assert syncer.household is True
    assert syncer.library_by_id('1')['name'] == 'Movies'


def test_the_services_event_tasks_leave_excluded_libraries_out(open_kodi, tmp_path, query):
    import queue
    from resources.lib.silokodi import service as service_module
    silo, syncer = film_syncer(open_kodi, tmp_path)
    service = service_module.Service.__new__(service_module.Service)
    excluded = ['1']
    service.__dict__.update(store=type('Store', (), {'signed_in': True})(), syncer=syncer, deferred=[],
                            tasks=queue.PriorityQueue(), playing=lambda: False, excluded=lambda: excluded)
    service.do(('item', 'movie-1', '1'))
    service.do(('library', '1'))
    assert query('SELECT COUNT(*) FROM movie') == [(0,)]
    excluded[:] = []
    service.do(('library', '1'))
    assert query('SELECT c00 FROM movie') == [('Heat',)]


# ----- fingerprints -----

def test_an_events_write_keeps_the_fingerprint_so_the_next_sync_fetches_nothing(syncer, silo):
    from silo_fakes import movie
    silo.add_movie(movie('movie-1', 'Heat'))
    syncer.sync()
    stored = dict((row['content_id'], row['fingerprint']) for kind in ('movie', 'tvshow', 'episode')
                  for row in syncer.db.items(kind))
    syncer.resync_item('movie-1', '1')
    syncer.resync_item('series-1-s1e1', '2')  # an episode's event writes its season
    syncer.resync_item('series-1', '2')  # a show's writes it, its seasons and every episode
    assert dict((row['content_id'], row['fingerprint']) for kind in ('movie', 'tvshow', 'episode')
                for row in syncer.db.items(kind)) == stored
    silo.calls = []
    syncer.sync()
    assert [c for c in silo.calls if c[0] != 'catalog'] == []


def test_a_title_first_written_by_an_event_is_written_by_the_next_sync(syncer, silo, query):
    from silo_fakes import movie
    syncer.sync()
    silo.add_movie(movie('movie-1', 'Heat'))
    syncer.resync_item('movie-1', '1')  # no card yet: nothing to compare with
    assert syncer.db.get('movie-1')['fingerprint'] is None
    silo.calls = []
    syncer.sync()
    assert ('item', 'movie-1') in silo.calls
    assert syncer.db.get('movie-1')['fingerprint'] is not None


# ----- the service's details cache -----

def counting_cache(episodes_show=None):
    from resources.lib.silokodi.library import DetailsCache
    calls = []

    def fetch(kind, kodi_id, shows):
        calls.append((kind, kodi_id))
        details = {'title': '%s %d' % (kind, kodi_id)}
        if kind == 'episode' and episodes_show is not None:
            details['tvshowid'] = episodes_show
        return details, None
    return DetailsCache(fetch), calls


def test_an_uncached_episode_with_its_show_named_forgets_only_that_show():
    cache, calls = counting_cache()
    for key in (('tvshow', 9), ('tvshow', 10), ('movie', 3)):
        cache.get(*key)
    cache.forget('episode', 1, 9)
    for key in (('tvshow', 9), ('tvshow', 10), ('movie', 3)):
        cache.get(*key)
    assert calls[3:] == [('tvshow', 9)]


def test_forgetting_what_isnt_cached_leaves_the_cache_unchanged_and_clean():
    cache, calls = counting_cache()
    cache.get('tvshow', 9)
    cache.get('movie', 3)
    cache.dirty = False
    cache.forget('movie', 4)
    cache.forget('episode', 5, 10)  # its show isn't cached either
    assert cache.dirty is False and cache.cached('tvshow', 9) and cache.cached('movie', 3)
    cache.forget('movie', 3)
    assert cache.dirty is True and cache.cached('tvshow', 9)  # a film's change leaves the shows


def test_an_episode_that_moved_show_forgets_both_shows():
    cache, calls = counting_cache(episodes_show=9)
    for key in (('episode', 1), ('tvshow', 9), ('tvshow', 10), ('tvshow', 11)):
        cache.get(*key)
    cache.forget('episode', 1, 10)
    assert [cache.cached('tvshow', i) for i in (9, 10, 11)] == [False, False, True]


def test_the_titles_a_sync_touched_name_each_episodes_show(syncer, silo, query):
    syncer.sync()
    show = syncer.db.get('series-1')['kodi_id']
    first = syncer.db.get('series-1-s1e1')['kodi_id']
    assert ('episode', first, show) in syncer.touched
    syncer.touched = set()
    silo.episodes_of[('series-1', 1)][0]['user_state'] = {'played': True}  # a watch state only
    syncer.sync()
    assert syncer.touched == {('episode', first, show)}
    assert syncer.db.show_of(first) == show and syncer.db.show_of(999) is None
    syncer.touched = set()
    silo.history_entries = [{'watch': {'watched_at': '2026-12-18T10:00:00Z', 'media_item_id': 'series-1-s1e1'}}]
    syncer.sync_history()
    assert syncer.touched == {('episode', first, show)}


def test_kodis_update_of_an_episode_forgets_only_its_show(syncer, silo):
    import json
    from resources.lib.silokodi import service as service_module
    syncer.sync()
    show = syncer.db.get('series-1')['kodi_id']
    first = syncer.db.get('series-1-s1e1')['kodi_id']
    cache, calls = counting_cache()
    for key in (('tvshow', show), ('tvshow', show + 100)):
        cache.get(*key)
    owner = type('Service', (), {})()
    owner.__dict__.update(details=cache, db=syncer.db, native_counts={}, home_cards_soon=lambda: None,
                          kodi_updated=lambda update: None)
    monitor = service_module.Monitor.__new__(service_module.Monitor)
    monitor.service = owner
    monitor.onNotification('xbmc', 'VideoLibrary.OnUpdate', json.dumps({'item': {'type': 'episode', 'id': first}}))
    assert not cache.cached('tvshow', show) and cache.cached('tvshow', show + 100)


# ----- hero extras -----

def test_hero_details_keep_a_titles_first_three_cast_names_by_order(open_kodi, tmp_path, query):
    from silo_fakes import movie
    fake = FakeSilo()
    cast = [{'name': name, 'character': '', 'order': order}
            for name, order in (('Eve', 4), ('Bob', 1), ('Dan', 3), ('Ann', 0), ('Cid', 2))]
    fake.add_movie(movie('movie-1', 'Heat', cast=cast))
    syncer = Syncer(fake, SyncDB(str(tmp_path)), open_kodi, PORT)
    syncer.sync()
    with open_kodi() as kodi:
        (details,) = kodi.hero_details('movie').values()
    assert [person['name'] for person in details['cast']] == ['Ann', 'Bob', 'Cid']
    assert query("SELECT url FROM art WHERE media_type = 'movie' AND type = 'silocast'") == [('Ann, Bob, Cid',)]


# ----- titles gone from Silo -----

def test_finding_titles_gone_reads_ids_not_whole_records(syncer, silo, query):
    from silo_fakes import movie
    silo.add_movie(movie('movie-1', 'Heat'))
    silo.add_movie(movie('movie-2', 'Thief', imdb_id='tt0083190'))
    syncer.sync()
    read = []
    items = syncer.db.items
    syncer.db.items = lambda kind, library_id=None: read.append((kind, library_id)) or items(kind, library_id)
    del silo.movies['movie-2']
    silo.episodes_of[('series-1', 2)] = []
    syncer.sync()
    assert ('episode', '2') not in read  # no episode's whole record, just their ids
    assert query('SELECT c00 FROM movie') == [('Heat',)]
    assert listed(query) == [('1', '1')]
    assert syncer.db.content_ids('episode', '2') == ['series-1-s1e1']


# ----- box sets -----

MEMBER = "SELECT m.c00 FROM movie m JOIN tag_link l ON l.media_id = m.idMovie AND l.media_type = 'movie' " \
         "JOIN tag t USING (tag_id) WHERE t.name = 'Silo box set member' ORDER BY m.c00"


@pytest.fixture
def boxed(open_kodi, tmp_path):
    from silo_fakes import movie
    fake = FakeSilo()
    fake.libraries_list[0]['box_sets_enabled'] = True
    for number, title in enumerate(('zebra', 'Élan', 'Aliens', 'alien', 'Zed', 'Heat'), 1):
        fake.add_movie(movie('movie-%d' % number, title, imdb_id='tt%07d' % number, tmdb_id=str(number)))
    fake.box_sets['86'] = {'id': '86', 'title': 'Set', 'overview': 'Films.', 'members': ['movie-%d' % n
                                                                                         for n in range(1, 6)]}
    syncer = Syncer(fake, SyncDB(str(tmp_path)), open_kodi, PORT)
    syncer.sync()
    return fake, syncer


def traced(syncer):
    """The SQL statements Kodi's database runs, from now on."""
    statements = []
    opener = syncer.open_kodi

    from contextlib import contextmanager

    @contextmanager
    def tracing():
        with opener() as kodi:
            kodi.cursor.connection.set_trace_callback(statements.append)
            yield kodi
    syncer.open_kodi = tracing
    return statements


def test_box_sets_tag_all_but_the_first_by_title_as_kodis_nocase_order_does(boxed, query):
    silo, syncer = boxed
    (set_id,) = query('SELECT idSet FROM sets')[0]
    first = query("SELECT c00 FROM movie WHERE idSet = ? "
                  "ORDER BY COALESCE(NULLIF(c10, ''), c00) COLLATE NOCASE, idMovie LIMIT 1", (set_id,))
    assert first == [('alien',)]
    assert query(MEMBER) == [('Aliens',), ('Zed',), ('zebra',), ('Élan',)]


def test_a_steady_box_set_pass_reads_the_films_once_and_writes_nothing(boxed, query):
    silo, syncer = boxed
    statements = traced(syncer)
    syncer.sync_box_sets(silo.libraries()[0])
    scans = [sql for sql in statements if 'FROM movie' in sql and 'idMovie = ' not in sql]
    assert len(scans) == 1
    assert not [sql for sql in statements if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))]


def test_a_film_whose_new_title_makes_it_first_takes_the_sets_place(boxed, query):
    silo, syncer = boxed
    silo.movies['movie-6']['title'] = silo.movies['movie-6']['sort_title'] = 'Heat'
    silo.box_sets['86']['members'] = ['movie-1', 'movie-6']
    syncer.db.set_meta('box_set_movies', {})  # ask about every film again
    syncer.sync()
    assert query(MEMBER) == [('zebra',)]
    silo.movies['movie-1']['title'] = silo.movies['movie-1']['sort_title'] = 'Abba'
    syncer.resync_item('movie-1', '1')  # a realtime event renames the set's last film
    assert query(MEMBER) == [('Heat',)]
    syncer.resync_item('movie-6', '1')  # a rewrite that changes no title keeps the tag
    assert query(MEMBER) == [('Heat',)]


def test_a_set_deleted_in_kodi_comes_back_with_its_films_and_art(boxed, query, open_kodi):
    silo, syncer = boxed
    with open_kodi() as kodi:  # its trigger takes the set's art
        kodi.cursor.execute('DELETE FROM sets')
    syncer.sync()
    (set_id, name), = query('SELECT idSet, strSet FROM sets')
    assert name == 'Set'
    assert query('SELECT COUNT(*) FROM movie WHERE idSet = ?', (set_id,)) == [(5,)]
    assert dict(query("SELECT type, url FROM art WHERE media_type = 'set'"))['silooverview'] == 'Films.'
    assert len(query(MEMBER)) == 4


# ----- SyncDB batches and other threads -----

def test_other_threads_writes_outlive_a_sync_batch_that_fails(tmp_path):
    import sqlite3
    import threading
    db = SyncDB(str(tmp_path))
    db.set_art('row:1', {'thumb': 'old'})

    def service():  # the service saving Home's cards, the relay a fresh picture address
        db.set_meta('home_cards', {'silo.home.1.title': 'Up next'})
        db.set_art('row:1', {'thumb': 'new'})
    with pytest.raises(RuntimeError):
        with db.batch():
            db.put(content_id='movie-1', kind='movie')
            worker = threading.Thread(target=service)
            worker.start()
            worker.join()
            raise RuntimeError('the sync failed part way')
    assert db.get('movie-1') is None  # the batch's own writes are undone
    other = sqlite3.connect(db.path)  # the others are back, and committed
    assert other.execute("SELECT COUNT(*) FROM meta WHERE key = 'home_cards'").fetchone() == (1,)
    assert other.execute("SELECT url FROM art WHERE content_id = 'row:1'").fetchall() == [('new',)]
    with db.batch():  # a batch that succeeds commits them with it, once
        worker = threading.Thread(target=lambda: db.set_meta('layout', {'a': 1}))
        worker.start()
        worker.join()
    assert db.meta('layout') == {'a': 1} and db._others == []


# ----- library details in one call -----

def test_details_of_reads_extra_fields_in_the_same_call(monkeypatch):
    from resources.lib.silokodi import library
    calls = []

    def jsonrpc(method, **params):
        calls.append((method, params.get('properties')))
        answer = {'title': 'Heat', 'writer': ['Michael Mann'], 'country': ['US'], 'tvshowid': 9}
        return {'moviedetails': answer, 'episodedetails': answer, 'tvshowdetails': {'mpaa': 'R'}}
    monkeypatch.setattr(library.kodi, 'jsonrpc', jsonrpc)
    details, _ = library.details_of('movie', 3, extra=['writer', 'country', 'title'])
    assert details['writer'] == ['Michael Mann'] and details['country'] == ['US']
    assert calls == [('VideoLibrary.GetMovieDetails', library.MOVIE_FIELDS + ['writer', 'country'])]
    calls[:] = []
    details, show = library.details_of('episode', 4, extra=['writer'])
    assert [c[1] for c in calls] == [library.EPISODE_FIELDS + ['writer'], ['mpaa', 'genre', 'ratings']]
    assert show == {'mpaa': 'R'}
    calls[:] = []
    library.details_of('movie', 3)  # as before by default
    assert calls == [('VideoLibrary.GetMovieDetails', library.MOVIE_FIELDS)]
