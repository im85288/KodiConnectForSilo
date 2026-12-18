# -*- coding: utf-8 -*-
"""Home properties set only when they change.

Each setProperty from Python takes Kodi's GUI lock, which the screen holds
while it draws a frame, so a loop setting a page's values again and again,
unchanged, kept the two waiting on each other for nothing. A Shown remembers
what it last set, and sets a property again only when its value is new. A
property it sets must be set only through it (a value set elsewhere isn't
known to it); its owner keeps one for the owner's properties.
"""
import threading

from . import kodi


class Shown(object):
    def __init__(self):
        self.values = {}
        self.lock = threading.Lock()  # a property set from two threads at once ends as the one remembered

    def set(self, key, value):
        """silokodi.<key> set to value ('' clears it), unless that's what it was
        last set to here. Whether it was set."""
        with self.lock:
            if self.values.get(key) == value:
                return False
            self.values[key] = value
            if value:
                kodi.set_property(key, value)
            else:
                kodi.clear_property(key)
        return True

    def update(self, values):
        """set() each of {key: value}; how many were set."""
        count = 0
        for key, value in values.items():
            if self.set(key, value):
                count += 1
        return count
