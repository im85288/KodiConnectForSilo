# -*- coding: utf-8 -*-
from resources.lib.silokodi import catchup

LINE = ('#EXTINF:-1 tvg-id="SkySports.uk" catchup="default" catchup-days="2" '
        'catchup-source="https://host.example/live/user1/pass2/369613.ts?utc={utc}&lutc=${end}",Sky Sports')


def test_a_live_address_catch_up_becomes_the_providers_archive():
    text, count = catchup.rewrite(LINE + '\nhttps://host.example/live/user1/pass2/369613.ts\n')
    assert count == 1
    assert ('catchup-source="https://host.example/streaming/timeshift.php?username=user1&password=pass2'
            '&stream=369613&start={Y}-{m}-{d}:{H}-{M}&duration={duration:60}"') in text
    assert text.endswith('\nhttps://host.example/live/user1/pass2/369613.ts\n')   # the live address stays
    assert catchup.rewrite(text) == (text, 0)                                     # once only


def test_live_stream_modes_become_timeshift_so_any_channel_pauses():
    text = '#KODIPROP:inputstream.ffmpegdirect.stream_mode=live\n#EXTINF:-1,Sky News\nhttps://host.example/x.ts\n'
    rewritten, count = catchup.rewrite(text)
    assert count == 1 and 'stream_mode=timeshift' in rewritten and 'stream_mode=live' not in rewritten
    assert catchup.rewrite(rewritten) == (rewritten, 0)


def test_the_playlists_come_from_iptv_simples_local_instances(tmp_path):
    folder = tmp_path / 'pvr.iptvsimple'
    folder.mkdir()
    (folder / 'instance-settings-1.xml').write_text(
        '<settings><setting id="m3uPathType" default="true">1</setting><setting id="m3uPath">/x.m3u</setting></settings>')
    (folder / 'instance-settings-31.xml').write_text(
        '<settings><setting id="m3uPathType">0</setting><setting id="m3uPath">/data/live.m3u8</setting></settings>')
    assert catchup.playlists(str(tmp_path)) == ['/data/live.m3u8']


def test_uhd_channels_let_their_audio_through():
    text = ('#EXTINF:-1 tvg-id="a" group-title="EN | 4K UHD",UK: TNT Sports Ultimate 4K\nhttps://h/1.ts\n'
            '#EXTINF:-1 tvg-id="b" group-title="UK | Sky Sports",Sky Sports Main Event UHD\nhttps://h/2.ts\n'
            '#EXTINF:-1 tvg-id="c" tvg-logo="https://h/UHDlogo.png" group-title="UK | Sky Sports",Sky Sports News\n'
            'https://h/3.ts\n'
            '#EXTINF:-1 realtime="false" tvg-id="d" group-title="EN | 4K UHD",Already\nhttps://h/4.ts\n')
    rewritten, count = catchup.rewrite(text)
    assert count == 2
    assert '#EXTINF:-1 realtime="false" tvg-id="a"' in rewritten and '#EXTINF:-1 realtime="false" tvg-id="b"' in rewritten
    assert '#EXTINF:-1 tvg-id="c"' in rewritten                  # UHD only in its logo's address
    assert rewritten.count('realtime=') == 3                      # the tagged one isn't tagged twice
    assert catchup.rewrite(rewritten) == (rewritten, 0)


def test_a_seek_lands_on_a_whole_minute_in_its_direction():
    from resources.lib.silokodi.catchup import minute_step
    assert minute_step(30, '8:01:47') == 73      # to 08:03:00, at least 30 s on
    assert minute_step(30, '8:03:00') == 60
    assert minute_step(-10, '8:01:47') == -47    # back to 08:01:00
    assert minute_step(-10, '8:01:05') == -65    # at least 10 s back: 08:00:00
    assert minute_step(-10, '8:01:00') == -60
    assert minute_step(300, '8:01:13') == 347    # held: 5 minutes on, to 08:07:00
    assert minute_step(-300, '8:01:13') == -313  # held: back to 07:56:00
    assert minute_step(30, '') == 30             # position unknown: as asked


def test_the_bars_target_moves_a_minute_a_press_five_when_quick():
    from resources.lib.silokodi.catchup import scrub_target, clock_seconds, clock_text
    duration = 9000  # 2:30:00
    assert scrub_target(None, 1616, duration, 16846, 1, 1) == 1620      # 26:56 -> 27:00
    assert scrub_target(1680, 1616, duration, 16846, 1, 5) == 1980      # quick: five minutes
    assert scrub_target(60, 1616, duration, 16846, -1, 1) == 0          # not before the start
    assert scrub_target(8940, 1616, duration, 16846, 1, 9) == 9000      # not past the end
    assert scrub_target(1680, 1616, duration, 120, 1, 9) == 1680        # not past live (27:56)
    assert clock_seconds('26:56') == 1616 and clock_seconds('1:02:30') == 3750 and clock_seconds('') is None
    assert clock_text(1620) == '27:00' and clock_text(3750) == '1:02:30'


def test_the_bars_seek_lands_on_a_whole_minute():
    from resources.lib.silokodi.catchup import scrub_seek_by
    assert scrub_seek_by(2460, 1616, '8:26:56') == 844      # 26:56 -> 41:00, 08:41:00
    assert scrub_seek_by(2460, 1616, '8:27:20') == 820      # programme started 08:00:24: to 08:41:00
