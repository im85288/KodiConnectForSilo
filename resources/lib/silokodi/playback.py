# -*- coding: utf-8 -*-
"""Silo playback protocol v3 for Kodi's player.

The service starts each session (it owns the sign-in tokens), reports
progress while Kodi plays and stops the session when Kodi does. Silo's media
routes need the sign-in header, so Kodi opens them through the service's
loopback relay, which adds a fresh token to each request. With direct paths
on, a file Kodi can open itself plays without a session (DirectSession).
"""
import json
import platform
import re
import threading
import time
import uuid

import requests

from . import fileio, mapping, subtitleprefs, upnext
from .api import ApiError

PROTOCOL = 3
HLS_DELIVERIES = ('server_remux_hls', 'server_transcode_hls')
PLAYABLE_DELIVERIES = ('original_http',) + HLS_DELIVERIES
PROGRESS_INTERVAL = 10
# Silo ends a session left paused past its timeout (silo-server #5180, 15
# minutes by default). Saying the add-on handles that gets the end its own
# code, so a resume can pick up again (PlaybackManager.on_tick).
CLIENT_FEATURES = ['paused_timeout_v1']
PAUSED_TIMEOUT = 'playback_session_paused_timeout'

# Kodi's FFmpeg decodes all of these in software on every platform.
VIDEO_CODECS = ['h264', 'hevc', 'av1', 'vp9', 'vp8', 'mpeg4', 'mpeg2video', 'vc1', 'wmv3']
AUDIO_CODECS = ['aac', 'ac3', 'eac3', 'truehd', 'dts', 'flac', 'alac', 'mp3', 'mp2', 'opus', 'vorbis',
                'pcm_s16le', 'pcm_s24le', 'wmav2', 'wmapro']
CONTAINERS = ['mkv', 'matroska', 'mp4', 'mov', 'avi', 'mpegts', 'ts', 'm2ts', 'webm', 'wmv', 'flv', 'ogg', 'mpeg']
HLS_VIDEO_CODECS = ['h264', 'hevc']
HLS_AUDIO_CODECS = ['aac', 'ac3', 'eac3', 'mp3', 'flac', 'opus']

# Settings value -> what the display can show.
DYNAMIC_RANGE = {
    'sdr': {'hdr10': False, 'hdr10_plus': False, 'hlg': False, 'dolby_vision_profiles': []},
    'hdr10': {'hdr10': True, 'hdr10_plus': False, 'hlg': True, 'dolby_vision_profiles': []},
    'dv': {'hdr10': True, 'hdr10_plus': True, 'hlg': True, 'dolby_vision_profiles': [5, 8]},
    # Kodi 21 on an NVIDIA SHIELD plays profile 7 (UHD Blu-ray) files itself.
    # Without this Silo strips them to HDR10 in an HLS remux, which also
    # turns TrueHD into AAC.
    'dv7': {'hdr10': True, 'hdr10_plus': True, 'hlg': True, 'dolby_vision_profiles': [5, 7, 8]},
}
# A 4K stream remuxed to HLS reaches Kodi without its picture size, so the
# SHIELD's hardware decoder refuses it and Kodi decodes 4K HEVC in software
# until Android kills it for memory. Refuse such plans with an explanation.
MAX_HLS_HEIGHT = 1080
# A resumed title starts this much before where it was left (the Playback
# setting resume_back, in seconds), as PlexMod for Kodi does: playback can
# only begin on a keyframe, and a moment would otherwise be lost.
DEFAULT_RESUME_BACK = 3
REWIND_MIN = 1.0  # seconds: closer to the target than this, no seek is worth it

# Direct paths (the Playback settings): Kodi opens a title's file itself, over
# the network shares or folders those settings name, instead of streaming it
# from Silo. No Silo session holds such a play, so its place goes to Silo's
# progress sync (DirectSession).
DIRECT = 'direct'
# Why a title streams although direct paths are on (direct_target).
NO_FILE_PATH = 'no_file_path'  # Silo shows the account no file paths
NO_FOLDER = 'no_folder'  # no folder setting holds the file
NO_FILE = 'no_file'  # Kodi can't open it where the settings put it (away from home, say)
# Seconds: after a progress write that failed, a direct play tries again this
# much later, not every PROGRESS_INTERVAL. Each try holds the service's main
# loop, where Kodi's player callbacks run, until Silo answers or the request
# times out, and the file plays on meanwhile.
FAILED_WRITE_WAIT = 60


