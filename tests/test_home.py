# -*- coding: utf-8 -*-
"""Home's cards as the service builds them (ranks, places, removable cards,
Next Episode), the widget answer the plugin lists, the commands a skin's
settings send, and the plugin's and Home menu key's side."""
from resources.lib.silokodi import context, plugin, serviceclient
from resources.lib.silokodi import rows as home_cards
from resources.lib.silokodi import service as service_module

SHOW = {'title': 'MobLand', 'episode': 10, 'watchedepisodes': 3, 'art': {}}
EPISODE = {'title': 'Birdland', 'season': 2, 'episode': 5, 'showtitle': 'MobLand', 'art': {}}


class Details(object):
    def get(self, kind, kodi_id):
        return {'details': dict(EPISODE if kind == 'episode' else SHOW)}


def service(items, title='', ranked=()):
    """A Service with just what page_cards and the widget command use: the
    row's items from Silo, its title as Silo last sent it, the ranked rows."""
    host = service_module.Service.__new__(service_module.Service)
    host.details = Details()
    host.ranked = set(ranked)
    host.row_titles = {}
    host.queued = []

    def widget_items(section, library_id=None):
        host.row_titles[(library_id or None, str(section))] = title
        return [dict(item) for item in items]
    host.widget_items = widget_items
    host.series_art = lambda source: ''
    host.enqueue = host.queued.append
    host.home_rows = []
    return host


def shows(count):
    return [{'type': 'tvshow', 'kodi_id': n} for n in range(1, count + 1)]


def test_a_chart_rows_top_ten_have_places_and_a_ranked_row_numbers_every_card():
    host = service(shows(12), 'IMDb Popular Shows', ranked={'7'})
    cards = host.page_cards('home', '7', None)
    assert [c.get('rank') for c in cards] == [str(n) for n in range(1, 13)]
    assert [c.get('place') for c in cards] == [str(n) for n in range(1, 11)] + [None, None]


def test_places_dont_need_the_row_numbered():
    cards = service(shows(3), 'Trending This Week Shows').page_cards('home', '7', None)
    assert [c.get('place') for c in cards] == ['1', '2', '3'] and not any(c.get('rank') for c in cards)


def test_other_rows_have_neither():
    cards = service(shows(3), 'Family Halloween', ranked={'8'}).page_cards('home', '7', None)
    assert not any(c.get('rank') or c.get('place') for c in cards)


def test_a_library_rows_cards_are_never_ranked():
    cards = service(shows(3), 'IMDb Popular Shows', ranked={'7'}).page_cards('movies', '7', '2')
    assert not any(c.get('rank') or c.get('place') for c in cards)


def test_continue_watching_cards_are_removable_and_unstarted_episodes_say_next_episode():
    items = [{'type': 'episode', 'kodi_id': 1, 'dismiss': True, 'next': True},
             {'type': 'tvshow', 'kodi_id': 2}]
    cards = service(items, 'Continue Watching').page_cards('home', '1', None)
    assert cards[0]['dismiss'] == '1' and cards[0]['left'] == home_cards.NEXT_EPISODE
    assert not cards[1].get('dismiss') and not cards[1].get('left')


def test_a_requests_library_title_takes_its_posters_colour_not_its_status_colour():
    # Silo's request card's tint is Available's green: on the hero it washed MobLand green.
    host = service([])
    host.details = type('Tinted', (), {'get': lambda self, kind, kodi_id: {
        'details': dict(SHOW, art={'silotint': 'image://FF2A3B4C/'})}})()
    host.request_cards = lambda row_id: [{'kind': 'tvshow', 'kodi_id': 1, 'tint': 'FF34D399', 'label': 'Available',
                                          'type': 'series', 'year': 2025}]
    card = host.page_cards('requests', 'trending', None)[0]
    assert card['tint'] == 'FF2A3B4C' and card['status.tint'] == 'FF34D399'
    # Home's rows send the poster's colour themselves.
    assert service([{'type': 'tvshow', 'kodi_id': 1, 'tint': 'FF112233'}]).page_cards('home', '7', None)[0]['tint'] \
        == 'FF112233'


