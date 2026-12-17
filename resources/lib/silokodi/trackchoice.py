# -*- coding: utf-8 -*-
"""An info page's Audio and Subtitles buttons, as Silo's Apple TV app has
them: pick a track before playing, from the file Play would start.

A choice is kept on the Silo server, as Silo's apps keep it (audio-prefs
and subtitle-prefs): for an episode or a show under its series, so one
choice covers the series; for a film under its own id. Auto deletes it,
so the profile's languages apply again. Playback then puts the choice on:
Silo folds a saved audio choice into the title's effective audio track,
which Kodi switches to (playeraudio), and a saved subtitle choice is
matched to Kodi's tracks by language and flags (subtitleprefs.pick).

Functions here are pure: the service's commands fetch and store."""
import re

from . import mapping, subtitleprefs

AUTO, OFF = 'auto', 'off'

# What a track's title says that its label already does, as Silo's Apple TV
# app strips it (TrackLabels.swift): codec names and descriptions (Silo
# titles an untitled stream with ffprobe's, "ATSC A/52B (AC-3, E-AC-3)"),
# layouts, rates; and a demuxer's "Track 2".
TECHNICAL = re.compile(
    r'(?<![0-9])(?<![0-9]\.)(?:\d\.\d(?:\.\d)?(?:\s?ch)?|\d+\s?ch(?:annels?)?)(?![0-9a-z])'
    r'|(?<![0-9a-z.])\d+(?:[.,]\d+)?[\s-]?(?:[km]?(?:bps|b/s|bit/s)|k?hz|bits?)(?![a-z])'
    r'|\b(?:atsc|a/52[ab]?|he-?aac(?:[\s-]?v2)?|aac[\s-]?lc|aac\s+latm|e?-?ac-?3|ec-?3|true[\s-]?hd|aac|flac|alac'
    r'|opus|vorbis|mp[23]|l?pcm(?:_[a-z0-9]+)?|dd\+?|ddp|stereo|mono|surround|dolby|digital(?:\s*plus)?|dca|mlp|atmos|joc'
    r'|advanced\s+audio\s+coding(?:\s+latm\s+syntax)?|coherent\s+acoustics|(?:free|apple)\s+lossless\s+audio\s+codec'
    r'|mpeg\s+audio\s+layer\s+\d|meridian\s+lossless\s+packing'
    r'|dts(?:-?hd)?(?:[\s:._-]*(?:ma|master\s+audio|hra?|high\s+resolution(?:\s+audio)?|es|x))?)(?![a-z])',
    re.IGNORECASE)
EMPTY_BRACKETS = re.compile(r'\([^\w]*\)|\[[^\w]*\]|(?<=\()[\s,]+|[\s,]+(?=\))')
# Subtitle formats as people know them.
SUBTITLE_CODECS = {'hdmv_pgs_subtitle': 'PGS', 'pgssub': 'PGS', 'subrip': 'SRT', 'srt': 'SRT', 'ass': 'ASS',
                   'ssa': 'SSA', 'dvd_subtitle': 'VobSub', 'dvdsub': 'VobSub', 'webvtt': 'WebVTT', 'vtt': 'WebVTT',
                   'mov_text': 'Text', 'text': 'Text', 'dvb_subtitle': 'DVB', 'eia_608': 'CC', 'cc_dec': 'CC'}
DEMUXER_NAME = re.compile(r'^(?:audio\s+)?track\s*\d+$', re.IGNORECASE)


def pref_key(item):
    """Where Silo keeps a title's choice: an episode's series, else the title."""
    if item.get('type') == 'episode' and item.get('series_id'):
        return item['series_id']
    return item.get('content_id') or ''


def audio_label(track):
    """'English · TRUEHD · 7.1', as the info page's Audio line names it."""
    codec = (track.get('codec') or '').lower()
    said = ' '.join(track.get(key) or '' for key in ('profile', 'title', 'embedded_title')).lower()
    if 'atmos' in said or re.search(r'\bjoc\b', said):
        codec = {'truehd': 'truehd_atmos', 'eac3': 'eac3_ddp_atmos'}.get(codec, codec)
    name = mapping.AUDIO_LINE.get(codec) or mapping.AUDIO_CODECS.get(codec, codec.upper())
    parts = [mapping.language_name(track.get('language')), name,
             mapping.CHANNEL_LAYOUTS.get(track.get('channels') or 0, '')]
    return ' · '.join(part for part in parts if part)


def subtitle_label(track):
    """'English', 'English · SDH', 'English · Forced'."""
    parts = [mapping.language_name(track.get('language')) or 'Unknown']
    if track.get('forced'):
        parts.append('Forced')
    if track.get('hearing_impaired'):
        parts.append('SDH')
    return ' · '.join(parts)


def subtitle_index(track):
    """The stream index Silo's apps select a subtitle by: Silo leaves out an
    embedded track's index 0; a sidecar without one can't be chosen."""
    if track.get('index') is not None:
        return track['index']
    return None if track.get('external') else 0