class PlaybackError(Exception):
    pass


class NotSent(Exception):
    """A direct play's last place, not tried: Silo wasn't answering."""


def kodi_path(silo_path, folders):
    """Where Kodi opens the file Silo has at silo_path: the longest Silo folder
    of folders, [(Silo folder, Kodi folder)], that holds it, swapped for that
    pair's Kodi folder. None when none holds it."""
    path = (silo_path or '').replace('\\', '/')
    best = None
    for silo, kodi in folders or []:
        silo, kodi = (silo or '').strip(), (kodi or '').strip()
        if not path or not silo or not kodi:
            continue
        root = silo.replace('\\', '/').rstrip('/')
        if path.startswith(root + '/') and (best is None or len(root) > len(best[0])):
            best = (root, kodi)
    if best is None:
        return None
    root, kodi = best
    rest = path[len(root) + 1:]
    # A Windows folder (D:\Films, \\nas\films) takes backslashes; network
    # shares, special:// and Unix folders take forward ones.
    sep = '\\' if '\\' in kodi and '://' not in kodi else '/'
    return kodi.rstrip('/\\') + sep + rest.replace('/', sep)


def direct_target(version, folders, exists):
    """(Kodi's path for the file version, why it can't play from there): why
    is None when Kodi can open it, else NO_FILE_PATH, NO_FOLDER or NO_FILE
    (the path is then the one Kodi couldn't open)."""
    silo_path = (version or {}).get('file_path')
    if not silo_path:
        return None, NO_FILE_PATH
    path = kodi_path(silo_path, folders)
    if not path:
        return None, NO_FOLDER
    if not exists(path):
        return path, NO_FILE
    return path, None


def without_login(path):
    """A path for the log, without a user name and password written into it
    (smb://user:password@nas/films)."""
    return re.sub(r'(://)[^/@]*@', r'\1', path or '')


def instant(seconds):
    """A time as Silo's API writes one: 2026-01-02T03:04:05.000Z."""
    whole = int(seconds)
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(whole)) + '.%03dZ' % int((seconds - whole) * 1000)


def resume_position(position, back):
    """The resume point moved back by back seconds, never before the start."""
    return max(0.0, float(position) - max(0.0, float(back or 0)))


def capabilities(version, max_resolution='1080p', dynamic_range='sdr'):
    """(client_capabilities, client_playback_context) for a start request."""
    hdr = dict(DYNAMIC_RANGE.get(dynamic_range, DYNAMIC_RANGE['sdr']))
    is_hdr = dynamic_range != 'sdr'
    client = {
        'video_evidence': 'declared', 'audio_evidence': 'declared',
        'codecs_video': list(VIDEO_CODECS), 'codecs_video_hardware': [],
        'codecs_audio': list(AUDIO_CODECS), 'containers': list(CONTAINERS),
        'max_resolution': max_resolution, 'hdr': is_hdr, 'hdr_details': hdr,
    }
    text_subtitles = {'embedded_text': True, 'sidecar_text': True, 'ass_styling': True,
                      'embedded_bitmap': True, 'sidecar_bitmap': False, 'font_attachments': True}
    original = {
        'enabled': True, 'supported_on_device': True,
        'containers': list(CONTAINERS), 'video_codecs': list(VIDEO_CODECS),
        'audio_decode_codecs': list(AUDIO_CODECS), 'audio_passthrough_codecs': [],
        'hdr_details': dict(hdr), 'auth_header_refresh': False, 'subtitles': text_subtitles,
        'features': [], 'transformations': [],
        # Kodi plays whichever audio track it picks from the original file,
        # and with dv7 handles Dolby Vision profile 7 itself.
        'validated_claims': ['client_selected_audio_track_v1']
        + (['client_managed_dynamic_range_v1'] if dynamic_range == 'dv7' else []),
    }
    hls = {
        'enabled': True, 'supported_on_device': True,
        'containers': ['hls', 'm3u8'], 'video_codecs': list(HLS_VIDEO_CODECS),
        'audio_decode_codecs': list(HLS_AUDIO_CODECS), 'audio_passthrough_codecs': [],
        'hdr_details': dict(hdr), 'auth_header_refresh': False,
        'subtitles': dict(text_subtitles, embedded_bitmap=False, font_attachments=False),
        'features': ['hls'], 'transformations': [], 'validated_claims': [],
    }
    context = {
        'protocol_version': PROTOCOL, 'form_factor': 'tv', 'app_version': version, 'app_channel': 'stable',
        'device': {'platform': (platform.system() or 'Kodi')[:32], 'os_version': platform.release()[:128]},
        'output': {'hdr_details': dict(hdr)},
        # Progressive remux cannot seek, which Kodi expects to do freely; a
        # class left out is unavailable.
        'deliveries': {'original_http': original, 'hls': hls},
    }
    return client, context


