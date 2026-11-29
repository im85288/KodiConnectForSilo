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

from . import kodi

REFRESH = 10 * 60
LIMIT = 40
CACHED = ('plugin://', 'nfs://', 'smb://', '/')
WIDGET = re.compile(r'^widgetPath(\.\d+)?$')
FIELDS = ['title', 'art', 'plot', 'runtime', 'playcount', 'resume']


def cacheable(path):
    return bool(path) and path.startswith(CACHED)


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
                and entry[3] not in paths:
            paths.append(entry[3])
    return paths


def entries(listing):
    """Files.GetDirectory's answer as the rows' items: [{'label', 'file',
    'folder', 'art', 'plot', 'runtime', 'type'}], at most LIMIT."""
    out = []
    for item in (listing or {}).get('files') or []:
        if not item.get('file'):
            continue
        out.append({'label': item.get('label') or item.get('title') or '', 'file': item['file'],
                    'folder': item.get('filetype') == 'directory', 'art': item.get('art') or {},
                    'plot': item.get('plot') or '', 'runtime': item.get('runtime') or 0,
                    'type': item.get('type') if item.get('type') in ('movie', 'episode', 'tvshow') else ''})
        if len(out) >= LIMIT:
            break
    return out


class CustomRows(object):
    def __init__(self, list_directory=None, playing=None):
        self.list_directory = list_directory or self.ask_kodi
        self.playing = playing or (lambda: False)
        self.kept = {}  # path: (when listed, items)
        self.lock = threading.Lock()

    @staticmethod
    def ask_kodi(path):
        return kodi.jsonrpc('Files.GetDirectory', directory=path, media='video', properties=FIELDS)

    def load(self, path):
        started = time.time()
        try:
            items = entries(self.list_directory(path))
        except Exception as error:  # the row keeps what it had
            kodi.log_warning('Custom row: listing failed: %s' % error)
            return None
        with self.lock:
            self.kept[path] = (time.time(), items)
        kodi.log('Custom row: %d items listed in %.1f s (%s)' % (len(items), time.time() - started,
                                                                path.split('://')[0] if '://' in path else 'folder'))
        return items

    def items(self, path):
        """A row's items: kept ones at once, else listed now (and kept)."""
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
