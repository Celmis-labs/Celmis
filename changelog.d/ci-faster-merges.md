### Changed

- **Pull requests add changelog fragments instead of editing CHANGELOG.md.** Every pull request used to add its entry at the top of `[Unreleased]`, so each merge made every other open pull request conflict there. Each conflict forced a new push and a full re-run of the suite. Fragments live in `changelog.d/` (see its README). `scripts/changelog_collect.py` moves them into the changelog at release.
