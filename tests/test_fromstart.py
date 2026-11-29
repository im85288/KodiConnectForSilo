from resources.lib.silokodi import fromstart

SHOWS = [{'start': 1000, 'end': 2000, 'title': 'Match', 'broadcastid': 7},
         {'start': 2000, 'end': 3000, 'title': 'Next', 'broadcastid': 8}]


def test_the_programme_on_now_or_by_its_start():
    assert fromstart.programme(SHOWS, now=1500)['title'] == 'Match'
    assert fromstart.programme(SHOWS, start=2030, now=1500)['title'] == 'Next'
    assert fromstart.programme(SHOWS, start=5000, now=1500) is None


def setup(monkeypatch, archive, bbc, episode):
    played, notices = [], []
    channel = {'channelid': 1, 'label': 'BBC One' if bbc else 'Sky Sports Main Event', 'hasarchive': archive}
    monkeypatch.setattr(fromstart.banner, 'shown_channel', lambda name: channel)
    monkeypatch.setattr(fromstart.banner, 'broadcasts', lambda ch, now=None: SHOWS)
    monkeypatch.setattr(fromstart.kodi, 'jsonrpc', lambda method, **params: played.append(('catchup', params)))
    monkeypatch.setattr(fromstart.kodi, 'notify', lambda text: notices.append(text))
    from resources.lib.silokodi import iplayer
    monkeypatch.setattr(iplayer, 'installed', lambda: True)
    monkeypatch.setattr(iplayer, 'find_episode', lambda name, start: episode)
    monkeypatch.setattr(iplayer, 'play', lambda path: played.append(('iplayer', path)))
    return channel, played, notices


def test_a_bbc_programme_plays_from_iplayer_first(monkeypatch):
    _, played, _ = setup(monkeypatch, archive=True, bbc=True, episode=('m001', 'Match', '', ''))
    assert fromstart.play('BBC One', now=1500) and played[0][0] == 'iplayer' and 'm001' in played[0][1]


def test_not_on_iplayer_the_providers_catch_up(monkeypatch):
    _, played, _ = setup(monkeypatch, archive=True, bbc=True, episode=None)
    assert fromstart.play('BBC One', now=1500) and played == [('catchup', {'item': {'broadcastid': 7}})]


def test_other_channels_from_catch_up_or_not_at_all(monkeypatch):
    _, played, _ = setup(monkeypatch, archive=True, bbc=False, episode=None)
    assert fromstart.play('Sky Sports Main Event', now=1500) and played[0][0] == 'catchup'
    _, played, notices = setup(monkeypatch, archive=False, bbc=False, episode=None)
    assert not fromstart.play('Sky Sports Main Event', now=1500) and not played and notices


def test_a_programme_not_started_isnt_played(monkeypatch):
    _, played, notices = setup(monkeypatch, archive=True, bbc=False, episode=None)
    assert not fromstart.play('Sky Sports Main Event', start=2000, now=1500) and not played and notices


def test_menu_on_a_channel_card_starts_it_from_the_beginning(monkeypatch):
    from resources.lib.silokodi import context
    played, asked = [], []
    monkeypatch.setattr(context.kodi, 'jsonrpc', lambda method, **params: {
        'channeldetails': {'channelid': 3, 'label': 'BBC Two', 'hasarchive': True}})
    monkeypatch.setattr(fromstart, 'play', lambda name, start=None, now=None: played.append(name) or True)

    class Dialog(object):
        def contextmenu(self, options):
            asked.append(options)
            return 0
    monkeypatch.setattr(context.xbmcgui, 'Dialog', Dialog, raising=False)
    monkeypatch.setattr(context.kodi, 'string', lambda number: str(number))
    assert context.tv_card_menu('3') and played == ['BBC Two'] and asked == [['30264']]  # a pop-up first
    assert context.tv_card_menu('3', recent='3') and played == ['BBC Two', 'BBC Two']
    assert asked[-1] == ['30264', '30168']  # a Recent card: with Remove
