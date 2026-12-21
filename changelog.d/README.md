# Changelog fragments

A pull request does not edit `CHANGELOG.md`. It adds one file here instead,
named after its branch (for example `ui-p4-dependencies.md`):

```markdown
### Changed

- **The bold lead says what is now true for the user.** Then a short, plain
  explanation.
```

Use the headings of `CHANGELOG.md`: `### Added`, `### Changed`, `### Fixed`,
`### Removed`, `### Security`, `### Tests`. One file may hold several.

Why: every pull request used to add its entry at the top of `[Unreleased]`,
so each merge made every other open pull request conflict on that line. Each
conflict forced a new push, and each push re-ran the whole test suite.

At release, `python scripts/changelog_collect.py` moves every fragment into
`[Unreleased]` under its heading and deletes the fragments. Then the version
section is cut as before.
