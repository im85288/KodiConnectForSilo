# -*- coding: utf-8 -*-
import re
import socket
import struct
from pathlib import Path

import pytest
import requests

from resources.lib.silokodi import auth, discovery, pairing
from resources.lib.silokodi.store import Store


def _name(name):
    return b''.join(bytes([len(p)]) + p.encode() for p in name.rstrip('.').split('.')) + b'\0'


def _record(name, kind, data):
    return _name(name) + struct.pack('>2HIH', kind, 1, 120, len(data)) + data


def test_an_mdns_answer_gives_the_servers_address_port_and_id():
    instance = 'Silo._silo._tcp.local.'
    host = 'silo-64a806e5-abc123.local.'
    txt = b''.join(bytes([len(item)]) + item for item in (b'v=1', b'id=64a8'))
    answers = [_record(discovery.SERVICE, discovery.PTR, _name(instance)),
               _record(instance, discovery.SRV, struct.pack('>3H', 0, 0, 8090) + _name(host)),
               _record(instance, discovery.TXT, txt),
               _record(host, discovery.A, socket.inet_aton('192.0.2.10'))]
    packet = struct.pack('>6H', 0, 0x8400, 0, len(answers), 0, 0) + b''.join(answers)
    assert discovery.candidates([packet]) == {('192.0.2.10', 8090): '64a8'}


def test_the_query_asks_for_silos_service():
    assert _name(discovery.SERVICE) in discovery.query()


def test_a_server_whose_identity_doesnt_match_its_advertisement_is_left_out(monkeypatch):
    monkeypatch.setattr(discovery, 'listen', lambda seconds: [])
    monkeypatch.setattr(discovery, 'candidates', lambda packets: {('10.0.0.5', 8090): 'right', ('10.0.0.6', 8090): 'right'})

    class Answer(object):
        def __init__(self, data):
            self.data = data

        def json(self):
            return self.data

    def get(url, timeout):
        if url.endswith('/identity'):
            return Answer({'server_id': 'right' if '10.0.0.5' in url else 'other'})
        return Answer({'server_name': 'Silo'})
    assert discovery.servers(get=get) == [('Silo (10.0.0.5)', 'http://10.0.0.5:8090')]


class _Answer(object):
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def test_frames_are_length_prefixed_json_and_split_however_they_arrive():
    data = pairing.frame({'type': 'done'}) + pairing.frame({'type': 'cancel', 'reason': 'x'})
    frames = pairing.Frames()
    assert frames.append(data[:5]) == []
    assert frames.append(data[5:]) == [{'type': 'done', 'v': 1}, {'type': 'cancel', 'reason': 'x', 'v': 1}]


def test_the_advertisement_reads_back_as_silos_pairing_service():
    advertiser = pairing.Advertiser('Kodi (SHIELD)', 'kodi-abc12345', '192.0.2.20', 40123,
                                    {'v': '1', 'name': 'Kodi (SHIELD)', 'id': 'dev-1', 'sid': 's', 'st': 'setup'})
    found = {(name, kind): data for name, kind, data in discovery.records(advertiser.records())}
    instance = 'Kodi (SHIELD)._silopair-roku._tcp.local.'
    assert found[(pairing.SERVICE, discovery.PTR)] == instance
    assert found[(instance, discovery.SRV)] == ('kodi-abc12345.local.', 40123)
    assert found[(instance, discovery.TXT)]['st'] == 'setup' and found[(instance, discovery.TXT)]['id'] == 'dev-1'
    assert found[('kodi-abc12345.local.', discovery.A)] == '192.0.2.20'


def test_only_queries_name_their_questions():
    assert pairing.questions(discovery.query(pairing.SERVICE)) == [pairing.SERVICE.lower()]
    advertiser = pairing.Advertiser('Kodi', 'kodi-1', '10.0.0.2', 1, {})
    assert pairing.questions(advertiser.records()) == []          # a response