def test_the_widget_answer_carries_ranks_places_and_the_title_silo_just_sent():
    host = service(shows(11), 'IMDb Popular Shows', ranked={'7'})
    host.with_details = lambda items: items
    answer = host.command('widget', {'section': '7'})
    assert answer['title'] == 'IMDb Popular Shows'
    assert [i.get('rank') for i in answer['items']] == [str(n) for n in range(1, 12)]
    assert answer['items'][9].get('place') == '10' and 'place' not in answer['items'][10]


def test_a_library_widget_is_never_ranked():
    host = service(shows(3), 'IMDb Popular Shows', ranked={'7'})
    host.with_details = lambda items: items
    answer = host.command('widget', {'section': '7', 'library': '2'})
    assert not any(i.get('rank') or i.get('place') for i in answer['items'])


def test_sections_say_which_rows_are_ranked_and_which_are_wide():
    host = service([])
    host.ranked = {'7'}
    host.home_sections = lambda: [{'id': '7', 'title': 'IMDb Popular Shows', 'type': 'collection'},
                                  {'id': '1', 'title': 'Continue Watching', 'type': 'continue_watching'}]
    sections = host.command('sections', {})['sections']
    assert [(s['ranked'], s['wide']) for s in sections] == [(True, False), (False, True)]


def test_choosing_top_10_rows_republishes_the_layout():
    host = service([])
    host.command('top10', {})
    assert host.queued == ['layout']


class Item(object):
    """A ListItem that remembers its properties."""
    def __init__(self):
        self.properties = {}

    def setProperty(self, key, value):
        self.properties[key] = value

    def getProperty(self, key):
        return self.properties.get(key, '')

    def getVideoInfoTag(self):
        return type('Tag', (), {'getTVShowTitle': lambda self: ''})()


def test_the_plugin_puts_the_marks_on_a_lazy_rows_cards(monkeypatch):
    answer = {'title': 'Continue Watching', 'items': [
        {'type': 'episode', 'kodi_id': 1, 'dismiss': True, 'next': True, 'rank': '1', 'place': '1'},
        {'type': 'tvshow', 'kodi_id': 2}]}
    added = []
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: answer)
    monkeypatch.setattr(plugin, 'library_item', lambda kind, kodi_id, shows, cached: ('url', Item(), False))
    monkeypatch.setattr(plugin.xbmcplugin, 'addDirectoryItem', lambda handle, url, item, isFolder: added.append(item),
                        raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'setContent', lambda *a: None, raising=False)
    plugin.run(['plugin://x/', '1', '?mode=widget&section=1'])
    first, second = (item.properties for item in added)
    assert first['silo.dismiss'] == '1' and first['silo.left'] == home_cards.NEXT_EPISODE
    assert (first['silo.rank'], first['silo.place']) == ('1', '1')
    assert not any(key in second for key in ('silo.dismiss', 'silo.left', 'silo.rank', 'silo.place'))


def test_a_collection_card_carries_its_lasting_backdrop(monkeypatch):
    # Skyline's hero behind the card: the relay's lasting address, not a signed link.
    answer = {'collections': [{'id': '9', 'library': '1', 'title': 'Bond', 'poster': '', 'count': 2,
                               'backdrop': 'https://silo.test/b.webp?sig=1',
                               'hero': 'http://127.0.0.1:57578/art/movie-1/fanart'}]}
    added = []

    class Card(object):
        def __init__(self, label, offscreen=False):
            self.art, self.properties = {}, {}

        def setProperty(self, key, value):
            self.properties[key] = value

        def setArt(self, art):
            self.art = art

        def getVideoInfoTag(self):
            return type('Tag', (), {'setPlot': lambda self, plot: None})()
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: answer)
    monkeypatch.setattr(plugin.xbmcgui, 'ListItem', Card, raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'addDirectoryItem', lambda handle, url, item, isFolder: added.append(item),
                        raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'setContent', lambda *a: None, raising=False)
    monkeypatch.setattr(plugin.xbmcplugin, 'setProperty', lambda *a: None, raising=False)
    plugin.run(['plugin://x/', '1', '?mode=collections&libraries=1'])
    assert added[0].art['fanart'] == 'http://127.0.0.1:57578/art/movie-1/fanart'