def _detail(track, label, audio=False):
    """A track's second line: its own title, when it says more than the label
    (an audio title without its technical words, as Silo's apps show it)."""
    title = (track.get('title') or track.get('embedded_title') or '').strip()
    if audio and title:
        title = EMPTY_BRACKETS.sub('', TECHNICAL.sub(' ', title))
        title = ' '.join(title.replace('()', ' ').replace('[]', ' ').split()).strip(' -·,/|:')
        letters = sum(ch.isalpha() for ch in title)
        if letters < 2 or DEMUXER_NAME.match(title):
            return ''
    if not title or title.lower() in (label.lower(), mapping.language_name(track.get('language')).lower()):
        return ''
    return title


def audio_options(version, pref):
    """(options, current) for the Audio list: Auto first, then each track.
    An option is {'id', 'label', 'detail'}; current is the chosen id."""
    tracks = version.get('audio_tracks') or []
    auto_detail = 'Your Silo profile\'s language'
    effective = version.get('effective_audio_track_index')
    if not pref and isinstance(effective, int) and 0 <= effective < len(tracks):
        auto_detail = 'Now ' + audio_label(tracks[effective])
    options = [{'id': AUTO, 'label': 'Auto', 'detail': auto_detail}]
    for ordinal, track in enumerate(tracks):
        label = audio_label(track)
        options.append({'id': str(ordinal), 'label': label, 'detail': _detail(track, label, audio=True)})
    return options, _audio_current(tracks, pref)


def _audio_current(tracks, pref):
    if not pref:
        return AUTO
    index = pref.get('audio_track_index')
    if isinstance(index, int) and 0 <= index < len(tracks):
        return str(index)
    language = subtitleprefs.language_key(pref.get('audio_language'))
    same = [n for n, t in enumerate(tracks) if subtitleprefs.language_key(t.get('language')) == language]
    return str(same[0]) if same else AUTO


def subtitle_options(version, pref):
    """(options, current) for the Subtitles list: Auto, Off, then each
    track that can be chosen."""
    options = [{'id': AUTO, 'label': 'Auto', 'detail': 'As your Silo profile sets subtitles'},
               {'id': OFF, 'label': 'Off', 'detail': ''}]
    for track in version.get('subtitle_tracks') or []:
        index = subtitle_index(track)
        if index is None:
            continue
        label = subtitle_label(track)
        codec = (track.get('codec') or '').lower()
        detail = ' · '.join(part for part in (_detail(track, label), SUBTITLE_CODECS.get(codec, codec.upper()),
                                              'External' if track.get('external') else '') if part)
        options.append({'id': str(index), 'label': label, 'detail': detail})
    return options, _subtitle_current(version.get('subtitle_tracks') or [], pref)


def _subtitle_current(tracks, pref):
    if not pref:
        return AUTO
    if pref.get('subtitle_mode') == 'off' or pref.get('subtitle_track_index') == -1:
        return OFF
    signature = pref.get('track_signature') or {}
    wanted = subtitleprefs.language_key(pref.get('subtitle_language') or signature.get('language'))
    same = [t for t in tracks if subtitle_index(t) is not None
            and subtitleprefs.language_key(t.get('language')) == wanted]
    if not same:
        return AUTO

    def likeness(track):
        return ((subtitle_index(track) == pref.get('subtitle_track_index')) * 8
                + (bool(track.get('forced')) == bool(signature.get('forced'))) * 4
                + (bool(track.get('hearing_impaired')) == bool(signature.get('hearing_impaired'))) * 2)
    return str(subtitle_index(max(same, key=likeness)))


def audio_body(version, choice):
    """The audio-prefs body for track ordinal choice, or None (Auto, or no such track)."""
    tracks = version.get('audio_tracks') or []
    if not str(choice).isdigit() or not 0 <= int(choice) < len(tracks):
        return None
    track = tracks[int(choice)]
    return {'audio_track_index': int(choice), 'audio_language': track.get('language') or '',
            'track_signature': {'language': track.get('language') or '', 'title': track.get('title') or '',
                                'embedded_title': track.get('embedded_title') or '',
                                'codec': track.get('codec') or '', 'layout': track.get('layout') or '',
                                'channels': track.get('channels') or 0, 'default': bool(track.get('default'))}}


def subtitle_body(version, choice):
    """The subtitle-prefs body for choice (Off, or a track's index), or None (Auto)."""
    if choice == OFF:
        return {'subtitle_language': '', 'subtitle_track_index': -1, 'external_subtitle_path': '',
                'subtitle_mode': 'off'}
    for track in version.get('subtitle_tracks') or []:
        if subtitle_index(track) is not None and str(subtitle_index(track)) == str(choice):
            return {'subtitle_language': track.get('language') or '', 'subtitle_track_index': subtitle_index(track),
                    'external_subtitle_path': (track.get('file_name') or '') if track.get('external') else '',
                    'subtitle_mode': 'always',
                    'track_signature': {'source': 'external' if track.get('external') else 'embedded',
                                        'language': track.get('language') or '', 'codec': track.get('codec') or '',
                                        'label': track.get('title') or track.get('embedded_title') or '',
                                        'forced': bool(track.get('forced')),
                                        'hearing_impaired': bool(track.get('hearing_impaired'))}}
    return None


def line(options, current):
    """The info line's text for a choice: the chosen option's label, '' for Auto."""
    if current == AUTO:
        return ''
    return next((option['label'] for option in options if option['id'] == current), '')
