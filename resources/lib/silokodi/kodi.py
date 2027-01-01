# -*- coding: utf-8 -*-
"""Thin wrappers around Kodi's Python modules.

Everything else imports Kodi through here, so the tests can replace these
modules with stand-ins.
"""
import json
import threading
import time
import traceback

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON_ID = 'plugin.video.kodiconnectforsilo'
HOME = xbmcgui.Window(10000)


def addon():
    # A fresh Addon object reads the current settings; cached ones go stale.
    return xbmcaddon.Addon(ADDON_ID)


def version():
    return addon().getAddonInfo('version')


_PROFILE = []


def video_playlists():
    return xbmcvfs.translatePath('special://profile/playlists/video/')


def relist_video_playlists():
    """Have Kodi list its playlists again: it opens no file missing from its
    last listing of a folder, so a new playlist (and a widget of it) failed."""
    for folder in ('special://videoplaylists/', 'special://profile/playlists/video/'):
        xbmcvfs.listdir(folder)


def profile_dir():
    """The add-on's data folder. Kept once known: when the add-on is turned
    off or updated, Kodi unregisters it before stopping the service, and
    asking for it then fails ("Unknown addon id"), which broke the service's
    shutdown."""
    if not _PROFILE:
        _PROFILE.append(xbmcvfs.translatePath(addon().getAddonInfo('profile')))
    path = _PROFILE[0]
    if not xbmcvfs.exists(path):
        xbmcvfs.mkdirs(path)
    return path


def addon_data_dir():
    return xbmcvfs.translatePath('special://profile/addon_data/')


def database_dir():
    return xbmcvfs.translatePath('special://database/')


def string(string_id):
    return addon().getLocalizedString(string_id)


def time_format():
    """Kodi's time of day format for its region, as strftime's, without
    seconds: '%H:%M' (21:05) or '%I:%M %p' (9:05 PM)."""
    try:
        found = xbmc.getRegion('time') or ''
    except Exception:  # an old Kodi, or none (the tests)
        found = ''
    return found.replace(':%S', '') or '%H:%M'


def clock(moment):
    """A time of day as Kodi shows it for its region (Settings > Regional),
    as the skin's own times do: '21:05' or '9:05 PM'. moment: seconds since
    the epoch, a time.struct_time or a datetime (as it is, so give a local one)."""
    if isinstance(moment, (int, float)):
        moment = time.localtime(moment)
    elif hasattr(moment, 'timetuple'):
        moment = moment.timetuple()
    pattern = time_format()
    text = time.strftime(pattern, moment)
    # Kodi's 12-hour clock has no leading zero (h:mm), strftime's %I has.
    return text[1:] if pattern.startswith('%I') and text.startswith('0') else text


def setting(key):
    return addon().getSetting(key)


def setting_bool(key):
    return addon().getSettingBool(key)


def setting_int(key):
    return addon().getSettingInt(key)


def set_setting(key, value):
    addon().setSetting(key, value)


def file_exists(path):
    """Whether Kodi can open the file at path: local, or on a network share
    (smb://, nfs://...), which asks the share."""
    return bool(xbmcvfs.exists(path))


def settings_open():
    """Whether Kodi's add-on settings screen is open (an action there runs this add-on)."""
    return xbmc.getCondVisibility('Window.IsVisible(addonsettings)')


def save_settings(values):
    """Save settings from an action on the settings screen. That screen keeps
    its own copy of the settings and saves it when closed, over anything saved
    meanwhile (the first-run answers came back as 1080p and SDR). So it is
    closed first (it then rereads them from disk), the values saved, and the
    screen opened again showing them. Edits not yet saved there are dropped."""
    reopen = settings_open()
    if reopen:
        xbmc.executebuiltin('Dialog.Close(addonsettings)')
        for _ in range(50):
            if not settings_open():
                break
            xbmc.sleep(100)
    for key, value in values.items():
        set_setting(key, value)
    if reopen:
        xbmc.executebuiltin('Addon.OpenSettings(%s)' % ADDON_ID)


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (ADDON_ID, message), level)


def log_debug(message):
    log(message, xbmc.LOGDEBUG)


