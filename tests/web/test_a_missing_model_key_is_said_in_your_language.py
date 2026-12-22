"""The assistant's reply to a reading that failed for want of a model key.

The server marks it with `result.error_code == "no_api_key"`
(tests/automation/test_a_missing_model_key_is_named_not_quoted.py). The reply
then says it with a translated sentence and a link to Models and providers
(/settings/llm), and does not put the server's English sentence above it —
on a live install that sentence carried a workspace UUID and named the wrong
page. The decision itself is vitest-covered (`providerProblem` in
components/automation/assistant-logic.test.ts); this pins the wiring.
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


def test_the_code_not_the_wording_decides():
    assert 'error_code === "no_api_key"' in LOGIC
    assert "providerProblem(run)" in _reply()


def test_the_server_sentence_is_not_shown_for_a_missing_key():
    reply = _reply()
    assert re.search(r'problem === "noKey"\s*\?\s*run\.blocked', reply), \
        "with no key, only a refusal (blocked) may stand above the callout, not run.error"
    assert "{errorText}" in reply and "{run.error || run.blocked}" not in reply


def test_the_callout_says_it_translated_and_links_to_models_and_providers():
    reply = _reply()
    assert '"automation.assistant.noKey"' in reply
    callout = reply[reply.index("{noProvider && ("):]
    assert 'href="/settings/llm"' in callout[:callout.index("</Callout>")]


def test_every_locale_has_the_sentence():
    for f in sorted(MESSAGES.glob("*.json")):
        text = json.loads(f.read_text(encoding="utf-8")).get("automation.assistant.noKey", "")
        assert text.strip(), f"{f.name} lacks automation.assistant.noKey"
        if f.stem != "en":
            assert text != json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))[
                "automation.assistant.noKey"], f"{f.name} is untranslated"
