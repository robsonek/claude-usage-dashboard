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
