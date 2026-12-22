"""A paused sign-in is not called a wrong password.

  * The API answers 429 when password sign-in is paused for an address (ten
    failed attempts, src/security/login_lockout.py; or the per-address rate
    limit). auth.ts turns that status, and only on a log-in, into a
    CredentialsSignin carrying a code, the way it passes the seat limit.
  * The sign-in form says that code under the password field in the viewer's
    language, naming the administrator, instead of "invalid email or password".
  * A deactivated account is answered exactly like a wrong password by the API
    (an enumeration guard), so the web has nothing to tell apart there.
  * The sentence exists in all sixteen languages and differs from the
    wrong-password one.

The source is read with comments removed, as in the other tests here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.web.test_a_refused_sign_in_says_so import _block, _code

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
MESSAGES = WEB / "lib" / "i18n" / "messages"
KEY = "login.tooManyAttempts"


def test_the_api_still_answers_a_locked_address_with_429() -> None:
    """The contract this rests on: if it changes, the web half must too."""
    src = (ROOT / "src" / "api" / "routers" / "auth.py").read_text(encoding="utf-8")
    login = src[src.index("def login("):src.index("def _password_sign_in(")]
    assert "login_lockout.locked_for(" in login
    assert "HTTP_429_TOO_MANY_REQUESTS" in login


def test_the_code_is_the_status_429() -> None:
    lib = _code(WEB / "lib" / "sign-in-refusal.ts")
    assert re.search(r'export const TOO_MANY_ATTEMPTS = "too_many_attempts";', lib)
    assert re.search(r"status === 429 \? TOO_MANY_ATTEMPTS : null", lib)


def test_authorize_passes_the_code_on_a_log_in_only() -> None:
    auth = _code(WEB / "auth.ts")
    assert re.search(r"class TooManyAttemptsSignIn extends CredentialsSignin", auth)
    authorize = _block(auth, "authorize: async")
    assert re.search(
        r'mode === "login" && err instanceof ApiError \? tooManyAttemptsCodeOf\(err\.status\) : null',
        authorize)
    assert re.search(r"if \(paused\) throw new TooManyAttemptsSignIn\(paused\);", authorize)
    # Still the generic refusal for anything else.
    assert authorize.rstrip("} \n").endswith("return null;")


def test_the_form_says_it_under_the_password() -> None:
    form = _code(WEB / "app" / "login" / "login-form.tsx")
    on_credentials = _block(form, "const onCredentials =")
    paused = on_credentials.index("res.code === TOO_MANY_ATTEMPTS")
    said = on_credentials.index(f't("{KEY}")')
    generic = on_credentials.index('t("login.invalidCredentials")')
    assert paused < said < generic
    assert re.search(rf'setFormError\(t\("{re.escape(KEY)}"\)\);\s*return;', on_credentials)


def test_the_sentence_is_in_every_language() -> None:
    files = sorted(MESSAGES.glob("*.json"))
    assert len(files) == 16
    for path in files:
        messages = json.loads(path.read_text(encoding="utf-8"))
        text = messages.get(KEY, "").strip()
        assert text, f"{path.name} has no {KEY}"
        assert text != messages["login.invalidCredentials"], path.name
        assert "{" not in text, path.name
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))[KEY]
    uk = json.loads((MESSAGES / "uk.json").read_text(encoding="utf-8"))[KEY]
    assert "administrator" in en
    assert "адміністратор" in uk
    assert "будь ласка" not in uk.lower()


def test_the_sentence_promises_no_length_of_pause() -> None:
    """The pause has no one length: login_lockout.lock_seconds() is at least an
    hour and an operator may lengthen it, and the per-address rate limit answers
    the same 429 for far less. So the sentence names no duration in any language."""
    lockout = (ROOT / "src" / "security" / "login_lockout.py").read_text(encoding="utf-8")
    assert "return max(LOCK_SECONDS, value)" in lockout
    hour = re.compile(
        r"hour|hodin|stunde|\bhora\b|heure|\bora\b|\buur\b|godzin|\boră\b|\bsaat\b|годин|時間|시간|小时|\d")
    for path in sorted(MESSAGES.glob("*.json")):
        text = json.loads(path.read_text(encoding="utf-8"))[KEY]
        assert not hour.search(text.lower()), f"{path.name}: {text}"
