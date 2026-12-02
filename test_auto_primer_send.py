import io
import json
import urllib.error

import pytest

import api_usage_fetcher as auf

PROMPT = 'What is 2+2?'


class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b'{"ok": true}'


def _capture(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen['req'] = req
        seen['timeout'] = timeout
        return _Resp()

    monkeypatch.setattr(auf, '_urlopen', fake)
    return seen


def _hdrs(req):
    return {k.lower(): v for k, v in req.header_items()}


def test_request_shape(monkeypatch):
    seen = _capture(monkeypatch)
    out = auf.send_auto_primer('AT', PROMPT, 'm1')
    req = seen['req']
    assert out == {'ok': True}
    assert req.full_url == auf.MESSAGES_URL
    assert req.get_method() == 'POST'
    assert json.loads(req.data) == {
        'model': 'm1', 'max_tokens': 10,
        'system': "You are Claude Code, Anthropic's official CLI for Claude.",
        'messages': [{'role': 'user', 'content': PROMPT}]}
    assert seen['timeout'] == auf.HTTP_TIMEOUT


def test_headers_match_cli_probe(monkeypatch):
    seen = _capture(monkeypatch)
    auf.send_auto_primer('AT', PROMPT, 'm1')
    h = _hdrs(seen['req'])
    expected = {
        'authorization': 'Bearer AT',
        'user-agent': f'claude-cli/{auf.CLI_VERSION} (external, cli)',
        'anthropic-beta': 'oauth-2025-04-20,fine-grained-tool-streaming-2025-05-14',
        'x-app': 'cli',
        'x-stainless-os': 'Linux',
        'x-stainless-arch': 'x64',
        'x-stainless-package-version': '0.60.0',
        'x-stainless-runtime-version': 'v24.9.0',
        'anthropic-dangerous-direct-browser-access': 'true',
        'accept': 'application/json',
        'accept-language': '*',
        'anthropic-version': '2023-06-01',
        'content-type': 'application/json',
        'sec-fetch-mode': 'cors',
        'x-stainless-helper-method': 'stream',
        'x-stainless-lang': 'js',
        'x-stainless-retry-count': '0',
        'x-stainless-runtime': 'node',
        'x-stainless-timeout': '600',
    }
    for k, v in expected.items():
        assert h[k] == v, k


def test_http_error_carries_status(monkeypatch):
    def boom(req, timeout=None):
        raise urllib.error.HTTPError(auf.MESSAGES_URL, 403, 'Forbidden', {}, None)

    monkeypatch.setattr(auf, '_urlopen', boom)
    with pytest.raises(auf.UsageApiError) as ei:
        auf.send_auto_primer('AT', PROMPT, 'm1')
    assert ei.value.status == 403
    assert PROMPT not in str(ei.value)
    assert 'AT' not in str(ei.value)


def test_network_error_has_no_status(monkeypatch):
    def boom(req, timeout=None):
        raise urllib.error.URLError('boom')

    monkeypatch.setattr(auf, '_urlopen', boom)
    with pytest.raises(auf.UsageApiError) as ei:
        auf.send_auto_primer('AT', PROMPT, 'm1')
    assert ei.value.status is None


def test_custom_timeout_passed(monkeypatch):
    seen = _capture(monkeypatch)
    auf.send_auto_primer('AT', PROMPT, 'm1', timeout=5)
    assert seen['timeout'] == 5


# ---- F2: error type and short message of a rejected send ----

def _http_error(status, body, monkeypatch):
    def boom(req, timeout=None):
        fp = io.BytesIO(body) if body is not None else None
        raise urllib.error.HTTPError(auf.MESSAGES_URL, status, 'Err', {}, fp)

    monkeypatch.setattr(auf, '_urlopen', boom)
    with pytest.raises(auf.UsageApiError) as ei:
        auf.send_auto_primer('AT-SECRET-TOKEN', PROMPT, 'm1')
    return ei.value


def _error_body(etype, message):
    return json.dumps({'type': 'error',
                       'error': {'type': etype, 'message': message}}).encode()


def test_error_body_type_and_detail(monkeypatch):
    err = _http_error(400, _error_body('invalid_request_error',
                                       'messages.0:  bad\n  request'), monkeypatch)
    assert err.status == 400
    assert err.error_type == 'invalid_request_error'
    assert err.error_detail == 'messages.0: bad request'
    assert str(err) == 'auto primer request failed: HTTP 400'


def test_error_detail_hides_prompt_and_token(monkeypatch):
    msg = f'cannot answer "{PROMPT}" for AT-SECRET-TOKEN'
    err = _http_error(400, _error_body('invalid_request_error', msg), monkeypatch)
    assert err.error_detail == 'cannot answer "[prompt]" for [token]'
    assert PROMPT not in str(vars(err))
    assert 'AT-SECRET-TOKEN' not in str(vars(err))


def test_error_detail_hides_prompt_split_by_whitespace(monkeypatch):
    split = PROMPT.replace(' ', '\n   ')
    err = _http_error(400, _error_body('invalid_request_error', f'x {split} y'),
                      monkeypatch)
    assert err.error_detail == 'x [prompt] y'


def test_error_detail_truncated_to_200(monkeypatch):
    err = _http_error(400, _error_body('invalid_request_error', 'a' * 500), monkeypatch)
    assert err.error_detail == 'a' * 200


@pytest.mark.parametrize('body', [
    b'',
    b'not json',
    b'<html>Forbidden</html>',
    b'{"type": "error"}',
    b'{"error": "oops"}',
    b'[1, 2]',
    b'\xff\xfe',
    None,
])
def test_unusable_error_body_gives_no_fields(monkeypatch, body):
    err = _http_error(400, body, monkeypatch)
    assert err.status == 400
    assert err.error_type is None
    assert err.error_detail is None
    assert str(err) == 'auto primer request failed: HTTP 400'


def test_error_body_read_failure_is_guarded(monkeypatch):
    class _Broken(io.BytesIO):
        def read(self, *a):
            raise OSError('connection reset')

    def boom(req, timeout=None):
        raise urllib.error.HTTPError(auf.MESSAGES_URL, 529, 'Err', {}, _Broken())

    monkeypatch.setattr(auf, '_urlopen', boom)
    with pytest.raises(auf.UsageApiError) as ei:
        auf.send_auto_primer('AT', PROMPT, 'm1')
    assert ei.value.status == 529
    assert ei.value.error_type is None and ei.value.error_detail is None


def test_non_string_error_fields_are_dropped(monkeypatch):
    body = json.dumps({'error': {'type': 7, 'message': {'x': 1}}}).encode()
    err = _http_error(400, body, monkeypatch)
    assert err.error_type is None and err.error_detail is None


# ---- F3: a 2xx answer counts as sent even with an unparsable body ----

class _BodyResp(_Resp):
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body


@pytest.mark.parametrize('body', [b'not json', b'', b'\xff\xfe'])
def test_2xx_with_unparsable_body_is_accepted(monkeypatch, body):
    monkeypatch.setattr(auf, '_urlopen', lambda req, timeout=None: _BodyResp(body))
    assert auf.send_auto_primer('AT', PROMPT, 'm1') == {}


@pytest.mark.parametrize('exc', [TimeoutError('The read operation timed out'),
                                 ConnectionResetError('reset while reading')])
def test_body_read_failure_after_2xx_is_still_accepted(monkeypatch, exc):
    """Once urlopen returned, Anthropic answered 2xx: the prompt was accepted
    and the window started. Losing the body must not turn it into a network
    error (which would resend after a 60 s hold instead of the 30 min settle)."""
    class _Slow(_Resp):
        def read(self):
            raise exc

    monkeypatch.setattr(auf, '_urlopen', lambda req, timeout=None: _Slow())
    assert auf.send_auto_primer('AT', PROMPT, 'm1') == {}


def test_connect_timeout_before_any_answer_is_a_network_error(monkeypatch):
    def boom(req, timeout=None):
        raise TimeoutError('timed out')

    monkeypatch.setattr(auf, '_urlopen', boom)
    with pytest.raises(auf.UsageApiError) as ei:
        auf.send_auto_primer('AT', PROMPT, 'm1')
    assert ei.value.status is None
