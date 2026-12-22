"""The review settings subtitle is not cut short beside the scope picker.

The page header's description is one line and truncates. The scope picker in
the header is about 350px wide, so between 768 and 1023px it left the
description too little room and cut it with an ellipsis. Review settings asks
the header to keep its actions under the title until lg.
"""

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
SHELL = (WEB / "components" / "page-shell.tsx").read_text(encoding="utf-8")
PAGE = (WEB / "components" / "review-settings" / "review-settings.tsx").read_text(encoding="utf-8")


def test_the_header_can_keep_its_actions_under_the_title_until_lg():
    assert 'actionsBeside?: "md" | "lg";' in SHELL
    assert '"lg:flex-row lg:items-start lg:justify-between lg:gap-4"' in SHELL
    assert '"md:flex-row md:items-start md:justify-between md:gap-4"' in SHELL


def test_review_settings_asks_for_it():
    assert 'actionsBeside="lg"' in PAGE