class Session(object):
    """One Silo playback attempt that Kodi is (about to be) playing."""

    def __init__(self, client, installation_id, session_id, content_id, plan):
        self.client = client
        self.installation_id = installation_id
        self.session_id = session_id
        self.content_id = content_id
        self.plan = plan
        self.origin = float((plan.get('timeline') or {}).get('stream_origin_seconds') or 0)
        self.sequence = 0
        self.stop_id = str(uuid.uuid4())
        self.position = 0.0
        self.paused = False
        self.stopped = False
        # Silo ended it while it was paused too long (PAUSED_TIMEOUT): it is
        # played again from where it was left once Kodi resumes.
        self.expired = False
        self.last_report = 0
        self.failing = False  # a direct play's last write failed (DirectSession)
        self.markers = []
        self.subtitles = []
        self.series_id = None
        self.pref_key = None
        self.subtitle_state = None  # (enabled, track index) as last applied or saved
        self.subtitle_rules = None  # Silo's subtitle mode, language and forced switch (subtitleprefs.rules)
        # The audio track Silo picks for the profile (playeraudio): an ordinal
        # into the file's audio tracks, for direct play only.
        self.audio_track = None
        self.audio_count = 0
        self.audio_language = ''
        # Where a resumed title should start, in the source's seconds: the
        # resume point moved back a little (resume_position). None: from the start.
        self.resume_to = None

    def rewind_target(self, player_seconds):
        """The player time to seek back to as a resumed title starts, or None.
        Kodi jumps to its own copy of the resume point; a converted stream
        already starts at resume_to (start_position), so needs nothing."""
        if self.resume_to is None:
            return None
        target = max(0.0, self.resume_to - self.origin)
        if float(player_seconds or 0) - target < REWIND_MIN:
            return None
        return target

    def source_position(self, player_seconds):
        return max(0.0, self.origin + float(player_seconds or 0))

    def sample(self, player_seconds, paused):
        self.sequence += 1
        self.position = round(self.source_position(player_seconds), 3)
        self.paused = bool(paused)
        return {'installation_id': self.installation_id, 'sequence': self.sequence,
                'position': self.position, 'is_paused': self.paused}

    def report(self, player_seconds, paused):
        if self.stopped:
            return
        self.last_report = time.time()
        try:
            self.client.playback_progress(self.session_id, self.sample(player_seconds, paused))
        except ApiError as error:
            if error.status in (404, 410):
                # The server ended this session (an admin stop, or it expired).
                self.stopped = True
                self.expired = error.code == PAUSED_TIMEOUT or (error.status == 410 and self.paused)
            raise

    def stop(self, player_seconds=None):
        if self.stopped:
            return
        body = {'installation_id': self.installation_id, 'stop_id': self.stop_id}
        if player_seconds is not None:
            sample = self.sample(player_seconds, False)
            body.update(sequence=sample['sequence'], position=sample['position'], is_paused=False)
        for attempt in range(3):
            try:
                self.client.playback_stop(self.session_id, body)
                break
            except ApiError as error:
                if error.status in (404, 410):
                    break
                if attempt == 2:
                    raise
            except requests.Timeout:
                # Silo not answering: each try waited the request's whole
                # timeout (30 s) on the service's main loop, where Kodi's
                # player callbacks run, so three held it 93 s. Tried once;
                # the session stays in the ledger, ended at the next start.
                raise
            except requests.RequestException:
                # Silo unreachable: the session stays in the ledger, ended at the next start.
                if attempt == 2:
                    raise
            time.sleep(1 + attempt)
        self.stopped = True