def test_shuffle_plays_from_the_collection_skyline_has_open(monkeypatch):
    asked, played = [], []
    folder = 'plugin://plugin.video.kodiconnectforsilo/?mode=widget&section=collection&library=1&collection=9&title=Bond'
    monkeypatch.setattr(plugin.xbmc, 'getInfoLabel', lambda label: folder if 'list.collection' in label else '')
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: asked.append(query) or {'items': [
        {'type': 'movie', 'kodi_id': 4}]})
    from resources.lib.silokodi import shuffle
    monkeypatch.setattr(shuffle, 'from_titles', lambda titles: {'movieid': titles[0]['kodi_id']})
    monkeypatch.setattr(plugin.kodi, 'jsonrpc', lambda method, **params: played.append((method, params)))
    plugin.run(['plugin://x/', '1', '?mode=shuffle&scope=collection'])
    assert asked == [{'timeout': 20, 'section': 'collection', 'library': '1', 'collection': '9'}]
    assert played == [('Player.Open', {'item': {'movieid': 4}, 'options': {'resume': False}})]


def test_the_plugin_sends_the_relays_token(monkeypatch):
    asked = []
    monkeypatch.setattr(plugin.kodi, 'get_property', lambda key: 'secret' if key == 'relay_token' else '')

    class Response(object):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{}'
    monkeypatch.setattr(serviceclient, 'urlopen', lambda url, timeout: asked.append(url) or Response())
    serviceclient.ask_service('command/sync', timeout=1)
    assert asked == ['http://127.0.0.1:%d/command/sync?token=secret' % serviceclient.relay_port()]


def silo_panel(monkeypatch, labels, card):
    """Home's Menu key on a Silo card, with the service's answer card: the side
    panel's properties, the service's questions and Kodi builtins run."""
    from resources.lib.silokodi import options, plugin, serviceclient
    props, asked, ran = {}, [], []
    monkeypatch.setattr(context.xbmc, 'getInfoLabel', lambda label: labels.get(label, ''))
    monkeypatch.setattr(context.xbmc, 'executebuiltin', ran.append)
    monkeypatch.setattr(options.kodi, 'set_property', props.__setitem__)
    monkeypatch.setattr(options.kodi, 'get_property', lambda key: props.get(key, ''))
    monkeypatch.setattr(options.kodi, 'jsonrpc', lambda method, **params: {})
    ask = lambda path, **query: asked.append((path, query)) or (card if path == 'command/card' else {})
    monkeypatch.setattr(plugin, 'ask_service', ask)
    monkeypatch.setattr(serviceclient, 'ask_service', ask)
    monkeypatch.setattr(context, 'ask_service', ask)
    context.home_menu()
    return props, asked, ran


def test_the_home_menu_key_offers_remove_on_a_continue_watching_card(monkeypatch):
    from resources.lib.silokodi import options
    labels = {'ListItem.Property(home.dismiss)': '1', 'ListItem.Property(home.type)': 'episode',
              'ListItem.Property(home.dbid)': '42'}
    props, asked, ran = silo_panel(monkeypatch, labels, {'content_id': 'series-1', 'watchlist': False,
                                                         'rating': 0, 'not_interested': False})
    assert props['opt.1.key'] == 'dismiss' and 'ActivateWindow(%d)' % options.WINDOW in ran
    options.run('1')
    assert asked == [('command/card', {'timeout': 20, 'type': 'episode', 'dbid': '42'}),
                     ('command/dismiss', {'timeout': 20, 'type': 'episode', 'dbid': '42'})]


