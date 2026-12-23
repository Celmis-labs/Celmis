"""Every word the Software Factory pages show is a key, every key is used, and
all sixteen languages have it.

`test_ui_strings_are_translatable` catches a sentence typed into JSX and
`test_locale_completeness` a key one language lacks. Neither catches the two
failures in between: a page that asks for `factory.evidence.notRun` when no
file defines it (the page shows the key, in sixteen languages), and a key that
outlives the control that used it.

The pages also build keys at run time (`factory.status.${status}`), so the
families those reach are read off the code that enumerates them (the
`TASK_STATUSES` and `STAGES` lists in `lib/factory.ts`) and held against the
message files. The status list is held to the server's own enum as well.

Rules of the page pinned because they are quiet when broken: the product name
is the same in every language and is nobody else's product; what the agent only
CLAIMS is never drawn as a result; "New task" is offered only where the server
would accept it. Read with comments stripped.
"""

from __future__ import annotations

import json
import re

import pytest

from src.factory.states import TaskStatus
from tests.web.test_a_configured_reasoning_setting_survives_the_save import (
    WEB,
    _strip_comments,
)

MESSAGES = WEB / "lib" / "i18n" / "messages"
PAGES = WEB / "app" / "(app)" / "factory"
EE = WEB / "ee" / "factory"
LIB = WEB / "lib" / "factory.ts"
# The words of the overview and of a complex task (stages, autonomy, hard
# stops, gates) are literal maps there, not built at run time.
COMPLEX = WEB / "lib" / "factory-complex.ts"
SOURCES = sorted(
    [*PAGES.rglob("*.tsx"), *EE.rglob("*.tsx"), LIB, COMPLEX]
    + [WEB / "components" / "section-tabs.tsx", WEB / "components" / "app-shell.tsx"]
)
LOCALES = sorted(p.stem for p in MESSAGES.glob("*.json"))

PLACEHOLDER = re.compile(r"\{(\w+)(?=\}|\s*,\s*plural\s*,)")  # `{name}` or `{name, plural, …}`
KEY = re.compile(r"""["'`]((?:nav\.factory|factory\.[\w.$\{\}]*))["'`]""")


def _code(path) -> str:
    return _strip_comments(path.read_text(encoding="utf-8"))


def _messages(locale: str) -> dict[str, str]:
    return json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))


def _list(name: str) -> list[str]:
    m = re.search(rf"export const {name} = \[(.*?)\] as const", _code(LIB), re.S)
    assert m, f"{name} is not declared in lib/factory.ts"
    return re.findall(r'"(\w+)"', m.group(1))


def _owned(keys) -> set[str]:
    return {k for k in keys if k == "nav.factory" or k.startswith("factory.")}


def _used() -> tuple[set[str], set[str]]:
    static: set[str] = set()
    dynamic: set[str] = set()
    for path in SOURCES:
        for key in KEY.findall(_code(path)):
            (dynamic if "$" in key else static).add(key)
    return static, dynamic


def _families() -> set[str]:
    code = "\n".join(_code(p) for p in SOURCES)
    return set(re.findall(r"`(factory\.[\w.]*)\$\{", code))


def test_the_status_list_is_the_servers_enum() -> None:
    assert _list("TASK_STATUSES") == [s.value for s in TaskStatus]


def test_every_dynamic_family_is_one_this_test_enumerates() -> None:
    assert _families() == {
        "factory.evidence.claim.",
        "factory.evidence.source.",
        "factory.none.step.",
        "factory.placement.",
        "factory.plan.by.",
        "factory.stage.",
        "factory.status.",
    }, "a new family of keys: list its members in expected_keys()"


def expected_keys() -> set[str]:
    keys = set(_used()[0])
    keys |= {f"factory.status.{s}" for s in _list("TASK_STATUSES")}
    keys |= {f"factory.stage.{s}" for s in _list("STAGES")}
    keys |= {f"factory.evidence.claim.{o}" for o in ("passed", "failed", "not_run")}
    keys |= {f"factory.evidence.source.{o}" for o in ("harness", "review", "agent_claim")}
    keys |= {f"factory.none.step.{n}" for n in ("one", "two", "three")}
    keys |= {f"factory.placement.{p}" for p in ("local", "server")}
    keys |= {f"factory.plan.by.{a}" for a in ("agent", "user", "other")}
    return keys


@pytest.mark.parametrize("locale", LOCALES)
def test_every_key_the_pages_ask_for_exists_in_every_language(locale: str) -> None:
    missing = sorted(k for k in expected_keys() if k not in _messages(locale))
    assert not missing, f"{locale} lacks {missing}"