def test_an_address_is_used_only_when_its_identity_matches():
    push = {'serverURL': 'https://silo.example/', 'serverIdentity': 'abc',
            'endpoints': [{'url': 'http://10.0.0.5:8090', 'kind': 'public'}]}
    ids = {'https://silo.example': 'other', 'http://10.0.0.5:8090': 'abc'}
    get = lambda url, timeout: _Answer({'server_id': ids[url.split('/api/')[0]]})
    assert pairing.choose_address(push, get) == ('http://10.0.0.5:8090', None)
    ids['http://10.0.0.5:8090'] = 'other'
    assert pairing.choose_address(push, get) == (None, 'identity_mismatch')


def test_a_phone_pairs_kodi_end_to_end():
    import socket
    import threading
    tv, phone = socket.socketpair()
    events = []

    def sign_in(address, on_code):
        on_code('48217730', 'apple pear')
        return None
    receiver = pairing.Receiver('Kodi', 'dev-1', sign_in, events.append,
                                choose=lambda push: ('https://silo.example', None))
    thread = threading.Thread(target=receiver.run, args=(tv,))
    thread.start()
    frames, got = pairing.Frames(), []

    def read_until(kind):
        while not any(m['type'] == kind for m in got):
            got.extend(frames.append(phone.recv(4096)))
    read_until('hello')
    assert got[0]['state'] == 'setup' and got[0]['supportedVersions'] == [1]
    phone.sendall(pairing.frame({'type': 'pushServer', 'serverURL': 'https://silo.example', 'serverName': 'Silo'}))
    read_until('serverResult')
    started = next(m for m in got if m['type'] == 'deviceStarted')
    assert started['userCode'] == '48217730' and started['serverURL'] == 'https://silo.example'
    assert next(m for m in got if m['type'] == 'serverResult')['status'] == 'signedIn'
    phone.sendall(pairing.frame({'type': 'done'}))
    thread.join(5)
    assert receiver.signed_in == 'https://silo.example'
    assert [e[0] for e in events] == ['checking', 'code', 'signed_in']
    tv.close()
    phone.close()


def test_a_failed_sign_in_is_reported_to_the_phone():
    import socket
    import threading
    tv, phone = socket.socketpair()
    receiver = pairing.Receiver('Kodi', 'dev-1', lambda address, on_code: 'denied',
                                choose=lambda push: ('https://silo.example', None))
    thread = threading.Thread(target=receiver.run, args=(tv,))
    thread.start()
    frames, got = pairing.Frames(), []
    phone.sendall(pairing.frame({'type': 'pushServer', 'serverURL': 'https://silo.example'}))
    while not any(m['type'] == 'serverResult' for m in got):
        got.extend(frames.append(phone.recv(4096)))
    result = next(m for m in got if m['type'] == 'serverResult')
    assert result['status'] == 'failed' and result['error'] == 'denied'
    phone.sendall(pairing.frame({'type': 'cancel', 'reason': 'user'}))
    thread.join(5)
    assert receiver.signed_in is None
    tv.close()
    phone.close()


# ----- a sign-in that fails leaves the one there was -----

TOKENS = {'access_token': 'new', 'refresh_token': 'new-r', 'expires_in': 900, 'user': {'id': 'u2', 'username': 'two'}}


