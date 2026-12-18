# -*- coding: utf-8 -*-
"""A library title's info page as the plugin opens it (plugin.info)."""
from resources.lib.silokodi import infotrail, plugin

FILM = {'movieid': 3, 'title': '1917', 'director': ['Sam Mendes'], 'studio': ['DreamWorks Pictures'],
        'premiered': '2019-12-25', 'setid': 7, 'set': 'Mendes', 'cast': [], 'file': 'plugin://x/?content_id=movie-1'}


class Item(object):
    def __init__(self):
        self.props = {}

    def setProperty(self, key, value):
        self.props[key] = value

    def setProperties(self, values):
        self.props.update(values)

    def getProperty(self, key):
        return self.props.get(key, '')

    def setPath(self, path):
        pass


class Window(object):
    def __init__(self, *args):
        pass

    def clearProperty(self, key):
        pass


def test_the_page_carries_its_details_box_set_and_trail(monkeypatch):
    shown, trail = [], []
    item = Item()
    # The Details section's writers and countries come in the same call (extra).
    monkeypatch.setattr(plugin, 'details_of', lambda kind, dbid, extra=(): (
        dict(FILM, writer=['Krysty Wilson-Cairns'], country=['GB']) if set(extra) == {'writer', 'country'} else dict(FILM),
        None))
    monkeypatch.setattr(plugin, 'library_item', lambda kind, dbid, cached=None: ('plugin://x/?content_id=movie-1', item, False))
    monkeypatch.setattr(plugin.mapping, 'content_id_from_path', lambda path: 'movie-1')
    # The stored track choices come back for both kinds: the loop over them
    # once took the page's own kind's name, so the page thought it showed 'subtitles'.
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: {
        'tint': 'FF443534', 'tracks': {'audio': '', 'subtitles': 'Off'},
        'page_colours': {'silo.tint.base': '6B443534', 'silo.tint.accent': '4D4B3428', 'silo.tint.shadow': '8C161111'}})
    monkeypatch.setattr(plugin, 'info_lists', lambda *args: None)
    monkeypatch.setattr(plugin.xbmcgui, 'Window', Window)
    monkeypatch.setattr(infotrail, 'shown', lambda listitem, params, how, restore: trail.append(params))
    monkeypatch.setattr(plugin.xbmcgui, 'Dialog', lambda: type('D', (), {'info': lambda self, li: shown.append(li)})())
    plugin.info('movie', '3')
    assert shown == [item]
    assert item.props['silo.fact.1.label'] == 'DIRECTOR' and item.props['silo.fact.2.value'] == 'Krysty Wilson-Cairns'
    assert item.props['silo.fact.4.value'] == 'United Kingdom' and item.props['silo.fact.5.value'] == '25 December 2019'
    assert item.props['silo.set_id'] == '7'  # its box set's row
    assert item.props['silo.subtitles.choice'] == 'Off' and item.props['silo.tint.base'] == '6B443534'
    assert trail == [{'mode': 'info', 'type': 'movie', 'dbid': '3'}]


def test_a_films_page_gets_an_empty_episode_row_not_a_failed_one(monkeypatch):
    # Skyline's episode rail asks with the seasons list's folder, empty on a
    # film's page: an empty row, so Kodi logs no GetDirectory error for it.
    ended = []
    monkeypatch.setattr(plugin.xbmcplugin, 'endOfDirectory', lambda handle, succeeded=True, **kw: ended.append(succeeded))
    plugin.season_row(1, '')
    assert ended == [True]
