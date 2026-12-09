"""Celmis's own skills, served by the server to every client.

The Claude Code plugin teaches an agent how to use the Celmis tools through two
skills (`celmis-search`, `celmis-docs`). An agent in any other client (Codex,
Cursor, Gemini CLI, Hermes, ...) has no plugin, and not every client shows the
server's instructions. The same two texts are therefore served by the server
itself, from this folder, in two ways:

* as the built-in pack ``celmis`` of the `skills` tool: ``skills`` lists it,
  ``skills name=celmis/celmis-search`` opens a skill, ``skills name=celmis`` lists
  the pack (`dev_profile.tools_skills`);
* as the MCP prompts ``celmis-search`` and ``celmis-docs`` on both servers
  (:func:`register_prompts`).

This folder is the canonical source of the two texts. The plugin's copies
(`packaging/claude-plugin/celmis-code/skills/<name>/SKILL.md`) are generated from
it and must stay byte-identical (a test fails when they differ). The Docker image
copies `src/` only, so whatever the server serves lives here.

A workspace pack may also be named ``celmis``. The built-in skills keep their own
two names (``celmis/celmis-search``, ``celmis/celmis-docs``): those always open the
built-in text, so no workspace pack can pass its own text off as Celmis's. Every
other skill and file of that workspace pack stays where it was; see
`dev_profile.tools_skills` for what the listings and ``skills name=celmis`` do then.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

#: The name of the built-in pack, in ``skills name=celmis/<skill>``.
PACK = "celmis"
#: What stands where a workspace pack has ``@v<N>``: a built-in pack has no versions.
TAG = f"{PACK}@built-in"
#: The longest prompt description; the skills' own descriptions are about a thousand
#: characters, which is paid for on every connection by every client that lists prompts.
PROMPT_DESCRIPTION_CHARS = 300

_DIR = Path(__file__).resolve().parent
_FRONT = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Skill:
    name: str
    description: str          # the front matter's, one line
    body: str                 # the text after the front matter
    text: str                 # the whole file, as the plugin's copy has it

    @property
    def ref(self) -> str:
        """``celmis/<name>``: how ``skills name=`` spells it."""
        return f"{PACK}/{self.name}"

    @property
    def summary(self) -> str:
        """The first sentence of the description: one catalogue line."""
        return _SENTENCE_END.split(self.description, maxsplit=1)[0]

    @property
    def sha(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def _parse(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    found = _FRONT.match(text)
    if found is None:
        raise ValueError(f"{path}: a built-in skill needs front matter")
    fields: dict[str, str] = {}
    for line in found.group(1).splitlines():
        key, sep, value = line.partition(": ")
        if sep:
            fields[key.strip()] = value.strip()
    name, description = fields.get("name", ""), fields.get("description", "")
    if not name or not description or name != path.parent.name:
        raise ValueError(f"{path}: name and description must be set, name = the folder")
    return Skill(name, " ".join(description.split()), text[found.end():].strip("\n") + "\n", text)


@cache
def all_skills() -> dict[str, Skill]:
    """Every built-in skill by name, in name order."""
    return {s.name: s for s in sorted((_parse(p) for p in _DIR.glob("*/SKILL.md")),
                                      key=lambda s: s.name)}


def get(name: str) -> Skill | None:
    return all_skills().get((name or "").strip())


def revision() -> str:
    """Eight hex characters that change when any built-in text does (a cursor into a
    listing of them is pinned to it)."""
    blob = "\n".join(f"{s.name}\t{s.sha}" for s in all_skills().values())
    return hashlib.sha256(blob.encode()).hexdigest()[:8]


def prompt_description(skill: Skill) -> str:
    """The skill's description cut at a sentence end to :data:`PROMPT_DESCRIPTION_CHARS`
    (the first sentence alone when that is longer, clipped)."""
    out = ""
    for sentence in _SENTENCE_END.split(skill.description):
        if out and len(out) + 1 + len(sentence) > PROMPT_DESCRIPTION_CHARS:
            break
        out = f"{out} {sentence}".strip()
    if len(out) > PROMPT_DESCRIPTION_CHARS:
        out = out[:PROMPT_DESCRIPTION_CHARS - 1].rstrip() + "…"
    return out


def register_prompts(mcp: Any) -> None:
    """Serve each built-in skill as the MCP prompt of its name on ``mcp``: the body
    without front matter as the message, the trimmed description as the description.

    Both servers call this (`dev_profile.register_code_tools`), so a client that lists
    prompts finds them on either address. Idempotent: FastMCP keeps the first prompt
    of a name and warns on a repeat, so a second call is skipped here."""
    for skill in all_skills().values():
        if mcp._prompt_manager.get_prompt(skill.name) is not None:  # noqa: SLF001
            continue

        def make(body: str):  # noqa: ANN202
            def prompt() -> str:
                return body
            return prompt

        mcp.prompt(name=skill.name, title=skill.name,
                   description=prompt_description(skill))(make(skill.body))