class _Silo(object):
    """A SiloClient whose server answers as told."""
    answer = None  # what device_start raises, or the poll's answer

    def __init__(self, store, *args, **kwargs):
        self.store, self.asked = store, []
        _Silo.last = self

    @property
    def server_url(self):
        return self.store.get('server_url')

    def device_start(self):
        self.asked.append(self.server_url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return {'device_code': 'd', 'user_code': '12345678', 'interval': 0, 'expires_in': 60}

    def device_poll(self, code):
        return self.answer

    def device_cancel(self, code):
        pass

    def save_tokens(self, tokens):
        self.store.update(access_token=tokens['access_token'], refresh_token=tokens['refresh_token'], access_expires_at=1)

    def profiles(self):
        assert self.store.get('access_token') == 'new'
        return [{'id': 'p2', 'name': 'Two'}]


@pytest.fixture
def signing_in(monkeypatch):
    monkeypatch.setattr(auth, 'SiloClient', _Silo)
    monkeypatch.setattr(auth.discovery, 'servers', lambda: [])
    monkeypatch.setattr(auth, 'choose_server', lambda found: 'type')
    monkeypatch.setattr(auth, 'ask_server', lambda store: 'https://other.example')
    monkeypatch.setattr(auth.kodi, 'string', lambda number: '%s %s')
    monkeypatch.setattr(auth.xbmc, 'Monitor', type('Monitor', (), {'waitForAbort': lambda self, seconds=0: False}))
    monkeypatch.setattr(auth.xbmcgui, 'DialogProgress', type('Dialog', (), {
        'create': lambda *a: None, 'update': lambda *a: None, 'close': lambda *a: None, 'iscanceled': lambda self: False}))


def test_a_failed_sign_in_leaves_the_working_one_alone(signing_in, tmp_path):
    store = Store(str(tmp_path))
    store.update(server_url='https://silo.example', access_token='a', refresh_token='r', profile_id='p1')
    before = dict(store._data)
    for answer in (requests.ConnectionError('no answer'), {'status': 'denied'}, {'status': 'expired'}):
        _Silo.answer = answer
        assert not auth.sign_in(store)
        assert _Silo.last.asked == ['https://other.example']
        assert Store(str(tmp_path))._data == before == store._data


def test_a_sign_in_silo_approves_replaces_the_old_one(signing_in, tmp_path):
    store = Store(str(tmp_path))
    store.update(server_url='https://silo.example', access_token='a', refresh_token='r', profile_id='p1')
    _Silo.answer = {'status': 'approved', 'tokens': TOKENS}
    assert auth.sign_in(store)
    kept = Store(str(tmp_path))
    assert [kept.get(key) for key in ('server_url', 'access_token', 'refresh_token', 'user_id', 'profile_id')] == \
        ['https://other.example', 'new', 'new-r', 'u2', 'p2']


def test_the_services_fresh_tokens_survive_a_failed_sign_in(signing_in, tmp_path):
    store = Store(str(tmp_path))
    store.update(server_url='https://silo.example', access_token='a', refresh_token='r', profile_id='p1')
    service = Store(str(tmp_path))
    service.update(access_token='fresh', refresh_token='fresh-r')  # while the viewer typed
    store._mtime = 0  # whatever the disk's clock makes of two writes at once
    _Silo.answer = requests.ConnectionError('no answer')
    assert not auth.sign_in(store)
    assert Store(str(tmp_path)).get('refresh_token') == 'fresh-r'


def test_a_first_address_that_fails_is_offered_again(signing_in, tmp_path, monkeypatch):
    store = Store(str(tmp_path))
    _Silo.answer = requests.ConnectionError('no answer')
    assert not auth.sign_in(store)
    monkeypatch.undo()
    offered = []
    monkeypatch.setattr(auth.xbmcgui, 'Dialog', type('Dialog', (), {
        'input': lambda self, heading, text: offered.append(text) or ''}))
    kept = Store(str(tmp_path))
    assert auth.ask_server(kept) is None and offered == ['https://other.example']
    assert kept.get('server_url') is None and kept.get('device_id') == store.get('device_id')


def test_the_code_is_on_the_dialogs_first_line(signing_in, tmp_path, monkeypatch):
    strings = (Path(__file__).parent.parent / 'resources/language/resource.language.en_gb/strings.po').read_text('utf-8')
    monkeypatch.setattr(auth.kodi, 'string', lambda number: re.search(r'"#%d"\nmsgid "(.*)"' % number, strings).group(1))
    shown = []
    monkeypatch.setattr(auth.xbmcgui.DialogProgress, 'create', lambda self, heading, text: shown.append(text))
    _Silo.answer = {'status': 'approved', 'tokens': TOKENS}
    assert auth.sign_in(Store(str(tmp_path)))
    lines = shown[0].split('[CR]')
    assert '1234-5678' in lines[0] and 'https://other.example/activate' in lines[-1]
