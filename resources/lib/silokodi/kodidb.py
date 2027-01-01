# -*- coding: utf-8 -*-
"""Writes Silo items straight into Kodi's video database (MyVideosNNN.db).

Adapted from PlexKodiConnect's kodi_db/video.py. Kodi's JSON-RPC cannot add
library items, so like PKC this writes the SQLite tables Kodi reads; Kodi's
own triggers remove an item's genre, cast, art, rating and id links when its
movie, tvshow or episode row is deleted.
"""
import glob
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from . import mapping

ROOT_PATHS = ((mapping.MOVIES_PATH, 'movies'), (mapping.SHOWS_PATH, 'tvshows'))


def find_video_db(folder):
    """Newest MyVideosNNN.db in Kodi's database folder."""
    best, best_version = None, -1
    for path in glob.glob(os.path.join(folder, 'MyVideos*.db')):
        match = re.search(r'MyVideos(\d+)\.db$', path)
        if match and int(match.group(1)) > best_version:
            best, best_version = path, int(match.group(1))
    return best, best_version


def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


# An episode's season, number, times watched, last watched and seconds in where
# it was stopped, as shuffle.next_episode reads them.
WATCHED_SQL = ("CAST(episode.c12 AS INTEGER), CAST(episode.c13 AS INTEGER), COALESCE(files.playCount, 0), "
               "COALESCE(files.lastPlayed, ''), COALESCE((SELECT MAX(timeInSeconds) FROM bookmark "
               "WHERE bookmark.idFile = files.idFile AND bookmark.type = 1), 0)")


def watched_state(row):
    """A row of WATCHED_SQL as Kodi's JSON-RPC would give the episode."""
    season, number, playcount, last_played, position = row
    return {'season': season, 'episode': number, 'playcount': playcount, 'lastplayed': last_played,
            'resume': {'position': position}}


def show_episodes(path, show_id):
    """A show's episodes as watched_state has them: read only. A long show's
    take Kodi's JSON-RPC over a tenth of a second, and its page is waiting."""
    connection = sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=1)
    try:
        return [watched_state(row) for row in connection.execute(
            'SELECT ' + WATCHED_SQL + ' FROM episode JOIN files ON files.idFile = episode.idFile '
            'WHERE episode.idShow = ?', (int(show_id),))]
    finally:
        connection.close()


def episode_pictures(path, show_id=None):
    """[(show's id, season, episode, times watched, last watched, seconds in,
    its picture's address)] of every episode with a picture, or of one show's:
    read only."""
    connection = sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=10)
    try:
        return connection.execute(
            'SELECT episode.idShow, ' + WATCHED_SQL + ', art.url '
            'FROM episode JOIN files ON files.idFile = episode.idFile '
            "JOIN art ON art.media_id = episode.idEpisode AND art.media_type = 'episode' AND art.type = 'thumb'"
            + (' WHERE episode.idShow = ?' if show_id else ''), (int(show_id),) if show_id else ()).fetchall()
    finally:
        connection.close()


@contextmanager
def open_video_db(path, version):
    """One write transaction against Kodi's video database."""
    connection = sqlite3.connect(path, timeout=60, isolation_level=None)
    try:
        connection.execute('BEGIN IMMEDIATE')
        db = KodiVideoDB(connection.cursor(), version)
        yield db
        connection.execute('COMMIT')
    except BaseException:
        if connection.in_transaction:
            connection.execute('ROLLBACK')
        raise
    finally:
        connection.close()


def _ignore_duplicate(exc):
    # Directly catching sqlite3.IntegrityError crashes some Android builds
    # (PKC issues 1777 and 1796), so inspect the message instead.
    return exc.args and 'UNIQUE constraint failed' in str(exc.args[0])


# The tag on a box set's movies but its first by title: a skin's grid hides
# them, and the first stands for the set there, as in Silo's grouped browse
# (Kodi groups sets only in its own Videos window, not in a skin's lists).
BOX_SET_MEMBER = 'Silo box set member'
# The same for the lists that film may not be in, or not where it belongs:
# sorted by date added, all but the set's newest; and with only unwatched films
# listed, its unwatched ones but the first by title, or but the newest. A film
# watched changes the last two (mark_sets).
BOX_SET_ADDED = 'Silo box set member by date added'
BOX_SET_UNWATCHED = 'Silo box set member unwatched'
BOX_SET_UNWATCHED_ADDED = 'Silo box set member unwatched by date added'
SET_TAGS = (BOX_SET_MEMBER, BOX_SET_ADDED, BOX_SET_UNWATCHED, BOX_SET_UNWATCHED_ADDED)
# What a collection's tag starts with (Syncer.write_collections): "Silo • Holidays".
COLLECTION_TAG = 'Silo • '

# Cast names a title's hero extras show: the first three by order (mapping.skyline_properties' silo.cast).
HERO_CAST = 3

_ASCII_LOWER = dict((code, code + 32) for code in range(ord('A'), ord('Z') + 1))


