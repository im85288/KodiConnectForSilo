# -*- coding: utf-8 -*-
"""Errors as the viewer reads them (errors.plain)."""
import requests

from resources.lib.silokodi import errors
from resources.lib.silokodi.api import ApiError, SignedOut


def test_signed_out_and_401_ask_for_a_sign_in():
    assert errors.plain_parts(SignedOut(401, 'signed_out', 'Not signed in')) == (errors.NOT_SIGNED_IN, None)
    assert errors.plain_parts(ApiError(401, 'unauthorized', 'x')) == (errors.NOT_SIGNED_IN, None)


def test_silo_s_own_faults_name_the_status_only():
    assert errors.plain_parts(ApiError(502, 'http_502', 'Bad Gateway')) == (errors.SILO_FAULT, '502')


def test_a_refusal_gives_silo_s_reason_without_the_http_code():
    assert errors.plain_parts(ApiError(409, 'conflict', 'Already requested')) == (errors.REFUSED, 'Already requested')
    assert errors.plain_parts(ApiError(404, 'http_404', '')) == (errors.REFUSED_BARE, '404')


def test_no_connection_says_silo_can_t_be_reached():
    assert errors.plain_parts(requests.ConnectionError('refused')) == (errors.UNREACHABLE, None)
    assert errors.plain_parts(requests.Timeout('slow')) == (errors.UNREACHABLE, None)


def test_anything_else_is_its_own_text():
    assert errors.plain(ValueError('bad rating')) == 'bad rating'
