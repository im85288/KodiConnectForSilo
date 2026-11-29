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
        {'label': 'No address'}]}
    assert customrows.entries(listing) == [
        {'label': 'A film', 'file': 'plugin://plugin.video.example/?play=1', 'folder': False, 'art': {'thumb': 't.jpg'},
         'plot': 'Plot.', 'runtime': 600, 'type': 'movie'},
        {'label': 'A folder', 'file': 'nfs://nas/share/folder/', 'folder': True, 'art': {}, 'plot': '', 'runtime': 0,
         'type': ''}]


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