def _nocase(title):
    """A sort key ordering titles as SQLite's COLLATE NOCASE does (only
    ASCII letters folded), None first."""
    return (title is not None, (title or '').translate(_ASCII_LOWER))


def set_members(films):
    """{tag: movie ids} for one set's films, [(movie id, the title it sorts by,
    date added, watched)]: each of SET_TAGS goes on every film but the one that
    stands for the set in its list."""
    def rest(films, newest=False):
        ordered = sorted(films, key=(lambda f: (f[2] or '', f[0])) if newest else (lambda f: (_nocase(f[1]), f[0])),
                         reverse=newest)
        return set(film[0] for film in ordered[1:])
    unwatched = [film for film in films if not film[3]]
    return {BOX_SET_MEMBER: rest(films), BOX_SET_ADDED: rest(films, True),
            BOX_SET_UNWATCHED: rest(unwatched), BOX_SET_UNWATCHED_ADDED: rest(unwatched, True)}


class KodiVideoDB(object):
    def __init__(self, cursor, version):
        self.cursor = cursor
        self.version = version
        self._has_video_version = None

    # ----- paths and files -----

    def setup_root_paths(self):
        for path, content in ROOT_PATHS:
            if self.get_path(path) is None:
                self.cursor.execute('''
                    INSERT INTO path(strPath, strContent, strScraper, noUpdate, exclude, allAudio)
                    VALUES (?, ?, 'metadata.local', 1, 0, 0)
                ''', (path, content))

    def get_path(self, path):
        self.cursor.execute('SELECT idPath FROM path WHERE strPath = ? LIMIT 1', (path,))
        row = self.cursor.fetchone()
        return row[0] if row else None

    def add_path(self, path, date_added=None, parent_id=None, content=None, scraper=None):
        path_id = self.get_path(path)
        if path_id is None:
            self.cursor.execute('''
                INSERT INTO path(strPath, dateAdded, idParentPath, strContent, strScraper, noUpdate, exclude,
                                 allAudio)
                VALUES (?, ?, ?, ?, ?, 1, 0, 0)
            ''', (path, date_added, parent_id, content, scraper))
            path_id = self.cursor.lastrowid
        return path_id

    def add_file(self, filename, path_id, date_added):
        self.cursor.execute('SELECT idFile FROM files WHERE idPath = ? AND strFilename = ?', (path_id, filename))
        row = self.cursor.fetchone()
        if row:
            if date_added:
                self.cursor.execute('UPDATE files SET dateAdded = ? WHERE idFile = ?', (date_added, row[0]))
            return row[0]
        self.cursor.execute('INSERT INTO files(idPath, strFilename, dateAdded) VALUES (?, ?, ?)',
                            (path_id, filename, date_added or now()))
        return self.cursor.lastrowid

    def remove_file(self, file_id):
        self.cursor.execute('SELECT idPath FROM files WHERE idFile = ?', (file_id,))
        row = self.cursor.fetchone()
        for table in ('files', 'bookmark', 'settings', 'streamdetails', 'stacktimes'):
            self.cursor.execute('DELETE FROM %s WHERE idFile = ?' % table, (file_id,))
        if self.has_video_version:
            self.cursor.execute('DELETE FROM videoversion WHERE idFile = ?', (file_id,))
        if row:
            self.remove_path_if_unused(row[0])

    def remove_path_if_unused(self, path_id):
        self.cursor.execute('SELECT 1 FROM files WHERE idPath = ? LIMIT 1', (path_id,))
        if self.cursor.fetchone():
            return
        self.cursor.execute('SELECT 1 FROM tvshowlinkpath WHERE idPath = ? LIMIT 1', (path_id,))
        if self.cursor.fetchone():
            return
        self.cursor.execute('DELETE FROM path WHERE idPath = ? AND strPath NOT IN (?, ?)',
                            (path_id, mapping.MOVIES_PATH, mapping.SHOWS_PATH))

    # ----- link tables: genres, studios, countries, tags -----

    def _set_links(self, kodi_id, kodi_type, names, link_table, table, key, keep=()):
        """Link a title to exactly these names (of genres, tags...), but
        leave its links to the entries in keep (ids) as they are."""
        wanted = []
        for name in names or []:
            if not name:
                continue
            self.cursor.execute('SELECT %s FROM %s WHERE name = ? COLLATE NOCASE LIMIT 1' % (key, table), (name,))
            row = self.cursor.fetchone()
            if row:
                entry_id = row[0]
            else:
                self.cursor.execute('INSERT INTO %s(name) VALUES (?)' % table, (name,))
                entry_id = self.cursor.lastrowid
            if entry_id not in wanted:
                wanted.append(entry_id)
        self.cursor.execute('SELECT %s FROM %s WHERE media_id = ? AND media_type = ?' % (key, link_table),
                            (kodi_id, kodi_type))
        current = [row[0] for row in self.cursor.fetchall()]
        for entry_id in wanted:
            if entry_id not in current:
                self.cursor.execute('INSERT INTO %s(%s, media_id, media_type) VALUES (?, ?, ?)' % (link_table, key),
                                    (entry_id, kodi_id, kodi_type))
        for entry_id in current:
            if entry_id not in wanted and entry_id not in keep:
                self.cursor.execute('DELETE FROM %s WHERE %s = ? AND media_id = ? AND media_type = ?'
                                    % (link_table, key), (entry_id, kodi_id, kodi_type))
                self.cursor.execute('SELECT 1 FROM %s WHERE %s = ? LIMIT 1' % (link_table, key), (entry_id,))
                if not self.cursor.fetchone():
                    self.cursor.execute('DELETE FROM %s WHERE %s = ?' % (table, key), (entry_id,))

    def set_genres(self, kodi_id, kodi_type, names):
        self._set_links(kodi_id, kodi_type, names, 'genre_link', 'genre', 'genre_id')

    def set_studios(self, kodi_id, kodi_type, names):
        self._set_links(kodi_id, kodi_type, names, 'studio_link', 'studio', 'studio_id')

    def set_countries(self, kodi_id, kodi_type, names):
        self._set_links(kodi_id, kodi_type, names, 'country_link', 'country', 'country_id')

    def set_tags(self, kodi_id, kodi_type, names):
        # A box set's member tags stay: the sets (put_in_sets) decide them. So do
        # the collections' (write_collections).
        self.cursor.execute('SELECT tag_id FROM tag WHERE name IN (?, ?, ?, ?) OR substr(name, 1, ?) = ?',
                            SET_TAGS + (len(COLLECTION_TAG), COLLECTION_TAG))
        self._set_links(kodi_id, kodi_type, names, 'tag_link', 'tag', 'tag_id',
                        keep=[row[0] for row in self.cursor.fetchall()])

    # ----- people -----

    def _actor_id(self, name, thumb=None):
        self.cursor.execute('SELECT actor_id FROM actor WHERE name = ? LIMIT 1', (name,))
        row = self.cursor.fetchone()
        if row:
            actor_id = row[0]
        else:
            self.cursor.execute('INSERT INTO actor(name) VALUES (?)', (name,))
            actor_id = self.cursor.lastrowid
        if thumb:
            self.set_art(actor_id, 'actor', {'thumb': thumb})
        return actor_id

    def set_people(self, kodi_id, kodi_type, people):
        """people: {'actor': [(name, thumb, role, order)], 'director': [(name,)], 'writer': [(name,)]}"""
        touched = set()
        for kind in ('actor', 'director', 'writer'):
            self.cursor.execute('SELECT actor_id FROM %s_link WHERE media_id = ? AND media_type = ?' % kind,
                                (kodi_id, kodi_type))
            touched.update(row[0] for row in self.cursor.fetchall())
            self.cursor.execute('DELETE FROM %s_link WHERE media_id = ? AND media_type = ?' % kind,
                                (kodi_id, kodi_type))
            for person in people.get(kind) or []:
                actor_id = self._actor_id(person[0], person[1] if kind == 'actor' else None)
                try:
                    if kind == 'actor':
                        self.cursor.execute('''
                            INSERT INTO actor_link(actor_id, media_id, media_type, role, cast_order)
                            VALUES (?, ?, ?, ?, ?)
                        ''', (actor_id, kodi_id, kodi_type, person[2], person[3]))
                    else:
                        self.cursor.execute('INSERT INTO %s_link(actor_id, media_id, media_type) VALUES (?, ?, ?)'
                                            % kind, (actor_id, kodi_id, kodi_type))
                except Exception as exc:
                    if not _ignore_duplicate(exc):
                        raise
        self.remove_orphaned_people(touched)

    def remove_orphaned_people(self, actor_ids):
        for actor_id in actor_ids:
            for kind in ('actor', 'director', 'writer'):
                self.cursor.execute('SELECT 1 FROM %s_link WHERE actor_id = ? LIMIT 1' % kind, (actor_id,))
                if self.cursor.fetchone():
                    break
            else:
                self.cursor.execute('DELETE FROM actor WHERE actor_id = ?', (actor_id,))
                self.cursor.execute("DELETE FROM art WHERE media_id = ? AND media_type = 'actor'", (actor_id,))

    def people_of(self, kodi_id, kodi_type):
        ids = set()
        for kind in ('actor', 'director', 'writer'):
            self.cursor.execute('SELECT actor_id FROM %s_link WHERE media_id = ? AND media_type = ?' % kind,
                                (kodi_id, kodi_type))
            ids.update(row[0] for row in self.cursor.fetchall())
        return ids

    # ----- art, ratings, unique ids, streams -----

    def set_art(self, kodi_id, kodi_type, art):
        self.cursor.execute('SELECT type FROM art WHERE media_id = ? AND media_type = ?', (kodi_id, kodi_type))
        current = set(row[0] for row in self.cursor.fetchall())
        for kind, url in art.items():
            if kind in current:
                self.cursor.execute('UPDATE art SET url = ? WHERE media_id = ? AND media_type = ? AND type = ?',
                                    (url, kodi_id, kodi_type, kind))
            else:
                self.cursor.execute('INSERT INTO art(media_id, media_type, type, url) VALUES (?, ?, ?, ?)',
                                    (kodi_id, kodi_type, kind, url))
        if kodi_type != 'actor':
            # The hero's extras are kept by set_hero_extras.
            for kind in current - set(art) - set(mapping.HERO_EXTRAS):
                self.cursor.execute('DELETE FROM art WHERE media_id = ? AND media_type = ? AND type = ?',
                                    (kodi_id, kodi_type, kind))

    def set_rating(self, kodi_id, kodi_type, ratings):
        """ratings: [(type, value, votes)], the default first (a single tuple
        or None also do). Returns the default's rating_id."""
        self.cursor.execute('DELETE FROM rating WHERE media_id = ? AND media_type = ?', (kodi_id, kodi_type))
        if ratings and isinstance(ratings[0], str):
            ratings = [ratings]
        first = None
        for rating in ratings or []:
            self.cursor.execute('INSERT INTO rating(media_id, media_type, rating_type, rating, votes) '
                                'VALUES (?, ?, ?, ?, ?)', (kodi_id, kodi_type, rating[0], rating[1], rating[2]))
            first = first or self.cursor.lastrowid
        return first

    # Where each kind of title keeps its main rating's id.
    RATING_COLUMNS = (('movie', 'idMovie', 'c05'), ('tvshow', 'idShow', 'c04'), ('episode', 'idEpisode', 'c03'))

    def set_default_ratings(self, order):
        """Every title's main rating made the first of order (rating types)
        it has; a title with none of them keeps its own."""
        for table, key, column in self.RATING_COLUMNS:
            picks = ', '.join('(SELECT rating_id FROM rating WHERE media_id = %s.%s AND media_type = ? '
                              'AND rating_type = ?)' % (table, key) for _ in order)
            values = [value for kind in order for value in (table, kind)]
            self.cursor.execute('UPDATE %s SET %s = COALESCE(%s, %s)' % (table, column, picks, column), values)

    def set_unique_ids(self, kodi_id, kodi_type, ids):
        """ids: [(type, value)], most preferred first. Returns the default uniqueid_id."""
        self.cursor.execute('DELETE FROM uniqueid WHERE media_id = ? AND media_type = ?', (kodi_id, kodi_type))
        first = None
        for kind, value in ids:
            self.cursor.execute('INSERT INTO uniqueid(media_id, media_type, value, type) VALUES (?, ?, ?, ?)',
                                (kodi_id, kodi_type, value, kind))
            first = first or self.cursor.lastrowid
        return first

    # ----- the hero's extras (mapping.hero_extras) -----

    def set_hero_extra(self, kodi_id, kodi_type, extra, text):
        """One of a title's hero extras ('' for none); returns whether it had another."""
        self.cursor.execute('SELECT url FROM art WHERE media_id = ? AND media_type = ? AND type = ?',
                            (kodi_id, kodi_type, extra))
        if [row[0] for row in self.cursor.fetchall()] == ([text] if text else []):
            return False
        self.cursor.execute('DELETE FROM art WHERE media_id = ? AND media_type = ? AND type = ?',
                            (kodi_id, kodi_type, extra))
        if text:
            self.cursor.execute('INSERT INTO art(media_id, media_type, type, url) VALUES (?, ?, ?, ?)',
                                (kodi_id, kodi_type, extra, text))
        return True

    def hero_details(self, kodi_type):
        """{kodi id: details} for every movie or tvshow: its genres, ratings,
        first cast names (HERO_CAST) and stream details as Kodi's JSON-RPC
        gives them, and under 'extras' the hero extras it has now."""
        if kodi_type == 'movie':
            self.cursor.execute('SELECT idMovie, c14, idFile FROM movie')
        else:
            self.cursor.execute('SELECT idShow, c08, NULL FROM tvshow')
        details, files = {}, {}
        for kodi_id, genre, file_id in self.cursor.fetchall():
            details[kodi_id] = {'genre': [g for g in (genre or '').split(' / ') if g], 'cast': [],
                                'streamdetails': {'video': [], 'audio': []}, 'extras': {}}
            if file_id is not None:
                files[file_id] = kodi_id
        self.cursor.execute('SELECT media_id, rating_type, rating FROM rating WHERE media_type = ?', (kodi_type,))
        for kodi_id, kind, value in self.cursor.fetchall():
            if kodi_id in details:
                details[kodi_id].setdefault('ratings', {})[kind] = {'rating': value}
        self.cursor.execute('''
            SELECT actor_link.media_id, actor.name, actor_link.cast_order FROM actor_link
            JOIN actor ON actor.actor_id = actor_link.actor_id
            WHERE actor_link.media_type = ? ORDER BY actor_link.media_id, actor_link.cast_order
        ''', (kodi_type,))
        # A row at a time, keeping only the names shown: 3,000 films' whole
        # cast (40 each) held at once peaked at 40 MB, this at 13 MB.
        for kodi_id, name, order in self.cursor:
            cast = details[kodi_id]['cast'] if kodi_id in details else None
            if cast is not None and len(cast) < HERO_CAST:
                cast.append({'name': name, 'order': order})
        if files:
            self.cursor.execute('''
                SELECT idFile, iStreamType, strVideoCodec, iVideoWidth, iVideoHeight, strHdrType, strAudioCodec,
                       iAudioChannels
                FROM streamdetails WHERE iStreamType IN (0, 1) AND idFile IN (SELECT idFile FROM movie)
                ORDER BY rowid
            ''')
            for file_id, kind, vcodec, width, height, hdr, acodec, channels in self.cursor.fetchall():
                streams = details[files[file_id]]['streamdetails'] if file_id in files else None
                if streams is None:
                    continue
                if kind == 0:
                    streams['video'].append({'codec': vcodec or '', 'width': width or 0, 'height': height or 0,
                                             'hdrtype': hdr or ''})
                else:
                    streams['audio'].append({'codec': acodec or '', 'channels': channels or 0})
        self.cursor.execute('SELECT media_id, type, url FROM art WHERE media_type = ? AND type IN (%s)'
                            % ','.join('?' * len(mapping.HERO_EXTRAS)), (kodi_type,) + mapping.HERO_EXTRAS)
        for kodi_id, kind, value in self.cursor.fetchall():
            if kodi_id in details:
                details[kodi_id]['extras'][kind] = value
        return details

    def episodes_missing_dv(self):
        """Kodi ids of Dolby Vision episodes without their profile (silodv):
        a season listing doesn't name it, so it comes from each one's details."""
        self.cursor.execute('''
            SELECT DISTINCT episode.idEpisode FROM episode
            JOIN streamdetails ON streamdetails.idFile = episode.idFile AND streamdetails.iStreamType = 0
                AND streamdetails.strHdrType = 'dolbyvision'
            WHERE NOT EXISTS (SELECT 1 FROM art WHERE art.media_id = episode.idEpisode
                              AND art.media_type = 'episode' AND art.type = 'silodv')
        ''')
        return [row[0] for row in self.cursor.fetchall()]

    def set_hero_extras(self, kodi_id, kodi_type, extras):
        """Replace a title's hero extras ({type: text}; empty ones aren't kept)."""
        self.cursor.execute('DELETE FROM art WHERE media_id = ? AND media_type = ? AND type IN (%s)'
                            % ','.join('?' * len(mapping.HERO_EXTRAS)), (kodi_id, kodi_type) + mapping.HERO_EXTRAS)
        for kind, value in extras.items():
            if value:
                self.cursor.execute('INSERT INTO art(media_id, media_type, type, url) VALUES (?, ?, ?, ?)',
                                    (kodi_id, kodi_type, kind, value))

    def set_streams(self, file_id, details, runtime):
        self.cursor.execute('DELETE FROM streamdetails WHERE idFile = ?', (file_id,))
        if not details:
            return
        for track in details['video']:
            self.cursor.execute('''
                INSERT INTO streamdetails(idFile, iStreamType, strVideoCodec, fVideoAspect, iVideoWidth,
                                          iVideoHeight, iVideoDuration, strStereoMode, strHdrType)
                VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?)
            ''', (file_id, track['codec'], track['aspect'], track['width'], track['height'], runtime,
                  track['stereo'], track['hdr']))
        for track in details['audio']:
            self.cursor.execute('''
                INSERT INTO streamdetails(idFile, iStreamType, strAudioCodec, iAudioChannels, strAudioLanguage)
                VALUES (?, 1, ?, ?, ?)
            ''', (file_id, track['codec'], track['channels'], track['language']))
        for language in details['subtitle']:
            self.cursor.execute('INSERT INTO streamdetails(idFile, iStreamType, strSubtitleLanguage) VALUES (?, 2, ?)',
                                (file_id, language))

    # ----- watch state -----

    def set_play_state(self, file_id, playcount, resume, total, last_played):
        self.cursor.execute('DELETE FROM bookmark WHERE idFile = ? AND type = 1', (file_id,))
        # Kodi expects NULL, not 0, for unwatched. Silo's listings rarely carry
        # a watch date, so keep the one from its history rather than blank it.
        self.cursor.execute('UPDATE files SET playCount = ?, lastPlayed = COALESCE(?, lastPlayed) WHERE idFile = ?',
                            (playcount or None, last_played, file_id))
        if resume:
            self.cursor.execute('''
                INSERT INTO bookmark(idFile, timeInSeconds, totalTimeInSeconds, thumbNailImage, player,
                                     playerState, type)
                VALUES (?, ?, ?, '', 'VideoPlayer', '', 1)
            ''', (file_id, resume, total))

    def set_last_played(self, file_id, last_played):
        """Move lastPlayed forward to Silo's latest watch, never back, and not
        for a few minutes' difference: a stop here sets Kodi's own, and Silo's
        record of the same watch comes a little later."""
        self.cursor.execute("UPDATE files SET lastPlayed = ? WHERE idFile = ? AND "
                            "(lastPlayed IS NULL OR lastPlayed < datetime(?, '-5 minutes'))",
                            (last_played, file_id, last_played))
        return self.cursor.rowcount

    def play_state(self, file_id):
        """(playcount, resume seconds) as Kodi has them."""
        self.cursor.execute('SELECT playCount FROM files WHERE idFile = ?', (file_id,))
        row = self.cursor.fetchone()
        count = (row[0] or 0) if row else 0
        self.cursor.execute('SELECT timeInSeconds FROM bookmark WHERE idFile = ? AND type = 1', (file_id,))
        row = self.cursor.fetchone()
        return count, (row[0] if row else 0)

    # ----- movies -----

    @property
    def has_video_version(self):
        if self._has_video_version is None:
            self.cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'videoversion'")
            self._has_video_version = self.cursor.fetchone() is not None
        return self._has_video_version

    def new_id(self, table, column):
        self.cursor.execute('SELECT COALESCE(MAX(%s), 0) + 1 FROM %s' % (column, table))
        return self.cursor.fetchone()[0]

    def write_movie(self, kodi_id, file_id, fields, rating_id, unique_id, people, path_id):
        # A rewritten movie stays in its box set (sync's sync_box_sets keeps sets).
        self.cursor.execute('''
            INSERT OR REPLACE INTO movie(idMovie, idFile, c00, c01, c02, c03, c05, c06, c09, c10, c11, c12,
                                         c14, c15, c16, c18, c19, c21, c22, c23, premiered, userrating, idSet)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    (SELECT idSet FROM movie WHERE idMovie = ?))
        ''', (kodi_id, file_id, fields['title'], fields['plot'], fields['plot'][:300], fields['tagline'],
              rating_id, mapping.joined(p[0] for p in people['writer']), unique_id, fields['sorttitle'],
              fields['runtime'], fields['mpaa'], mapping.joined(fields['genres']),
              mapping.joined(p[0] for p in people['director']), fields['originaltitle'],
              mapping.joined(fields['studios']), fields['trailer'], mapping.joined(fields['countries']),
              mapping.MOVIES_PATH, path_id, fields['premiered'], fields['userrating'], kodi_id))
        if self.has_video_version:
            # Kodi 22 (MyVideos 134+) marks the default version with itemType 1.
            item_type = 1 if self.version >= 134 else 0
            self.cursor.execute('''
                INSERT OR REPLACE INTO videoversion(idFile, idMedia, media_type, itemType, idType)
                VALUES (?, ?, 'movie', ?, 40400)
            ''', (file_id, kodi_id, item_type))

    def set_trailer(self, kodi_id, kodi_type, address):
        """A film's or show's trailer; returns whether Kodi had another, or none."""
        statement = 'UPDATE movie SET c19 = ? WHERE idMovie = ? AND c19 IS NOT ?' if kodi_type == 'movie' \
            else 'UPDATE tvshow SET c16 = ? WHERE idShow = ? AND c16 IS NOT ?'
        self.cursor.execute(statement, (address, kodi_id, address))
        return self.cursor.rowcount > 0

    def remove_movie(self, kodi_id, file_id):
        actors = self.people_of(kodi_id, 'movie')
        self.cursor.execute('DELETE FROM movie WHERE idMovie = ?', (kodi_id,))
        self.remove_file(file_id)
        self.remove_orphaned_people(actors)

    def write_episode_dates(self, label):
        """Every episode's air date as text art ('siloaired', label(its
        YYYY-MM-DD)), for skins; returns how many."""
        self.cursor.execute("SELECT idEpisode, c05 FROM episode WHERE c05 IS NOT NULL AND c05 != ''")
        rows = [(episode_id, label(aired)) for episode_id, aired in self.cursor.fetchall()]
        rows = [(episode_id, text) for episode_id, text in rows if text]
        self.cursor.execute("DELETE FROM art WHERE media_type = 'episode' AND type = 'siloaired'")
        self.cursor.executemany("INSERT INTO art(media_id, media_type, type, url) VALUES (?, 'episode', 'siloaired', ?)",
                                rows)
        return len(rows)

    # ----- box sets (Kodi's movie sets) -----

    def write_set(self, set_id, name, overview):
        """A movie set's name and overview; returns its id (a new one when set_id is None or gone)."""
        if set_id:
            self.cursor.execute('UPDATE sets SET strSet = ?, strOverview = ? WHERE idSet = ?', (name, overview, set_id))
            if self.cursor.rowcount:
                return set_id
        self.cursor.execute('INSERT INTO sets(strSet, strOverview) VALUES (?, ?)', (name, overview))
        return self.cursor.lastrowid

    def sets(self):
        """{set id: (name, overview)} of every movie set."""
        self.cursor.execute('SELECT idSet, strSet, strOverview FROM sets')
        return {row[0]: (row[1], row[2]) for row in self.cursor.fetchall()}

    # A film as set_members wants it, its set first.
    SET_FILMS = ("SELECT movie.idSet, movie.idMovie, COALESCE(NULLIF(movie.c10, ''), movie.c00), files.dateAdded, "
                 "files.playCount FROM movie LEFT JOIN files ON files.idFile = movie.idFile")

    def put_in_sets(self, wanted, ours):
        """Movies into their sets: wanted is {movie id: set id} for the
        movies of this add-on's sets (ours, set ids); a movie in one of ours
        but not wanted there leaves it, others' sets keep theirs. Then every
        set's movies get their member tags (set_members), and no other movie
        keeps one. One read of the movie table (a set at a time scanned it
        twice a set, as nothing indexes idSet), then only what differs is
        written. Returns how many movies moved."""
        self.cursor.execute(self.SET_FILMS)
        movies = self.cursor.fetchall()
        sets = self.sets()
        moves, members = [], {}
        for film in movies:
            set_id, movie_id = film[0], film[1]
            target = wanted.get(movie_id, None if set_id in ours else set_id)
            if target != set_id:
                moves.append((target, movie_id))
            if target in sets:
                members.setdefault(target, []).append(film[1:])
        self.cursor.executemany('UPDATE movie SET idSet = ? WHERE idMovie = ?', moves)
        self._tag_sets(members.values())
        return len(moves)

    def mark_sets(self, set_ids):
        """These sets' movies' member tags again, after one of them was
        watched, renamed or added. One read, however many sets. Whether any
        tag changed."""
        wanted = set(set_ids) - {None}
        if not wanted:
            return False
        self.cursor.execute(self.SET_FILMS + ' WHERE movie.idSet IS NOT NULL')
        members = {}
        for film in self.cursor.fetchall():
            if film[0] in wanted:
                members.setdefault(film[0], []).append(film[1:])
        return self._tag_sets(members.values(), within=set(film[0] for films in members.values() for film in films))

    def _tag_sets(self, sets, within=None):
        """The member tags of these sets' films; whether any changed."""
        tagged = {tag: set() for tag in SET_TAGS}
        for films in sets:
            for tag, ids in set_members(films).items():
                tagged[tag] |= ids
        return any([self.tag_members(tag, tagged[tag], within) for tag in SET_TAGS])

    def tag_members(self, name, tagged, within=None, kind='movie'):
        """Give exactly these titles this member tag (of within, only those
        movies' tags change); whether any did. Tags are added before others go:
        Kodi deletes a tag whose last link goes (its delete_tag trigger)."""
        self.cursor.execute('SELECT tag_id FROM tag WHERE name = ?', (name,))
        row = self.cursor.fetchone()
        tag_id, have = (row[0] if row else None), set()
        if tag_id is not None:
            self.cursor.execute("SELECT media_id FROM tag_link WHERE tag_id = ? AND media_type = ?", (tag_id, kind))
            have = set(link[0] for link in self.cursor.fetchall())
        if within is not None:
            have &= within
        if tagged - have:
            if tag_id is None:
                self.cursor.execute('INSERT INTO tag(name) VALUES (?)', (name,))
                tag_id = self.cursor.lastrowid
            self.cursor.executemany("INSERT OR IGNORE INTO tag_link(tag_id, media_id, media_type) VALUES (?, ?, ?)",
                                    [(tag_id, media_id, kind) for media_id in tagged - have])
        self.cursor.executemany("DELETE FROM tag_link WHERE tag_id = ? AND media_id = ? AND media_type = ?",
                                [(tag_id, media_id, kind) for media_id in have - tagged])
        return tagged != have

    def sets_of(self, movie_ids):
        """The box sets these movies are in."""
        found = set()
        for movie_id in movie_ids:
            self.cursor.execute('SELECT idSet FROM movie WHERE idMovie = ?', (movie_id,))
            row = self.cursor.fetchone()
            if row and row[0] is not None:
                found.add(row[0])
        return found

    def set_and_title(self, movie_id):
        """(set id, the title it sorts by in its set) of a movie, or None."""
        self.cursor.execute("SELECT idSet, COALESCE(NULLIF(c10, ''), c00) FROM movie WHERE idMovie = ?", (movie_id,))
        return self.cursor.fetchone()

    def remove_set(self, set_id):
        self.cursor.execute('UPDATE movie SET idSet = NULL WHERE idSet = ?', (set_id,))
        self.cursor.execute("DELETE FROM art WHERE media_id = ? AND media_type = 'set'", (set_id,))
        self.cursor.execute('DELETE FROM sets WHERE idSet = ?', (set_id,))

    # ----- TV -----

    def write_show(self, kodi_id, fields, rating_id, unique_id, path_id):
        self.cursor.execute('''
            INSERT OR REPLACE INTO tvshow(idShow, c00, c01, c02, c04, c05, c08, c09, c12, c13, c14, c15, c16)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (kodi_id, fields['title'], fields['plot'], fields['status'], rating_id, fields['premiered'],
              mapping.joined(fields['genres']), fields['originaltitle'], unique_id, fields['mpaa'],
              mapping.joined(fields['studios']), fields['sorttitle'], fields['trailer']))
        self.cursor.execute('SELECT 1 FROM tvshowlinkpath WHERE idShow = ? AND idPath = ?', (kodi_id, path_id))
        if not self.cursor.fetchone():
            self.cursor.execute('INSERT INTO tvshowlinkpath(idShow, idPath) VALUES (?, ?)', (kodi_id, path_id))

    def remove_show(self, kodi_id, path_id):
        actors = self.people_of(kodi_id, 'tvshow')
        self.cursor.execute('SELECT idSeason FROM seasons WHERE idShow = ?', (kodi_id,))
        for (season_id,) in self.cursor.fetchall():
            self.remove_season(season_id)
        self.cursor.execute('DELETE FROM tvshow WHERE idShow = ?', (kodi_id,))
        self.remove_orphaned_people(actors)
        if path_id:
            self.remove_path_if_unused(path_id)

    def write_season(self, season_id, show_id, number, name):
        """A show's season row, named; returns its id. season_id (the one
        recorded) is only a hint: a row since deleted, or now another show's
        or season's (Kodi reuses freed ids), is left alone, not taken over."""
        if season_id is not None:
            self.cursor.execute('UPDATE seasons SET name = ? WHERE idSeason = ? AND idShow = ? AND season IS ?',
                                (name, season_id, show_id, number))
            if self.cursor.rowcount:
                return season_id
        season_id = self.season_of(show_id, number, name)
        self.cursor.execute('UPDATE seasons SET name = ? WHERE idSeason = ?', (name, season_id))
        return season_id

    def season_of(self, show_id, number, name):
        """The id of a show's season row, made (named name) if it has none;
        an existing row keeps its name."""
        self.cursor.execute('SELECT idSeason FROM seasons WHERE idShow = ? AND season IS ? ORDER BY idSeason LIMIT 1',
                            (show_id, number))
        row = self.cursor.fetchone()
        if row:
            return row[0]
        self.cursor.execute('INSERT INTO seasons(idShow, season, name) VALUES (?, ?, ?)', (show_id, number, name))
        return self.cursor.lastrowid

    def remove_season(self, season_id):
        self.cursor.execute('DELETE FROM seasons WHERE idSeason = ?', (season_id,))
        self.cursor.execute("DELETE FROM art WHERE media_id = ? AND media_type = 'season'", (season_id,))

    def remove_show_season(self, show_id, number, keep=()):
        """Delete a show's season row(s) of that number, but any whose id is in
        keep (still recorded for a season that stays)."""
        self.cursor.execute('SELECT idSeason FROM seasons WHERE idShow = ? AND season IS ?', (show_id, number))
        for season_id in [row[0] for row in self.cursor.fetchall() if row[0] not in keep]:
            self.remove_season(season_id)

    def misplaced_episode_shows(self):
        """Kodi ids of shows with an episode whose season row is gone, or is
        another show's or season's: Kodi lists such an episode nowhere, or
        in the wrong place (an old season bookkeeping bug, 0.67.0 and before)."""
        self.cursor.execute('''
            SELECT DISTINCT episode.idShow FROM episode
            LEFT JOIN seasons ON seasons.idSeason = episode.idSeason
            WHERE seasons.idSeason IS NULL OR seasons.idShow IS NOT episode.idShow
               OR seasons.season IS NOT CAST(episode.c12 AS INTEGER)
        ''')
        return [row[0] for row in self.cursor.fetchall()]

    def write_episode(self, kodi_id, file_id, fields, rating_id, unique_id, people, show_id, season_id,
                      filename, path_id):
        self.cursor.execute('''
            INSERT OR REPLACE INTO episode(idEpisode, idFile, c00, c01, c03, c04, c05, c09, c10, c12, c13, c14,
                                           c15, c16, c18, c19, c20, idShow, idSeason)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, -1, -1, ?, ?, ?, ?, ?)
        ''', (kodi_id, file_id, fields['title'], fields['plot'], rating_id,
              mapping.joined(p[0] for p in people['writer']), fields['aired'], fields['runtime'],
              mapping.joined(p[0] for p in people['director']), fields['season'], fields['episode'],
              fields['title'], filename, path_id, unique_id, show_id, season_id))

    def remove_episode(self, kodi_id, file_id):
        actors = self.people_of(kodi_id, 'episode')
        self.cursor.execute('DELETE FROM episode WHERE idEpisode = ?', (kodi_id,))
        self.remove_file(file_id)
        self.remove_orphaned_people(actors)
