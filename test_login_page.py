"""Login page: input hints, error semantics, phone sizing, submit polish."""
import os
import re

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

import app  # noqa: E402
import config  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def _client():
    app.app.config['TESTING'] = True
    app._login_fails.clear()
    return app.app.test_client()


def test_logged_in_get_login_redirects_to_dashboard():
    c = _client()
    with c.session_transaction() as s:
        s['logged_in'] = True
    r = c.get('/login')
    assert r.status_code == 302
    assert r.headers['Location'].endswith('/')


def test_failed_login_refills_username_sets_alert_never_echoes_password():
    r = _client().post('/login', data={'username': 'bob"><x', 'password': 'sekret-pw-123'})
    html = r.get_data(as_text=True)
    assert 'role="alert"' in html
    assert 'value="bob&#34;&gt;&lt;x"' in html
    assert 'sekret-pw-123' not in html
    assert 'Invalid username or password' in html
    assert config.VERSION not in html


def test_lockout_message_derives_minutes():
    c = _client()
    for _ in range(app._LOGIN_MAX_FAILS):
        c.post('/login', data={'username': 'a', 'password': 'b'})
    r = c.post('/login', data={'username': 'a', 'password': 'b'})
    assert r.status_code == 429
    assert f'Try again in {app._LOGIN_WINDOW_SECONDS // 60} minutes' in r.get_data(as_text=True)
    assert 'Too many attempts. Try again in 5 minutes.' in r.get_data(as_text=True)


def test_input_attributes():
    html = _read('templates', 'login.html')
    for a in ('autocomplete="username"', 'autocapitalize="none"',
              'autocorrect="off"', 'spellcheck="false"',
              'autocomplete="current-password"'):
        assert a in html


def test_css_phone_and_focus_rules():
    css = _read('static', 'style.css')
    assert re.search(r'\.login-box \.form-group input\{[^}]*font-size:1rem', css)
    assert re.search(r'\.login-box \.form-group input\{[^}]*min-height:44px', css)
    assert '.btn-login:focus-visible{outline:2px solid var(--accent);outline-offset:2px}' in css
    assert re.search(r'@media\(max-width:599\.98px\)\{\.login-box\{padding', css)


def test_submit_disables_button_script():
    html = _read('templates', 'login.html')
    assert 'addEventListener(\'submit\'' in html or 'addEventListener("submit"' in html
    assert '.disabled = true' in html or '.disabled=true' in html


def test_login_stylesheet_is_cache_busted_by_content_hash_not_version():
    """nginx caches /static for 10 years; the login page must not reveal the version,
    so it busts the cache with a hash of style.css's content instead."""
    import hashlib, os, re
    import app as app_module
    base = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(base, 'static/style.css'), 'rb') as f:
        expected = hashlib.sha256(f.read()).hexdigest()[:10]
    c = app_module.app.test_client()
    html = c.get('/login').get_data(as_text=True)
    assert f"style.css?h={expected}" in html
    assert not re.search(r'v\d+\.\d+\.\d+', html)


def test_submit_button_is_re_enabled_after_back_or_a_cancelled_submit():
    """Greptile on PR #6: a disabled button survived a Back-navigation restore
    (bfcache) and a cancelled slow submission. pageshow re-enables it, and a
    timer re-enables it if the request never completes."""
    import os
    html = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             'templates/login.html'), encoding='utf-8').read()
    script = html[html.index('<script>'):html.index('</script>')]
    assert "addEventListener('pageshow'" in script
    assert 'b.disabled = false' in script
    assert 'LOGIN_RETRY_MS' in script
