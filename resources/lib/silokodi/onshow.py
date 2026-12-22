# -*- coding: utf-8 -*-
"""Pages meant to be left on show (Skyline's House and Cameras): Kodi's
screensaver waits while one is, until nothing has been pressed for HOLD.

Not for good: a still page left on an OLED for hours can mark it. After HOLD
Kodi's own delay runs, and its screensaver starts as anywhere else; a key
press ends that and the page has its time again."""
from . import kodi
from .house import CAMERAS_PAGE, PANEL

HOLD = 3600  # seconds after the last key press
ON_SHOW = '[Window.IsVisible(%d) | Window.IsVisible(%d)] + !System.IdleTime(%d)' % (PANEL, CAMERAS_PAGE, HOLD)


class OnShow(object):
    """tick() each second, from the service's loop; release() as it ends."""

    def __init__(self):
        self.held = None  # not known: Kodi keeps the hold of a service that ended without letting go

    def tick(self):
        import xbmc
        self.hold(bool(xbmc.getCondVisibility(ON_SHOW)))

    def release(self):
        if self.held:
            self.hold(False)

    def hold(self, held):
        if held == self.held:
            return
        import xbmc
        self.held = held
        kodi.log_debug('Screensaver: %s' % ('waits for the page on show' if held else 'as set'))
        xbmc.executebuiltin('InhibitScreensaver(%s)' % ('true' if held else 'false'))
