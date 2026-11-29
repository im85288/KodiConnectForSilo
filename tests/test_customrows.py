import json

from resources.lib.silokodi import customrows


def test_the_menus_kept_rows_are_add_on_lists_and_folders():
    text = json.dumps([
        ['mainmenu', 'stuff', 'widgetPath', 'plugin://plugin.video.example/?mode=favourites'],
        ['mainmenu', 'stuff', 'widgetPath.2', 'nfs://192.168.1.18/volume1/share/random/'],
        ['mainmenu', 'stuff', 'widgetPath.3', 'videodb://movies/titles/'],
        ['mainmenu', 'stuff', 'widgetName', 'Favourites'],
        ['stuff', 'x', 'translatedPath', 'plugin://plugin.video.example/'],
        ['mainmenu', 'other', 'widgetPath', 'plugin://plugin.video.example/?mode=favourites']])
    assert customrows.widget_paths(text) == ['plugin://plugin.video.example/?mode=favourites',
                                             'nfs://192.168.1.18/volume1/share/random/']
    assert customrows.widget_paths('not json') == []


def test_a_listing_becomes_the_rows_items():
    listing = {'files': [
        {'label': 'A film', 'file': 'plugin://plugin.video.example/?play=1', 'filetype': 'file',
         'art': {'thumb': 't.jpg'}, 'type': 'movie', 'runtime': 600, 'plot': 'Plot.'},
        {'label': 'A folder', 'file': 'nfs://nas/share/folder/', 'filetype': 'directory', 'type': 'unknown'},
        {'label': 'A file', 'file': 'nfs://nas/share/a b.mkv', 'filetype': 'file', 'art': {'icon': 'DefaultVideo.png'}},
        {'label': 'No address'}]}
    assert customrows.entries(listing) == [
        {'label': 'A film', 'file': 'plugin://plugin.video.example/?play=1', 'folder': False, 'art': {'thumb': 't.jpg'},
         'plot': 'Plot.', 'runtime': 600, 'type': 'movie'},
        {'label': 'A folder', 'file': 'nfs://nas/share/folder/', 'folder': True, 'art': {}, 'plot': '', 'runtime': 0,
         'type': ''},
        {'label': 'A file', 'file': 'nfs://nas/share/a b.mkv', 'folder': False, 'plot': '', 'runtime': 0, 'type': '',
         'art': {'icon': 'DefaultVideo.png', 'thumb': 'image://video@nfs%3A%2F%2Fnas%2Fshare%2Fa%20b.mkv/'}}]


def test_rows_are_kept_listed_again_after_refresh_and_not_while_playing(monkeypatch):
    asked, playing = [], [False]
    rows = customrows.CustomRows(list_directory=lambda path: asked.append(path) or {'files': [
        {'label': path, 'file': path + '1', 'filetype': 'file'}]}, playing=lambda: playing[0])
    monkeypatch.setattr(rows, 'paths', lambda: ['plugin://a/', 'nfs://b/'])
    rows.refresh(now=1000)
    assert asked == ['plugin://a/', 'nfs://b/']
    assert rows.items('plugin://a/')[0]['label'] == 'plugin://a/' and asked == ['plugin://a/', 'nfs://b/']  # kept
    rows.refresh(now=time_after(rows, 'plugin://a/', 60))
    assert len(asked) == 2  # not yet REFRESH old
    playing[0] = True
    rows.refresh(now=time_after(rows, 'plugin://a/', customrows.REFRESH))
    assert len(asked) == 2  # a video plays
    playing[0] = False
    rows.refresh(now=time_after(rows, 'plugin://a/', customrows.REFRESH))
    assert len(asked) == 4
    assert rows.items('plugin://c/') and asked[-1] == 'plugin://c/'  # asked for, not kept: listed now


def time_after(rows, path, seconds):
    return max(when for when, _ in rows.kept.values()) + seconds


def test_the_plugin_asks_the_service_for_its_row(monkeypatch):
    from resources.lib.silokodi import plugin
    asked = []
    monkeypatch.setattr(plugin, 'ask_service', lambda path, timeout=75, **query: asked.append((path, query)) or {
        'items': [{'label': 'A', 'file': 'plugin://x/?play=1', 'folder': False, 'art': {'thumb': 't'}}]})
    monkeypatch.setattr(plugin.xbmcgui.Window, 'getProperty', lambda self, key: 'plugin://x/?mode=list&a=1',
                        raising=False)
    class Tag(object):
        def __getattr__(self, name):
            return lambda *args: None

    class Item(object):
        def __init__(self, label, offscreen=False):
            self.label = label

        def setArt(self, art):
            pass

        def setProperty(self, key, value):
            pass

        def getVideoInfoTag(self):
            return Tag()
    monkeypatch.setattr(plugin.xbmcgui, 'ListItem', Item, raising=False)
    added = []
    monkeypatch.setattr(plugin.xbmcplugin, 'addDirectoryItem', lambda handle, url, item, isFolder: added.append(
        (url, isFolder)), raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'setContent', lambda *args: None, raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'endOfDirectory', lambda *args, **kwargs: None, raising=False)
    plugin.run(['plugin://plugin.video.kodiconnectforsilo/', '1', '?custom_row=3&p=plugin://x/?mode=list&a=1'])
    assert asked == [('command/custom_row', {'row': 'plugin://x/?mode=list&a=1'})]
    assert added == [('plugin://x/?play=1', False)]


def test_pictures_are_unwrapped_as_the_add_on_gave_them():
    assert customrows.unwrapped('image://https%3a%2f%2fexample.com%2fa.jpg/') == 'https://example.com/a.jpg'
    assert customrows.unwrapped('image://%2fstorage%2f.kodi%2faddons%2fplugin.x%2ffanart.jpg/') == \
        '/storage/.kodi/addons/plugin.x/fanart.jpg'
    assert customrows.unwrapped('image://video@nfs%3a%2f%2fnas%2fa.mkv/') == 'image://video@nfs%3a%2f%2fnas%2fa.mkv/'
    assert customrows.unwrapped('DefaultVideo.png') == 'DefaultVideo.png'