def test_no_factory_key_outlives_its_control() -> None:
    unused = sorted(_owned(_messages("en")) - expected_keys())
    assert not unused, f"nobody asks for {unused}"


@pytest.mark.parametrize("locale", LOCALES)
def test_a_placeholder_survives_translation(locale: str) -> None:
    en, other = _messages("en"), _messages(locale)
    for key in _owned(en):
        assert sorted(PLACEHOLDER.findall(other[key])) == sorted(PLACEHOLDER.findall(en[key])), (
            f"{locale}: {key}"
        )


@pytest.mark.parametrize("locale", LOCALES)
def test_the_product_name_is_the_same_everywhere_and_is_nobody_elses(locale: str) -> None:
    messages = _messages(locale)
    assert messages["nav.factory"] == "Software Factory"
    assert messages["factory.title"] == "Software Factory"
    for key in _owned(messages):
        assert "claude" not in messages[key].lower(), f"{locale}: {key}"


def test_the_pages_name_no_other_product() -> None:
    for path in SOURCES:
        if path.name in ("section-tabs.tsx", "app-shell.tsx"):
            continue
        assert "claude" not in _code(path).lower(), path.name


def test_an_agents_claim_is_never_drawn_as_a_result() -> None:
    parts = _code(PAGES / "_components" / "parts.tsx")
    m = re.search(r"claims\.length > 0 && \((.*)", parts, re.S)
    assert m, "the claims section is gone from the evidence list"
    assert "StatusPill" not in m.group(1)
    assert "OUTCOME_STATUS" not in m.group(1)
    # What is not recognised is read as not run, never as passed.
    assert re.search(r'o === "passed" \|\| o === "failed" \? o : "not_run"', parts)


def test_the_new_task_button_is_offered_only_where_the_server_would_accept_it() -> None:
    assert 'factoryMode(s) === "active" && !trialExhausted(s)' in _code(LIB)
    page = _code(PAGES / "page.tsx")
    assert "canCreateTask(status)" in page
    assert "{canCreate && <NewTaskDialog" in page


def test_the_form_is_on_the_licensed_side_of_the_boundary() -> None:
    for name in ("factory-api.ts", "new-task-dialog.tsx"):
        head = (EE / name).read_text(encoding="utf-8")[:300]
        assert "Celmis Enterprise Edition" in head, name
    assert "/api/factory/tasks" in _code(EE / "factory-api.ts")
    assert "POST" not in _code(LIB)  # the reads stay AGPL


def test_the_licence_state_comes_from_the_status_document_alone() -> None:
    lib = _code(LIB)
    assert "export function factoryMode" in lib
    for word in ("licensed", "expires_at", "has_access"):
        assert word in lib
    pages = "\n".join(_code(p) for p in [*PAGES.rglob("*.tsx"), *EE.rglob("*.tsx")])
    assert not re.search(r"status\s*(===|==)\s*(402|403|404|405)", pages.replace("error.status === 404", ""))


def test_the_section_is_reachable_and_follows_the_capability() -> None:
    """The factory is a tab in both shells, gated the same way (the server
    has the factory), and the classic sidebar gains no twelfth section."""
    tabs = _code(WEB / "components" / "section-tabs.tsx")
    agent = tabs[tabs.index("  agent: ["):]
    agent = agent[:agent.index("\n  ],")]
    assert '{ href: "/factory", labelKey: "nav.factory", requiresFeature: "software_factory" }' in agent
    model = _code(WEB / "lib" / "navigation.ts")
    factory = model[model.index('id: "factory"'):]
    factory = factory[:factory.index("\n  },")]
    assert '{ href: "/factory", labelKey: "nav2.tasks", requiresFeature: "software_factory" }' in factory
    assert "/factory" not in _code(WEB / "components" / "app-shell.tsx")


def test_a_gate_is_decided_only_by_who_the_server_would_take_it_from() -> None:
    """The gate buttons are drawn only with a licence in force and the review
    permission the server asks (`can_review`); each decision names the sha256
    of the artifact shown, and its POST lives on the licensed side."""
    gates = _code(PAGES / "_components" / "gates.tsx")
    assert 'licensed && task.can_review === true' in gates
    assert 'if (!may) return <Callout tone="info">{t("factory.gates.noReview")}</Callout>;' in gates
    assert "sha256: artifact.sha256, reason" in gates
    api = _code(EE / "factory-api.ts")
    assert "/${gate}/${verb}`" in api and "sha256: plan.sha256" in api
    page = _code(PAGES / "[id]" / "page.tsx")
    assert "<PlanGate task={task} />" in page and "<ChangesTab task={task} />" in page