class DirectSession(Session):
    """A title Kodi plays from its file itself (direct paths). No Silo session
    holds it: its place goes to Silo's progress sync (POST /sync/progress), its
    route for places written without a session, and Silo sets the resume point
    and marks it watched by its own thresholds."""

    def __init__(self, client, content_id, file_id, duration):
        Session.__init__(self, client, None, None, content_id,
                         {'delivery': DIRECT, 'effective_media_file_id': str(file_id)})
        self.duration = float(duration or 0)  # seconds: Silo marks nothing watched without it
        self.last_write = None
        self.written_at = 0

    def write(self, player_seconds, paused):
        """A progress write at the player's place, noted as the session's."""
        self.position = round(self.source_position(player_seconds), 3)
        self.paused = bool(paused)
        self.written_at = time.time()
        self.last_write = {'media_item_id': self.content_id, 'position_ms': int(self.position * 1000),
                           'duration_ms': int(self.duration * 1000)}
        return self.last_write

    def send(self, write):
        try:
            answer = self.client.sync_progress([write])
        except (ApiError, requests.RequestException):
            self.failing = True
            raise
        self.failing = False
        for result in (answer or {}).get('items') or []:
            if result.get('status') == 'failure':
                failure = result.get('failure') or {}
                raise ApiError(failure.get('status'), failure.get('title') or 'failure',
                               failure.get('detail') or 'Silo did not save the place')

    def report(self, player_seconds, paused):
        if self.stopped:
            return
        self.last_report = time.time()
        self.send(self.write(player_seconds, paused))

    def stop(self, player_seconds=None):
        if self.stopped:
            return
        self.stopped = True
        if player_seconds is None:  # never played
            return
        write = self.write(player_seconds, False)
        if self.failing:
            # Silo wasn't answering a moment ago: Kodi isn't held waiting
            # again; the manager keeps the place and sends it later.
            raise NotSent('Silo was not answering')
        self.send(write)


