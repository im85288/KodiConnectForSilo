"""Keys for the Silo Skyline skin: Live TV's (OK the recent channels, Up/Down
the channel above or below, Left/Right the channel watched before or, with the
banner up, its programmes), the
player's (Back on the pause screen only dismisses it), Home's (the
context menu key on a Continue Watching card offers Remove) and the info
page's Back (to the page it was reached from, while the skin has the window
that decides it).

A skin can't set keys, so the add-on installs each keymap in Kodi's
userdata/keymaps while the skin is Skyline (Live TV's also needs its setting),
and takes its own copy away otherwise (the keys open Skyline's windows)."""
import os

import xbmc
import xbmcvfs

from . import fileio, kodi

SKIN = 'skin.silo.skyline'
NAME = 'zz_skyline_livetv.xml'
MARK = b'Silo Skyline: Live TV keys'
PLAYER_NAME = 'zz_skyline_player.xml'
PLAYER_MARK = b'Silo Skyline: player keys'
HOME_NAME = 'zz_skyline_home.xml'
HOME_MARK = b'Silo Skyline: Home keys'
INFO_BACK_NAME = 'zz_skyline_infoback.xml'
INFO_BACK_MARK = b'Silo Skyline: info page Back'
# The window the info page's Back opens; a Skyline without it keeps Kodi's Back.
INFO_BACK_WINDOW = 'Custom_1194_SiloInfoBack.xml'
# (file, the mark that makes it ours, whether it's wanted with Skyline)
KEYMAPS = ((NAME, MARK, lambda: kodi.setting_bool('livetv_keys')),
           (PLAYER_NAME, PLAYER_MARK, lambda: True),
           (HOME_NAME, HOME_MARK, lambda: True),
           (INFO_BACK_NAME, INFO_BACK_MARK, lambda: skin_has(INFO_BACK_WINDOW)))


def skin_has(window_file):
    """Whether the installed Skyline has one of its windows (xml/<file>): read
    from its add-on folder, as the service can't resolve special://skin."""
    try:
        import xbmcaddon
        folder = xbmcaddon.Addon(SKIN).getAddonInfo('path')
    except RuntimeError:  # not installed
        return False
    return os.path.exists(os.path.join(xbmcvfs.translatePath(folder), 'xml', window_file))


def sync():
    """Install, update or remove each keymap to match the skin and setting;
    Kodi reloads its keymaps when one changes. Returns {file: what it did}
    for those that changed."""
    done = {}
    for name, mark, setting in KEYMAPS:
        action = _sync(name, mark, setting() and xbmc.getSkinDir() == SKIN)
        if action:
            done[name] = action
            kodi.log('Keymap %s %s' % (name, action))
    if done:
        xbmc.executebuiltin('Action(reloadkeymaps)')
    return done


def _sync(name, mark, wanted):
    target = xbmcvfs.translatePath('special://profile/keymaps/' + name)
    source = os.path.join(xbmcvfs.translatePath(kodi.addon().getAddonInfo('path')), 'resources', 'keymaps', name)
    current = _read(target)
    if wanted:
        new = _read(source)
        if not new or current == new:
            return None
        xbmcvfs.mkdirs(os.path.dirname(target))
        fileio.write_atomic(target, new)
        return 'installed' if current is None else 'updated'
    if current is not None and mark in current:
        os.remove(target)
        return 'removed'
    return None


def _read(path):
    try:
        with open(path, 'rb') as handle:
            return handle.read()
    except OSError:
        return None
