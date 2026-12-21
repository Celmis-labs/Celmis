### Changed

- **CI runs the test suite in four parallel shards, and pull requests add changelog fragments instead of editing CHANGELOG.md.** The single test job took 45-55 minutes and sometimes hit its 60-minute guard. Each merge also made every other open pull request conflict on the top line of `[Unreleased]`, which forced a new push and a full re-run. Fragments live in `changelog.d/` (see its README). `scripts/changelog_collect.py` moves them into the changelog at release.