class PlaybackManager(object):
    def __init__(self, client, version, settings, log=None, media_url=None, ledger=None, restart=None,
                 exists=None, notify=None):
        """settings: callable returning {'max_resolution', 'dynamic_range', 'quality',
        'resume_back', 'direct_paths', 'direct_folders'}.
        media_url: maps a Silo media URL to the address Kodi should open.
        ledger: a file naming the sessions still open, so the next start can
        end the ones Kodi was killed or crashed holding (close_leftovers).
        restart: called with (content_id, position) to play a title again
        from position, after Silo ended its session for a long pause.
        exists: whether Kodi can open a path (direct paths; none: it can't).
        notify: tells the viewer why a title streams although direct paths
        are on, called with NO_FILE_PATH once a run."""
        self.exists = exists or (lambda path: False)
        self.notify = notify or (lambda why: None)
        self.told = set()  # the notify reasons given this run
        # Direct plays' last places that Silo didn't take when they stopped,
        # by title: sent again at the next start (send_unsent).
        self.unsent = {}
        # A title whose next start streams although direct paths would play
        # its file (stream_next_start).
        self.stream_once = None
        self.client = client
        self.ledger = ledger
        self.media_url = media_url or (lambda url, name=None: url)
        self.version = version
        self.settings = settings
        self.log = log or (lambda message: None)
        self._lock = threading.RLock()  # _safe_stop takes it, and runs under it too
        self._capability = None
        self.pending = None  # started, waiting for Kodi to begin playing
        self.unended = []  # stopped here, but Silo couldn't be told
        self.active = None
        self.restart = restart
        # (content_id, position): the next start of that title begins there,
        # not at Silo's resume point (a restart after a long pause).
        self.restart_at = None

    def capability(self, refresh=False):
        if self._capability is None or refresh:
            capability = self.client.playback_capabilities()
            if capability.get('state') != 'available' or not capability.get('allowed'):
                raise PlaybackError('Playback is not available for this profile on the Silo server.')
            if PROTOCOL not in (capability.get('protocol_versions') or []):
                raise PlaybackError('This Silo server does not offer playback protocol 3.')
            self._capability = capability
        return self._capability

    def start(self, content_id, resume=False):
        """Start a Silo session; returns what Kodi needs to play it. With
        direct paths on, a file Kodi can open itself plays without one."""
        item = self.client.item(content_id)
        self.send_unsent()
        settings = self.settings()
        version = mapping.default_version(item, settings.get('max_resolution', '1080p'))
        if not version or not version.get('file_id'):
            raise PlaybackError('Silo has no playable file for this title.')
        profile_id = self.client.store.get('profile_id')
        if not profile_id:
            raise PlaybackError('Choose a Silo profile first.')
        position = mapping.play_state(item)[1]
        restart_at, self.restart_at = self.restart_at, None
        restarted = bool(restart_at and restart_at[0] == content_id)
        if restarted:
            resume, position = True, restart_at[1]
        resume_to = None
        if resume and position:
            resume_to = resume_position(position, settings.get('resume_back', DEFAULT_RESUME_BACK))
        path = self.direct_path(content_id, version, settings)
        if path:
            self.capability()  # a profile Silo lets play nothing plays nothing directly either
            return self._start_direct(content_id, item, version, path, resume_to, restarted)
        client_caps, context = capabilities(self.version, settings.get('max_resolution', '1080p'),
                                            settings.get('dynamic_range', 'sdr'))
        body = {
            'protocol_version': PROTOCOL, 'client_features': list(CLIENT_FEATURES),
            'file_id': str(version['file_id']), 'profile_id': profile_id,
            'playback_attempt_id': str(uuid.uuid4()),
            'quality_preference': settings.get('quality') or 'auto',
            'subtitle_fidelity_preference': 'compatible', 'metered': False,
            'progress_persistence': 'server',
            'client_capabilities': client_caps, 'client_playback_context': context,
        }
        # The audio track Silo resolves for the title (a film's choice from
        # its info page included, which the start's own lookup misses), so a
        # converted stream carries it too; Kodi switches to it in direct play.
        if isinstance(version.get('effective_audio_track_index'), int):
            body['audio_track_index'] = version['effective_audio_track_index']
        if resume_to is not None:
            body['start_position'] = resume_to
        decision = None
        for attempt in (1, 2):
            body['installation_id'] = self.capability(refresh=attempt == 2)['installation_id']
            try:
                decision = self.client.playback_start(body)
                break
            except ApiError as error:
                # The server was reinstalled or restored; learn its new identity once.
                if error.code != 'installation_changed' or attempt == 2:
                    raise
        if decision.get('outcome') != 'playable':
            terminal = decision.get('terminal') or {}
            raise PlaybackError(terminal.get('message') or terminal.get('reason') or 'Silo found no way to play this.')
        plan = decision.get('playback_plan') or {}
        stream = plan.get('stream') or {}
        recipe = plan.get('effective_recipe') or {}
        self.log('Silo plan for %s: %s, reason %s, %sp %s %s, audio %s; transformations %s; warnings %s' % (
            content_id, plan.get('delivery'), plan.get('decision_reason'), recipe.get('height'),
            recipe.get('video_codec'), recipe.get('dynamic_range'), recipe.get('audio_codec'),
            [t.get('name') for t in plan.get('transformations') or []],
            [w.get('code') for w in plan.get('degradation_warnings') or []]))
        session_id = decision.get('session_id') or plan.get('session_id')
        if plan.get('delivery') not in PLAYABLE_DELIVERIES or not stream.get('url'):
            self._release(body['installation_id'], session_id)
            raise PlaybackError('Silo offered a stream this add-on cannot play (%s).' % plan.get('delivery'))
        if plan.get('delivery') in HLS_DELIVERIES and (recipe.get('height') or 0) > MAX_HLS_HEIGHT:
            self._release(body['installation_id'], session_id)
            raise PlaybackError('Silo can only send this as a converted 4K stream, which this device would '
                                'have to decode in software. If it is Dolby Vision from a UHD Blu-ray, set '
                                'Playback > HDR to the profile 7 option.')
        session = Session(self.client, body['installation_id'], session_id, content_id, plan)
        session.resume_to = resume_to
        self._describe(session, item, self._played_version(item, plan, version),
                       original=plan.get('delivery') == 'original_http')
        self._hold(session)
        timeline = plan.get('timeline') or {}
        # Text sidecars: the file's own and ones downloaded through Silo (its apps' or this add-on's).
        # Each is named for Kodi (subtitleprefs.sidecar_name): a bare link has no language or forced flag.
        subtitles = [self.media_url(self.client.url(entry['url']), subtitleprefs.sidecar_name(entry))
                     for entry in (plan.get('subtitle') or {}).get('inventory') or []
                     if entry.get('source') in ('external', 'downloaded') and entry.get('url')
                     and entry.get('codec') in subtitleprefs.SIDECAR_EXTENSIONS]
        session.subtitles = subtitles  # in the order Kodi adds them, after the file's own tracks
        self.log('Playing %s as %s' % (content_id, plan.get('delivery')))
        return {
            'url': self.media_url(self.client.url(stream['url'])),
            'mime_type': stream.get('mime_type') or '',
            'hls': plan.get('delivery') in HLS_DELIVERIES,
            # Where the stream starts relative to the title, for a converted stream.
            # A restart after a long pause plays the original file from its place
            # (Kodi has no resume point of its own for it).
            'start_offset': float(timeline.get('player_start_seconds') or 0) if plan.get('delivery') in HLS_DELIVERIES
            else (resume_to or 0) if restarted else 0,
            'headers': stream.get('headers') or {},
            'subtitles': subtitles,
            'title': item.get('title') or '',
        }

    @staticmethod
    def _describe(session, item, played, original):
        """What every start notes about the title on its session. played: the
        file version it plays; original: Kodi plays that file itself."""
        # An episode's series: its remembered subtitle choice (subtitleprefs).
        session.series_id = item.get('series_id') if item.get('type') == 'episode' else None
        # Where its remembered subtitle choice is kept: the series, or a film's own id (trackchoice).
        session.pref_key = session.series_id or (session.content_id if item.get('type') == 'movie' else None)
        # The profile's subtitle rules as Silo resolves them for this title (library overrides included).
        session.subtitle_rules = subtitleprefs.rules(item)
        # Intro, recap and credits ranges, for Up Next's Skip button and popup.
        session.markers = upnext.markers(played, item)
        # The audio track Silo picks for this profile, which Kodi puts on as
        # it starts (a converted stream already carries it).
        if original and isinstance(played.get('effective_audio_track_index'), int):
            session.audio_track = played['effective_audio_track_index']
            session.audio_count = len(played.get('audio_tracks') or [])
            session.audio_language = played.get('effective_audio_language') or ''

    def _hold(self, session):
        """Make session the one Kodi is about to play, ending one it never began."""
        with self._lock:
            if self.pending:
                self._safe_stop(self.pending)
            self.pending = session
            self._remember()

    # ----- direct paths -----

    def direct_path(self, content_id, version, settings):
        """Where Kodi opens the title's file itself (direct paths), or None to
        stream it from Silo: direct paths off, or the file unreachable."""
        folders = settings.get('direct_folders')
        if not settings.get('direct_paths') or not folders:
            return None
        if self.stream_once == content_id:
            self.stream_once = None
            self.log('Streaming %s from Silo, for a subtitle downloaded through it' % content_id)
            return None
        path, why = direct_target(version, folders, self.exists)
        if why == NO_FILE_PATH:
            # Silo shows file paths only to its admin and to metadata curators.
            self.log('Direct paths: Silo shows this account no file paths; streaming %s' % content_id)
            if why not in self.told:
                self.told.add(why)
                self.notify(why)
        elif why == NO_FOLDER:
            self.log('Direct paths: no folder setting holds %s; streaming %s' % (version['file_path'], content_id))
        elif why == NO_FILE:
            self.log('Direct paths: Kodi cannot open %s; streaming %s' % (without_login(path), content_id))
        return None if why else path

    def _start_direct(self, content_id, item, version, path, resume_to, restarted):
        session = DirectSession(self.client, content_id, version['file_id'],
                                version.get('duration') or mapping.runtime_seconds(item))
        session.resume_to = resume_to
        self._describe(session, item, version, original=True)
        self._hold(session)
        self.log('Playing %s directly from %s' % (content_id, without_login(path)))
        return {
            'url': path, 'mime_type': '', 'hls': False, 'headers': {}, 'direct': True,
            # Kodi resumes a library title at its own copy of the resume point
            # (rewind_target then backs it up); a restart after a long pause has none.
            'start_offset': (resume_to or 0) if restarted else 0,
            # Kodi finds the file's own subtitle files beside it. Silo serves
            # the ones downloaded through it only with its stream.
            'subtitles': [],
            'title': item.get('title') or '',
        }

    def stream_next_start(self, content_id):
        """Stream the title's next start from Silo although direct paths would
        play its file: a subtitle downloaded through Silo comes only with its
        stream (commands.subtitle_get)."""
        self.stream_once = content_id

    def _keep_unsent(self, session):
        """Keep a direct play's last place, which Silo didn't take, to send
        later stamped with when it was taken."""
        if session.last_write:
            with self._lock:
                self.unsent[session.content_id] = dict(session.last_write, updated_at=instant(session.written_at))

    def send_unsent(self):
        """Send the places of direct plays that Silo didn't take when they
        stopped. Each carries its time, so Silo keeps whichever of it and a
        later write is newer, and a failed one is tried again next time."""
        with self._lock:
            writes = list(self.unsent.values())
        if not writes:
            return
        try:
            self.client.sync_progress(writes)
        except (ApiError, requests.RequestException) as error:
            self.log('Saving the places of %d direct plays failed again: %s' % (len(writes), error))
            return
        with self._lock:
            for write in writes:
                if self.unsent.get(write['media_item_id']) is write:
                    del self.unsent[write['media_item_id']]
        self.log('Saved the places of %d direct plays that Silo missed' % len(writes))

    @staticmethod
    def _played_version(item, plan, fallback):
        """The file version Silo actually chose (it may pick another one)."""
        chosen = str(plan.get('effective_media_file_id') or '')
        for version in item.get('versions') or []:
            if chosen and str(version.get('file_id')) == chosen:
                return version
        return fallback

    def _release(self, installation_id, session_id):
        """Stop a session Silo started but Kodi won't play."""
        if session_id:
            self._safe_stop(Session(self.client, installation_id, session_id, None, {}))

    def session_ids(self):
        return [s.session_id for s in (self.pending, self.active) if s and s.session_id and not s.stopped]

    # ----- driven by the service's xbmc.Player -----

    def on_started(self):
        with self._lock:
            if self.active:
                self._safe_stop(self.active)
            self.active, self.pending = self.pending, None
            self._remember()
        return self.active

    def on_tick(self, player_seconds, paused):
        session = self.active
        if session and session.expired and not paused:
            # Silo ended the session while it was paused too long, having kept
            # its place; Kodi has resumed, so play it again from there. Once.
            session.expired = False
            position = session.position
            self.log('Silo ended the paused session for %s; playing it again from %.0f s'
                     % (session.content_id, position))
            if self.restart:
                self.restart_at = (session.content_id, position)
                self.restart(session.content_id, position)
            return
        if not session or session.stopped:
            return
        # A direct play whose last write failed waits longer, and doesn't try
        # again for each pause.
        due = FAILED_WRITE_WAIT if session.failing else PROGRESS_INTERVAL
        if time.time() - session.last_report >= due or (paused != session.paused and not session.failing):
            try:
                session.report(player_seconds, paused)
            except (ApiError, requests.RequestException) as error:
                self.log('Progress report failed: %s' % error)

    def on_stopped(self, player_seconds=None):
        with self._lock:
            session, self.active = self.active, None
        if session:
            self._safe_stop(session, player_seconds)
            with self._lock:
                self._remember()
        return session

    def _safe_stop(self, session, player_seconds=None):
        try:
            session.stop(player_seconds)
        except Exception as error:  # never let a failed stop break the player loop
            if isinstance(session, DirectSession):
                self.log('Saving the place in %s failed: %s; sent again at the next start'
                         % (session.content_id, error))
                self._keep_unsent(session)
                return
            self.log('Stopping Silo session %s failed: %s' % (session.session_id, error))
            with self._lock:
                self.unended.append(session)  # kept in the ledger: the next start ends it

    # ----- sessions left open by a Kodi that was killed or crashed -----

    def _remember(self):
        """Write the open sessions to the ledger (under self._lock)."""
        if not self.ledger:
            return
        sessions = [[s.installation_id, s.session_id] for s in [self.pending, self.active] + self.unended
                    if s and s.session_id and not s.stopped]
        try:
            fileio.write_json(self.ledger, sessions)
        except (OSError, ValueError) as error:
            self.log('Could not note the open Silo session: %s' % error)

    def leftovers(self):
        """The sessions the ledger names that this run didn't start: the last
        run's, if Kodi stopped without ending them. Read before any playback."""
        try:
            with open(self.ledger) as handle:
                sessions = json.load(handle)
        except (OSError, TypeError, ValueError):
            return []
        mine = set(self.session_ids())
        return [(installation_id, session_id) for installation_id, session_id in sessions
                if session_id and session_id not in mine]

    def close_leftovers(self, sessions):
        """End them on Silo, which would otherwise list them as playing (or
        paused) until its own timeout, 30 minutes for a paused one."""
        for installation_id, session_id in sessions:
            self.log('Ending Silo session %s, left open when Kodi last stopped' % session_id)
            self._release(installation_id, session_id)
        with self._lock:
            self._remember()