def test_the_card_menu_marks_a_title_not_interested(monkeypatch):
    from resources.lib.silokodi import options
    labels = {'ListItem.Property(home.type)': 'movie', 'ListItem.Property(home.dbid)': '7'}
    notes = []
    monkeypatch.setattr(context.kodi, 'notify', notes.append)
    props, asked, _ = silo_panel(monkeypatch, labels, {'content_id': 'movie-1', 'watchlist': True, 'rating': 4,
                                                       'not_interested': False})
    # Not on Continue Watching: no Remove; on the watchlist: Remove from Watchlist.
    keys = [props.get('opt.%d.key' % n) for n in range(1, 7)]
    assert keys == ['watchlist_remove', 'rate', 'silo_watched', 'not_interested', '', '']
    options.run('4')
    assert asked[-1] == ('command/not_interested', {'timeout': 20, 'id': 'movie-1', 'on': '1'})
    assert notes


def test_the_home_menu_key_opens_kodis_menu_elsewhere(monkeypatch):
    ran = []
    monkeypatch.setattr(context.xbmc, 'getInfoLabel', lambda label: '')
    monkeypatch.setattr(context.xbmc, 'executebuiltin', ran.append)
    monkeypatch.setattr(context, 'ask_service', lambda *a, **k: (_ for _ in ()).throw(AssertionError('asked')))
    context.home_menu()
    assert ran == ['Action(ContextMenu)']


def test_a_titles_rating_is_silos_1_to_10_or_0_when_unrated():
    from resources.lib.silokodi.api import ApiError, SiloClient

    class Client(SiloClient):
        def __init__(self, answer):
            self.answer, self.sent = answer, []

        def get(self, path, **params):
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

        def request(self, method, path, body=None, **kwargs):
            self.sent.append((method, path, body))
    assert Client({'rating': 8}).rating('movie-1') == 8  # four stars
    assert Client(ApiError(404, 'not_found', 'unrated')).rating('movie-1') == 0
    client = Client({})
    client.rate('movie-1', 9)
    client.rate('movie-1', 0)
    assert client.sent == [('PUT', '/ratings/movie-1', {'rating': 9}), ('DELETE', '/ratings/movie-1', None)]


def test_rate_keeps_the_rating_between_0_and_10():
    host = service([])
    rated = []
    host.client = type('C', (), {'rate': lambda self, item_id, rating: rated.append((item_id, rating))})()
    assert host.command('rate', {'id': 'movie-1', 'rating': '9'}) == {'rating': '9'}  # four and a half stars
    assert host.command('rate', {'id': 'movie-1', 'rating': '12'}) == {'rating': '10'}
    assert host.command('rate', {'id': 'movie-1', 'rating': '0'}) == {'rating': '0'}
    assert rated == [('movie-1', 9), ('movie-1', 10), ('movie-1', 0)]
    assert 'error' in host.command('rate', {'id': 'movie-1', 'rating': 'lots'})


def test_coming_soon_captions():
    from datetime import date
    from resources.lib.silokodi.mapping import coming_caption
    today = date(2026, 11, 1)
    assert coming_caption('2026-11-01', 2, 7, today) == 'Today · S2 E7'
    assert coming_caption('2026-11-02', 1, 3, today) == 'Tomorrow · S1 E3'
    assert coming_caption('2026-11-06', 1, 6, today) == 'Fri 6 Nov · S1 E6'
    assert coming_caption('2026-11-06', None, None, today) == 'Fri 6 Nov' and coming_caption('', 1, 1, today) == ''


