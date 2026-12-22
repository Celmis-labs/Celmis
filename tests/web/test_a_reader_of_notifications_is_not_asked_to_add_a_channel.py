"""/admin/notifications for a member or an editor with no channels yet.

The empty state said "Add a channel to send finished reviews...", an order
they cannot follow: they get no button, and the notice above the list says
channels are for an owner or admin. Who may not write gets a sentence about
what channels do instead.

Read with comments stripped: a name surviving in prose must not count as the
name surviving in code.
"""

from __future__ import annotations

import json
import re

from tests.web.test_a_configured_reasoning_setting_survives_the_save import (
    WEB,
    _strip_comments,
)

PAGE = WEB / "app" / "(app)" / "admin" / "notifications" / "page.tsx"
MESSAGES = WEB / "lib" / "i18n" / "messages"
KEY = "admin.notifications.emptyDescReadOnly"


def test_the_empty_list_asks_only_who_can_write_to_add_a_channel():
    code = _strip_comments(PAGE.read_text(encoding="utf-8"))
    empty = code.split("empty={{", 1)[1].split("}}", 1)[0]
    assert (
        'description: t(canWrite ? "admin.notifications.emptyDesc" : "admin.notifications.emptyDescReadOnly")'
        in empty
    )
    assert 'description: t("admin.notifications.emptyDesc")' not in code


def test_the_read_only_sentence_is_in_every_language_and_gives_no_order():
    messages = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(MESSAGES.glob("*.json"))}
    assert len(messages) == 16
    for lang, m in messages.items():
        assert m[KEY].strip(), lang
        assert m[KEY] != m["admin.notifications.emptyDesc"], lang
    assert not re.match(r"Add\b", messages["en"][KEY])
