# -*- coding: utf-8 -*-
"""Custom menus' rows, kept ready: Skyline's custom pages (a Skin Shortcuts
menu item with widgets, Stuff say) loaded each row from its path as the page
opened, an add-on's list (1.4 s on the Ugoos, its Python started each time)
or a network folder (a reconnect to the NAS, then its listing), one after
another. The service lists every such row in the background (the menu's
widgets, from Skin Shortcuts' properties file, and any row asked for),
again every REFRESH, and the plugin's custom_row hands a row its items at
once.

Only add-on lists and folders are kept (CACHED): a row of Kodi's library
(videodb://, library://) is quick already, and its items need their library
ids for Info and Play. Not while a video plays (listing an add-on runs its
Python, a folder reads the NAS)."""
import json
import os
import re
import threading
import time
from urllib.parse import quote, unquote

from . import fileio, kodi

REFRESH = 10 * 60
SAVED = 'custom_rows.json'  # the kept rows, so they're ready at once after Kodi restarts
LIMIT = 40
CACHED = ('plugin://', 'nfs://', 'smb://', '/')
WIDGET = re.compile(r'^widgetPath(\.\d+)?$')
RELOAD = re.compile(r'([?&]reload=)[^&]*')
FIELDS = ['title', 'art', 'plot', 'runtime', 'playcount', 'resume']


def cacheable(path):
    return bool(path) and path.startswith(CACHED)


def row_path(path):
    """A row's address as it's kept and listed. Skin Shortcuts adds
    &reload=$INFO[Window(Home).Property(...)] to an add-on widget's path: its
    properties file keeps the placeholder, and the skin asks with it filled in
    (empty, or whatever the property says then). That made one row two (or more)
    rows here, each listed every REFRESH, its add-on's Python run each time (a
    Favourites row twice, 2-3.4 s each, on the Ugoos). With the value emptied
    they're one; the add-on is listed as the skin lists it today."""
    return RELOAD.sub(r'\1', path or '')


def widget_paths(text):
    """Every widget path in Skin Shortcuts' properties file (a JSON list of
    [menu, item, property, value]) that is kept here."""
    try:
        entries = json.loads(text)
    except ValueError:
        return []
    paths = []
    for entry in entries:
        if isinstance(entry, list) and len(entry) == 4 and WIDGET.match(str(entry[2])) and cacheable(entry[3]) \
                and row_path(entry[3]) not in paths:
            paths.append(row_path(entry[3]))
    return paths


def video_thumb(path):
    """Kodi's own picture of a video file (the frame it extracts, kept in its
    texture cache): listed directly, a folder's files get it from Kodi; handed
    over by an add-on they don't, so the row asks for it by name."""
    return 'image://video@%s/' % quote(path, safe='-_.!()~')


def unwrapped(address):
    """A picture's address as the add-on gave it: JSON-RPC wraps each
    (image://<encoded>/), which hid an add-on's own fanart from Skyline's
    test for addons/ (a SHIELD-era path here, so the landscape cards showed
    nothing). Kodi's own images (image://video@...) stay wrapped."""
    if address.startswith('image://') and address.endswith('/'):
        inner = address[len('image://'):-1]
        if '@' not in inner.split('%', 1)[0]:
            return unquote(inner)
    return address


def entries(listing):
    """Files.GetDirectory's answer as the rows' items: [{'label', 'file',
    'folder', 'art', 'plot', 'runtime', 'type'}], at most LIMIT."""
    out = []
    for item in (listing or {}).get('files') or []:
        if not item.get('file'):
            continue
        art = {kind: unwrapped(address) for kind, address in (item.get('art') or {}).items()}
        folder = item.get('filetype') == 'directory'
        if not folder and not art.get('thumb') and not item['file'].startswith('plugin://'):
            art['thumb'] = video_thumb(item['file'])
        out.append({'label': item.get('label') or item.get('title') or '', 'file': item['file'],
                    'folder': folder, 'art': art,
                    'plot': item.get('plot') or '', 'runtime': item.get('runtime') or 0,
                    'type': item.get('type') if item.get('type') in ('movie', 'episode', 'tvshow') else ''})
        if len(out) >= LIMIT:
            break
    return out


