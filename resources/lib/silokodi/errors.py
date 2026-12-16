# -*- coding: utf-8 -*-
"""What a failed request to Silo says to the viewer: a plain sentence, not
"HTTP 401 signed_out: Not signed in". Kodi's log keeps the raw error."""
import requests

from . import kodi
from .api import ApiError, SignedOut

NOT_SIGNED_IN = 30281
UNREACHABLE = 30282
SILO_FAULT = 30283
REFUSED = 30284
REFUSED_BARE = 30286


def plain_parts(error):
    """(string id, what fills its %s or None) for error."""
    if isinstance(error, SignedOut) or getattr(error, 'status', None) == 401:
        return NOT_SIGNED_IN, None
    if isinstance(error, ApiError):
        status = error.status if isinstance(error.status, int) else 0
        if status >= 500:
            return SILO_FAULT, str(status)
        message = (error.message or '').strip()
        return (REFUSED, message) if message else (REFUSED_BARE, str(error.status))
    if isinstance(error, requests.RequestException):
        return UNREACHABLE, None
    return None, str(error)


def plain(error):
    """error as the viewer reads it."""
    string_id, detail = plain_parts(error)
    if string_id is None:
        return detail
    text = kodi.string(string_id)
    return text % detail if detail is not None else text