def log_warning(message):
    log(message, xbmc.LOGWARNING)


def log_error(message):
    log(message, xbmc.LOGERROR)


def notify(message, heading='KodiConnectForSilo', time=5000):
    xbmcgui.Dialog().notification(heading, message, addon().getAddonInfo('icon'), time)


def get_property(key):
    return HOME.getProperty('silokodi.%s' % key)


def set_property(key, value):
    HOME.setProperty('silokodi.%s' % key, value)


def clear_property(key):
    HOME.clearProperty('silokodi.%s' % key)


JSONRPC_SECONDS = [0.0]  # time spent in jsonrpc, for timing logs


def jsonrpc(method, **params):
    started = time.time()
    request = {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}
    response = json.loads(xbmc.executeJSONRPC(json.dumps(request)))
    JSONRPC_SECONDS[0] += time.time() - started
    return response.get('result')


def forget_textures(urls):
    """Drop images from Kodi's texture cache, so Kodi fetches them again
    the next time they show. Returns how many were cached. urls is copied
    first: the rows' publish may add to the set while this runs."""
    dropped = 0
    for url in list(urls):
        found = jsonrpc('Textures.GetTextures', properties=['url'],
                        filter={'field': 'url', 'operator': 'is', 'value': url}) or {}
        for texture in found.get('textures') or []:
            jsonrpc('Textures.RemoveTexture', textureid=texture['textureid'])
            dropped += 1
    return dropped


def textures_under(prefix):
    """Kodi's cached images whose address starts with prefix: [{'textureid', 'url'}]."""
    found = jsonrpc('Textures.GetTextures', properties=['url'],
                    filter={'field': 'url', 'operator': 'startswith', 'value': prefix}) or {}
    return found.get('textures') or []


def forget_textures_under(prefix):
    """Drop every cached image whose address starts with prefix (a full
    resync: an image cached broken would otherwise stay). Returns how many."""
    textures = textures_under(prefix)
    for texture in textures:
        jsonrpc('Textures.RemoveTexture', textureid=texture['textureid'])
    return len(textures)


LIBRARY_PATHS = ('videodb://', 'library://video', 'special://videoplaylists', 'special://profile/playlists/video', 'plugin://plugin.video.kodiconnectforsilo')


def shows_library(path):
    """Whether a list (its folder path) shows Kodi's video library or this add-on."""
    return path.lower().startswith(LIBRARY_PATHS)


def refresh_library_views(refresh_list=True, update_library=True):
    """Make Kodi show what was just written to its database. Returns False when
    a library update has to wait (in a library list or during playback).

    Kodi caches whether the library has movies and TV shows (the home menu
    hides TV shows until then) and only rechecks after a library update, so
    like PlexKodiConnect this runs UpdateLibrary(video) when titles were added
    or removed. Not for every change: skin helpers answer each library update
    with a rescan of the whole library (Aeon Tajo's took minutes). Silo's
    add-on paths are noUpdate, so Kodi's own scan doesn't touch them. In a
    library list it would move the cursor, so there it refreshes the list:
    only a list of the library or of this add-on. Another add-on's list shows
    nothing of ours, and a refresh runs that add-on again (its spinner, over a
    list already loaded, every few minutes as resume points come in).
    """
    if refresh_list:
        set_property('library_updated', str(int(time.time())))
    if xbmc.Player().isPlaying():
        return not update_library
    if xbmc.getCondVisibility('Window.IsMedia'):
        if refresh_list and shows_library(xbmc.getInfoLabel('Container.FolderPath')):
            xbmc.executebuiltin('Container.Refresh')
        return not update_library
    if update_library:
        xbmc.executebuiltin('UpdateLibrary(video)')
    return True


def background(name, target, *args):
    """Run target(*args) on a daemon thread named silokodi-<name>; an error
    it doesn't catch itself is logged with its traceback, not lost."""
    def run():
        try:
            target(*args)
        except Exception:  # a background job never takes the service down
            log_error('%s failed:\n%s' % (name, traceback.format_exc()))
    thread = threading.Thread(target=run, name='silokodi-' + name)
    thread.daemon = True
    thread.start()
    return thread
