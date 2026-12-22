"""A workspace member who is not owner or admin reads the dependency audit
but is not offered Run audit, Restart or Cancel. While the role is still
loading the buttons stay, so they do not flash away."""
from pathlib import Path

PAGE = (Path(__file__).resolve().parents[2] / "web/app/(app)/dependencies/page.tsx").read_text()


def test_run_controls_are_gated_on_the_workspace_role():
    assert "useCanManageWorkspace() !== false" in PAGE
    assert "!canRun ? undefined" in PAGE
    assert PAGE.count("canRun") >= 5
