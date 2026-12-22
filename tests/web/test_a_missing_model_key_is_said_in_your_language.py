"""The assistant's reply to a reading that failed for want of a model key.

The server marks it with `result.error_code == "no_api_key"`
(tests/automation/test_a_missing_model_key_is_named_not_quoted.py). The reply
then says it with a translated sentence and a link to Models and providers
(/settings/llm), and does not put the server's English sentence above it —
on a live install that sentence carried a workspace UUID and named the wrong
page. A key that is saved and cannot be decrypted is `"key_unreadable"` and
has its own sentence ("save it again"). Only an owner or admin can save a key,
so only they get the link; anybody else is told to ask a workspace
administrator. The decisions themselves are vitest-covered (`providerProblem`,
`providerCallout` in components/automation/assistant-logic.test.ts); this pins
the wiring.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
THREAD = (WEB / "components" / "automation" / "thread.tsx").read_text(encoding="utf-8")
LOGIC = (WEB / "components" / "automation" / "plan-card-logic.ts").read_text(encoding="utf-8")
MESSAGES = WEB / "lib" / "i18n" / "messages"


def _reply() -> str:
    start = THREAD.index("export function Reply(")
    return THREAD[start:THREAD.index("\nexport function", start + 1)]


KEYS = (
    "automation.assistant.noKey",
    "automation.assistant.noKeyAskAdmin",
    "automation.assistant.keyUnreadable",
    "automation.assistant.keyUnreadableAskAdmin",
)


def test_the_code_not_the_wording_decides():
    assert "const code = run.result?.error_code;" in LOGIC
    assert 'code === "no_api_key"' in LOGIC and 'code === "key_unreadable"' in LOGIC
    assert "providerProblem(run)" in _reply()


def test_the_server_sentence_is_not_shown_for_a_missing_key():
    reply = _reply()
    assert re.search(r'saysItItself\(problem\)\s*\?\s*run\.blocked', reply), \
        "with no key, only a refusal (blocked) may stand above the callout, not run.error"
    assert re.search(r'problem === "noKey" \|\| problem === "keyUnreadable"', LOGIC)
    assert "{errorText}" in reply and "{run.error || run.blocked}" not in reply


def test_the_callout_says_it_translated_and_links_to_models_and_providers():
    reply = _reply()
    for key in KEYS:
        assert f'"{key}"' in LOGIC, f"{key} is not one of the callout's sentences"
    assert "providerCallout(problem, canManage)" in reply
    assert "useCanManageWorkspace()" in reply, "who may save a key decides the sentence"
    callout = reply[reply.index("{callout && ("):]
    callout = callout[:callout.index("</Callout>")]
    assert re.search(r'callout\.link \? \(\s*<Link\s+href="/settings/llm"', callout), \
        "the link to Models and providers is drawn only for somebody who can save a key"
    assert "callout.messages.map((key) => t(key))" in callout


def test_every_locale_has_the_sentences():
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    for f in sorted(MESSAGES.glob("*.json")):
        messages = json.loads(f.read_text(encoding="utf-8"))
        for key in KEYS:
            text = messages.get(key, "")
            assert text.strip(), f"{f.name} lacks {key}"
            if f.stem != "en":
                assert text != en[key], f"{f.name} leaves {key} untranslated"