class CustomRows(object):
    def __init__(self, list_directory=None, playing=None, saved=None):
        self.list_directory = list_directory or self.ask_kodi
        self.playing = playing or (lambda: False)
        self.saved = saved
        self.kept = {}  # path: (when listed, items)
        self.listing = {}  # path: an Event set once its listing ends (one listing a row at a time)
        self.lock = threading.Lock()
        self.read_saved()

    def saved_path(self):
        return self.saved if self.saved is not None else os.path.join(kodi.profile_dir(), SAVED)

    def read_saved(self):
        """The rows kept before Kodi restarted: shown at once, listed again
        when the refresh reaches them (their times kept)."""
        try:
            with open(self.saved_path(), encoding='utf-8') as handle:
                saved = json.load(handle)
            kept = {}
            for path, (when, items) in saved.items():  # one row saved under two addresses: its newest listing
                path = row_path(path)
                if path not in kept or float(when) > kept[path][0]:
                    kept[path] = (float(when), items)
            self.kept = kept
        except (OSError, ValueError, TypeError):
            self.kept = {}

    def save(self):
        with self.lock:
            kept = dict(self.kept)
        try:
            fileio.write_json(self.saved_path(), kept)
        except OSError as error:
            kodi.log_warning('Custom rows: not saved: %s' % error)

    @staticmethod
    def ask_kodi(path):
        return kodi.jsonrpc('Files.GetDirectory', directory=path, media='video', properties=FIELDS)

    def load(self, path):
        """List a row (and keep it); while it's being listed already, wait
        for that listing instead of starting another."""
        path = row_path(path)
        with self.lock:
            busy = self.listing.get(path)
            if not busy:
                self.listing[path] = threading.Event()
        if busy:
            busy.wait(60)
            with self.lock:
                kept = self.kept.get(path)
            return kept[1] if kept else None
        started = time.time()
        try:
            items = entries(self.list_directory(path))
        except Exception as error:  # the row keeps what it had
            kodi.log_warning('Custom row: listing failed: %s' % error)
            items = None
        with self.lock:
            if items is not None:
                self.kept[path] = (time.time(), items)
            self.listing.pop(path).set()
        if items is None:
            return None
        self.save()
        kodi.log('Custom row: %d items listed in %.1f s (%s)' % (len(items), time.time() - started,
                                                                path.split('://')[0] if '://' in path else 'folder'))
        return items

    def items(self, path):
        """A row's items: kept ones at once, else listed now (and kept)."""
        path = row_path(path)
        with self.lock:
            kept = self.kept.get(path)
        if kept:
            return kept[1]
        return self.load(path) or []

    def paths(self):
        """The menus' widget paths, then any other row asked for."""
        try:
            with open(os.path.join(kodi.addon_data_dir(), 'script.skinshortcuts', 'skin.silo.skyline.properties'),
                      encoding='utf-8') as handle:
                known = widget_paths(handle.read())
        except OSError:
            known = []
        with self.lock:
            return known + [p for p in self.kept if p not in known]

    def refresh(self, now=None):
        """List every row not listed within REFRESH (not while a video plays)."""
        now = now or time.time()
        for path in self.paths():
            if self.playing():
                return
            with self.lock:
                kept = self.kept.get(path)
            if not kept or now - kept[0] >= REFRESH:
                self.load(path)

    def watch(self, monitor, every=60):
        """The service's thread: refresh now, then every minute (each row once REFRESH old)."""
        while True:
            try:
                self.refresh()
            except Exception as error:  # never let it stop the service
                kodi.log_warning('Custom rows: %s' % error)
            if monitor.waitForAbort(every):
                return
