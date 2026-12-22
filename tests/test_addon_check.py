# -*- coding: utf-8 -*-
""".github/addon_check.py: Kodi's add-on lists, from an address that refuses quick asks and mirrors that may fail."""
import gzip
import importlib.util
import os
import urllib.request

import pytest

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.github', 'addon_check.py')
GOOD, OLDER = gzip.compress(b'<addons><addon id="a"/></addons>'), gzip.compress(b'<addons><addon id="b"/></addons>')
VERSIONS = ['matrix', 'nexus', 'omega']


class Net(object):
    """Kodi's address, giving these mirrors in turn (None: refused), and what each has: {version: file}, or all good."""

    def __init__(self, *mirrors):
        self.mirrors, self.asked, self.got, self.now = list(mirrors), [], [], 0

    def find(self, address):
        self.asked.append((self.now, address))
        mirror = self.mirrors[min(len(self.asked), len(self.mirrors)) - 1]
        self.at = mirror
        return None if mirror is None else address.replace('kodi.example', 'mirror.example/pub')

    def get(self, addresses):
        """As curl: stops at the first that doesn't come (None)."""
        given = {}
        for version, address in addresses.items():
            assert address == 'http://mirror.example/pub/%s/addons.xml.gz' % version
            self.got.append(version)
            self.now += 1
            if self.at.get(version, GOOD) is None:
                break
            given[version] = self.at.get(version, GOOD)
        return given

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def fetch(tmp_path):
    spec = importlib.util.spec_from_file_location('addon_check', PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def run(net):
        said = module.fetch(VERSIONS, 'omega', 'http://kodi.example/{branch}/addons.xml.gz', str(tmp_path), net.find,
                            net.get, lambda: net.now, net.sleep)
        address = module.serve(str(tmp_path))  # as the checker gets them
        return said, {v: urllib.request.urlopen(address.format(branch=v)).read() for v in VERSIONS}
    run.module, run.folder = module, tmp_path
    return run


def test_one_ask_gives_every_list(fetch):
    net = Net({})
    said, lists = fetch(net)
    assert set(lists.values()) == {GOOD} and len(net.asked) == 1 and len(said) == 1
    assert net.got[0] == 'omega'  # the one checked first


def test_refusals_and_a_bad_mirror_are_asked_again_after_a_pause(fetch):
    net = Net(None, None, {'omega': None}, {'matrix': GOOD[:20]}, {})
    said, lists = fetch(net)
    assert set(lists.values()) == {GOOD} and len(net.asked) == 5 and len(said) == 1
    times = [at for at, _ in net.asked]
    assert all(b - a >= fetch.module.PAUSE for a, b in zip(times, times[1:]))


def test_a_list_no_mirror_has_holds_up_neither_the_rest_nor_the_check(fetch):
    net = Net({'matrix': b'<html>404</html>'})
    said, lists = fetch(net)
    assert (lists['omega'], lists['nexus']) == (GOOD, GOOD) and gzip.decompress(lists['matrix']) == b'<addons/>'
    assert len(net.asked) <= fetch.module.ROUNDS and "matrix's list: taken as empty" in said[1]
    assert not (fetch.folder / 'matrix.xml.gz').exists()  # never kept, to pass for a copy when matrix is checked


def test_the_last_copy_stands_in_when_nothing_answers(fetch):
    for version in VERSIONS:
        (fetch.folder / (version + '.xml.gz')).write_bytes(OLDER)
    net = Net(None)
    said, lists = fetch(net)
    assert set(lists.values()) == {OLDER} and len(said) == 4 and 'last copy' in said[1]
    assert net.now <= fetch.module.TOTAL + fetch.module.PAUSE


def test_no_list_for_the_version_checked_stops_it(fetch):
    with pytest.raises(SystemExit, match="Kodi omega's list, and there is no earlier copy"):
        fetch(Net(None))
