"""Accounts page critique fixes (2026-12-02).

Source and rendered-page checks for templates/accounts.html and its rules in
static/style.css: safe confirm dialogs that name the account, the per-row
"More actions" menu, accessibility hooks and visible outcomes of every op.
The pure request/flash helpers of the page script run under node.
"""
import os
import re

os.environ.setdefault('ALLOW_DEFAULT_CREDENTIALS', '1')

BASE = os.path.dirname(os.path.abspath(__file__))


def _read(rel):
    with open(os.path.join(BASE, rel), encoding='utf-8') as f:
        return f.read()


def _func(src, name):
    """Source of one top-level function of the page script (from its
    declaration to the first line that is a lone closing brace)."""
    m = re.search(r'^(?:async )?function ' + re.escape(name) + r'\(', src, re.M)
    assert m, name
    end = src.index('\n}\n', m.start())
    return src[m.start():end + 2]


# ---- 1. Safe confirms: Cancel has the focus, the title names the account ----

def test_confirm_dialog_can_focus_cancel_and_defaults_to_confirm():
    fn = _func(_read('templates/accounts.html'), 'confirmDialog')
    assert "defaultFocus = 'confirm'" in fn            # today's behaviour stays the default
    assert "const startBtn = defaultFocus === 'cancel' ? cancelBtn : confirmBtn;" in fn
    assert 'startBtn.focus();' in fn
    # Tab from outside the dialog lands on the same safe button.
    assert '{ startBtn.focus(); return; }' in fn


def test_account_name_comes_from_the_row_not_from_inlined_js():
    src = _read('templates/accounts.html')
    assert 'id="acc-name-{{ a.id }}"' in src
    fn = _func(src, 'accLabel')
    assert 'getElementById(`acc-name-${id}`)' in fn
    assert '.textContent' in fn


def test_start_5h_confirm_names_the_account_and_focuses_cancel():
    fn = _func(_read('templates/accounts.html'), 'startSession')
    assert 'const name = accLabel(id);' in fn
    assert 'title: `Start a fresh 5h window for ${name}?`' in fn
    assert "defaultFocus: 'cancel'" in fn


def test_delete_confirm_names_the_account_and_focuses_cancel():
    fn = _func(_read('templates/accounts.html'), 'delAcc')
    assert 'title: `Delete ${name}?`' in fn
    assert "defaultFocus: 'cancel'" in fn
    assert 'danger: true' in fn


def test_use_reset_confirms_name_the_account_and_focus_cancel():
    fn = _func(_read('templates/accounts.html'), 'resetLimit')
    assert 'const name = accLabel(id);' in fn
    assert 'title: `Use ${resetName(g)} on ${name}?`' in fn
    assert 'title: `Use a limit reset on ${name}?`' in fn       # the no-grant (juniper) path
    # Both "Use reset" confirmations start on Cancel; the picker already does.
    assert fn.count("confirmLabel: 'Use reset', cancelLabel: 'Cancel', defaultFocus: 'cancel'") == 2
    picker = _func(_read('templates/accounts.html'), 'chooseDialog')
    assert 'cancelBtn.focus();' in picker
