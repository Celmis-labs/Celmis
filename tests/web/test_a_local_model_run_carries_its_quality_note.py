"""A run on a local model says plainly that it is weaker (design §5.4, "Honest about quality").

The engine and model choices are not presented as equal: wherever a run used
a model the customer runs behind the proxy (``model_source: "local_model"``),
the run's page and its task's page show the note that such models are
noticeably weaker on multi-step tasks over several files and suit small
tasks. Read with comments stripped.
"""

from __future__ import annotations

import json

from src.factory.protocol import ModelSource
from tests.web.test_a_configured_reasoning_setting_survives_the_save import WEB, _strip_comments

FACTORY = WEB / "app" / "(app)" / "factory"
MESSAGES = WEB / "lib" / "i18n" / "messages"


def _code(path) -> str:
    return _strip_comments(path.read_text(encoding="utf-8"))


def test_the_note_is_drawn_for_the_server_s_local_model_source() -> None:
    parts = _code(FACTORY / "_components" / "parts.tsx")
    assert "export function LocalModelNote" in parts
    assert f'r.model_source === "{ModelSource.LOCAL_MODEL.value}"' in parts
    assert 't("factory.localModel.title")' in parts and 't("factory.localModel.body")' in parts


def test_the_run_page_and_the_task_page_show_it() -> None:
    assert "<LocalModelNote runs={[run.data]} />" in _code(FACTORY / "runs" / "[runId]" / "page.tsx")
    assert "<LocalModelNote runs={d.runs} />" in _code(FACTORY / "[id]" / "page.tsx")


def test_the_note_says_what_local_models_are_weaker_at_in_every_language() -> None:
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    body = en["factory.localModel.body"]
    assert "multi-step" in body and "several files" in body and "small tasks" in body
    for path in MESSAGES.glob("*.json"):
        words = json.loads(path.read_text(encoding="utf-8"))
        assert words.get("factory.localModel.title") and words.get("factory.localModel.body"), path
