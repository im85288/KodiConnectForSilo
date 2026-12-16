# -*- coding: utf-8 -*-
"""Asking the add-on's service for something, over its loopback relay, from
the short-lived plugin, context and options processes. Kept free of
requests and of the plugin module so any of them can import it cheaply."""
import json

try:
    from urllib.parse import urlencode
    from urllib.error import HTTPError
    from urllib.request import urlopen
except ImportError:  # pragma: no cover
    raise

from . import kodi
from .mapping import RELAY_PORT as DEFAULT_PORT


def relay_port():
    try:
        return kodi.setting_int('relay_port') or DEFAULT_PORT
    except Exception:
        return DEFAULT_PORT


def ask_service(path, timeout=75, **query):
    url = 'http://127.0.0.1:%d/%s' % (relay_port(), path)
    # The service's key to its commands (relay.token).
    query['token'] = kodi.get_property('relay_token')
    url += '?' + urlencode(query)
    try:
        with urlopen(url, timeout=timeout) as response:
            return json.loads(response.read().decode('utf-8'))
    except HTTPError as error:
        # It answered but failed (an error inside it) or refused (a stale key):
        # it is running, so restarting Kodi isn't the cure.
        kodi.log_error('KodiConnectForSilo service answered %s: %s' % (error.code, error))
        return {'error': kodi.string(30287)}
    except Exception as error:
        kodi.log_error('KodiConnectForSilo service did not answer: %s' % error)
        return {'error': kodi.string(30120)}
