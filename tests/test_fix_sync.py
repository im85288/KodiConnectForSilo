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
