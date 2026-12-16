"""The Requests page's Studios, Networks and Genres tiles' pictures (service.brand_pictures_for)."""
import threading
import time

import requests

from resources.lib.silokodi import mapping
from resources.lib.silokodi import service as service_module


class Db:
    def __init__(self, saved=None):
        self.values = {service_module.BRAND_PICTURES_KEY: saved} if saved is not None else {}

    def meta(self, key, default=None):
        return self.values.get(key, default)

    def set_meta(self, key, value):
        self.values[key] = {k: list(v) for k, v in value.items()}


class Client:
    def __init__(self, delay=0.0, fail=()):
        self.asked, self.delay, self.fail = [], delay, set(fail)
        self.lock, self.running, self.most = threading.Lock(), 0, 0

    def discover_browse(self, kind, slug, media_type=None):
        with self.lock:
            self.asked.append((kind, slug))
            self.running += 1
            self.most = max(self.most, self.running)
        time.sleep(self.delay)
        with self.lock:
            self.running -= 1
        if slug in self.fail:
            raise requests.ConnectionError('down')
        return [{'title': 'No art'}, {'backdrop_path': '/%s.jpg' % slug, 'poster_thumbhash': ''}]


def make(db, client):
    svc = service_module.Service.__new__(service_module.Service)
    svc.db, svc.client = db, client
    svc.brand_pictures, svc.brand_lock = None, threading.Lock()
    return svc


def items(*slugs):
    return [{'slug': slug} for slug in slugs]


def test_each_tile_gets_its_most_popular_titles_backdrop():
    svc = make(Db(), Client())
    pictures = svc.brand_pictures_for('network', items('bbc', 'hbo'))
    assert [p['backdrop'] for p in pictures] == [mapping.TMDB_IMAGES + 'w1280/bbc.jpg',
                                                 mapping.TMDB_IMAGES + 'w1280/hbo.jpg']


def test_pictures_are_kept_across_a_restart():
    db = Db()
    make(db, Client()).brand_pictures_for('network', items('bbc', 'hbo'))
    client = Client()
    pictures = make(db, client).brand_pictures_for('network', items('bbc', 'hbo'))  # a new service: Kodi restarted
    assert client.asked == []
    assert pictures[0]['backdrop'].endswith('/bbc.jpg')


def test_a_day_old_picture_is_asked_again():
    old = time.time() - service_module.BRAND_PICTURE_FOR - 1
    client = Client()
    make(Db({'network:bbc': [old, {'backdrop': 'old', 'tint': ''}]}), client).brand_pictures_for('network', items('bbc'))
    assert client.asked == [('network', 'bbc')]


def test_missing_pictures_are_asked_together():
    client = Client(delay=0.2)
    started = time.time()
    make(Db(), client).brand_pictures_for('network', items(*('n%d' % i for i in range(10))))
    assert client.most == service_module.BRAND_WORKERS
    assert time.time() - started < 1.0  # ten at 0.2 s each, five at a time: about 0.4 s, not 2 s


def test_silo_not_answering_keeps_the_old_picture_and_asks_again_next_time():
    old = time.time() - service_module.BRAND_PICTURE_FOR - 1
    db = Db({'network:bbc': [old, {'backdrop': 'old', 'tint': ''}]})
    svc = make(db, Client(fail={'bbc', 'hbo'}))
    pictures = svc.brand_pictures_for('network', items('bbc', 'hbo'))
    assert [p['backdrop'] for p in pictures] == ['old', '']
    assert 'network:hbo' not in db.values[service_module.BRAND_PICTURES_KEY]
    client = Client()
    svc.client = client
    svc.brand_pictures_for('network', items('bbc', 'hbo'))
    assert sorted(client.asked) == [('network', 'bbc'), ('network', 'hbo')]