def test_coming_soon_is_each_started_shows_next_episode():
    from datetime import date
    host = service([])
    library = {'series-a': 1, 'series-b': 2, 'series-new': 3}
    watched = {1: 4, 2: 1, 3: 0}
    host.db = type('Db', (), {'get': lambda self, content_id: {'kind': 'tvshow', 'kodi_id': library[content_id]}
                              if content_id in library else None})()
    host.details = type('D', (), {'get': lambda self, kind, kodi_id: {'details': {'watchedepisodes': watched[kodi_id]}}})()
    days = [{'date': '2026-11-01', 'items': [
                {'series_id': 'series-a', 'season_number': 2, 'episode_number': 6, 'watched': True},
                {'series_id': 'series-b', 'season_number': 1, 'episode_number': 2, 'local_air_date': '2026-11-01'}]},
            {'date': '2026-11-02', 'items': [
                {'series_id': 'series-a', 'season_number': 2, 'episode_number': 7, 'local_air_date': '2026-11-02'},
                {'series_id': 'series-b', 'season_number': 1, 'episode_number': 3},
                {'series_id': 'series-new', 'season_number': 1, 'episode_number': 1},
                {'series_id': 'not-in-library', 'season_number': 1, 'episode_number': 1}]}]
    asked = []
    host.client = type('C', (), {'calendar': lambda self, start, end: asked.append((start, end)) or days})()
    items = host.coming_soon(today=date(2026, 11, 1))
    assert asked == [('2026-11-01', '2026-11-14')]
    # b's next is today's (a's today episode is watched); a's is tomorrow's; the unstarted show is left out.
    assert [(i['kodi_id'], i['caption']) for i in items] == [(2, 'Today · S1 E2'), (1, 'Tomorrow · S2 E7')]


def test_rotten_tomatoes_score_goes_after_the_default_rating():
    from resources.lib.silokodi import mapping
    item = {'rating_imdb': 7.9, 'rating_tmdb': 7.957, 'rating_rt_critic': 42, 'rating_rt_audience': 94}
    assert mapping.ratings(item) == [('imdb', 7.9, 0), ('themoviedb', 7.957, 0), ('rottentomatoes', 4.2, 0)]
    assert mapping.ratings({'rating_rt_critic': 42}) == []      # never the default on their own


def test_a_score_from_a_few_votes_is_neither_stored_nor_shown():
    from resources.lib.silokodi import mapping
    # Pride and Prejudice (2026): TMDB 1.0 from 10 votes, its only score.
    new = {'rating_tmdb': 1.0, 'rating_sources': [{'source': 'tmdb', 'score': 10, 'votes': 10}],
           'ratings': [{'source': 'tmdb', 'score': 1.0}]}
    assert mapping.ratings(new) == [] and mapping.rating(new) is None
    # Enough votes, or a count Silo doesn't give: kept.
    new['rating_sources'][0]['votes'] = 20
    assert mapping.ratings(new) == [('themoviedb', 1.0, 20)]
    assert mapping.ratings({'rating_tmdb': 6.5}) == [('themoviedb', 6.5, 0)]
    # Only the thin one goes: IMDb's stays the default.
    both = {'rating_imdb': 7.0, 'rating_tmdb': 2.0,
            'rating_sources': [{'source': 'imdb', 'votes': 900}, {'source': 'tmdb', 'votes': 3}]}
    assert mapping.ratings(both) == [('imdb', 7.0, 900)]
    # A library synced before keeps its score; the hero doesn't show it.
    details = {'ratings': {'themoviedb': {'rating': 1.0, 'votes': 10, 'default': True}}}
    assert mapping.skyline_properties('tvshow', details)['silo.rating.tmdb'] == ''
    assert 'silo.rating' not in mapping.skyline_properties('tvshow', details)   # the info line's
    details['ratings']['themoviedb']['votes'] = 590
    assert mapping.skyline_properties('tvshow', details)['silo.rating.tmdb'] == '1.0'
    assert mapping.skyline_properties('tvshow', details)['silo.rating'] == 'TMDB 1.0'
    # A request card: TMDB's vote_count (left out by Silo when 0).
    assert mapping.request_card({'vote_average': 1.0, 'vote_count': 10})['rating'] == 0
    assert mapping.request_card({'vote_average': 6.84, 'vote_count': 800})['rating'] == 6.8
    assert mapping.request_card({'vote_average': 6.84})['rating'] == 6.8


def test_rotten_tomatoes_score_is_a_percentage_for_a_skin():
    from resources.lib.silokodi import mapping
    details = {'ratings': {'imdb': {'rating': 7.9, 'default': True}, 'rottentomatoes': {'rating': 0.0}}}
    assert mapping.skyline_properties('movie', details)['silo.rating.rtcritic'] == '0'
    details['ratings']['rottentomatoes'] = {'rating': 4.2}
    assert mapping.skyline_properties('movie', details)['silo.rating.rtcritic'] == '42'
    assert mapping.skyline_properties('movie', {'ratings': {}})['silo.rating.rtcritic'] == ''


def test_a_slow_row_logs_where_its_time_went(monkeypatch):
    import threading
    from resources.lib.silokodi import commands, service as service_module
    logged = []
    monkeypatch.setattr(commands.kodi, 'log', logged.append)
    monkeypatch.setattr(service_module.time, 'time', iter([0.0, 3.0, 3.0, 5.5]).__next__)

    class Details(object):
        def cached(self, kind, kodi_id):
            return kodi_id == 1

        def get(self, kind, kodi_id):
            return {'details': {}}
    service = service_module.Service.__new__(service_module.Service)
    service.row_timing, service.details = threading.local(), Details()
    service._widget_items = lambda section, library_id=None: [{'type': 'movie', 'kodi_id': 1},
                                                               {'type': 'movie', 'kodi_id': 2}]
    service.ranked, service.row_titles = set(), {}
    commands.handle(service, 'widget', {'section': '42', 'library': '1'})
    assert logged[0] == 'Row 42: 2 items, Silo 3.00 s, library details 2.50 s (1 asked of Kodi)'


def test_an_episode_card_carries_its_own_picture_beside_its_shows():
    card = home_cards.card('episode', dict(EPISODE, art={'thumb': 'still.jpg', 'tvshow.fanart': 'show.jpg'}),
                           landscape='season.jpg')
    assert card['art.landscape'] == 'season.jpg' and card['art.still'] == 'still.jpg'
    assert home_cards.card('tvshow', dict(SHOW, art={'thumb': 'x.jpg'}))['art.still'] == ''


def test_unpausing_a_silo_title_after_a_while_rewinds_a_little(monkeypatch):
    seeks = []
    player = service_module.Player.__new__(service_module.Player)
    player.service = type('S', (), {'playback': type('P', (), {'active': object()})()})()
    player.getTime = lambda: 600.0
    player.seekTime = seeks.append
    monkeypatch.setattr(service_module.kodi, 'setting_int', lambda key: 5 if key == 'unpause_back' else 0)
    clock = [1000.0]
    monkeypatch.setattr(service_module.time, 'time', lambda: clock[0])
    player.onPlayBackPaused()
    clock[0] += 2  # a quick pause: as it was
    player.onPlayBackResumed()
    player.onPlayBackPaused()
    clock[0] += 60
    player.onPlayBackResumed()
    assert seeks == [595.0]
    player.service.playback.active = None  # not a Silo title
    player.onPlayBackPaused()
    clock[0] += 60
    player.onPlayBackResumed()
    assert seeks == [595.0]


def test_the_rate_menu_offers_half_stars_on_silos_1_to_10(monkeypatch):
    shown, asked = [], []

    class Dialog(object):
        def contextmenu(self, labels):
            shown.extend(labels)
            return 1  # four and a half stars

    monkeypatch.setattr(plugin.xbmcgui, 'Dialog', Dialog)
    monkeypatch.setattr(plugin.kodi, 'string', lambda number: '#%d' % number)
    monkeypatch.setattr(plugin, 'ask_service', lambda path, **query: asked.append((path, query)) or {'rating': '9'})
    plugin.rate('movie-1', '8')  # rated four stars
    assert shown[:3] == ['#30185', '★★★★½', '#30186  ✓'] and len(shown) == 11  # ten ratings and Remove
    assert asked == [('command/rate', {'timeout': 10, 'id': 'movie-1', 'rating': '9'})]


def test_an_episode_takes_its_shows_colour():
    # Kodi gives an episode its show's art as tvshow.*: the colour kept with the show.
    details = dict(EPISODE, art={'tvshow.silotint': 'image://FF343B2C/'})
    assert home_cards.card('episode', details)['tint'] == 'FF343B2C'
    assert home_cards.card('episode', details, None, 'FF49342A')['tint'] == 'FF49342A'  # a row's own comes first
