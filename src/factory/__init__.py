"""Software Factory: tracker tasks → spec → plan → agent run → evidence → approval → PR.

This package holds the CONTRACTS the rest of the feature is built against, so
the pieces (server runner, pipeline, tracker adapters, local companion, engines,
UI) can be written in parallel and meet in the middle:

    states    the task and run states, and which moves between them are legal
    protocol  what a runner and the API say to each other
    engines   what an agent engine is, and where each may use which model source
    trackers  what a tracker adapter provides, and how much its text is trusted
    gitops    the one interface factory code runs git through (safe_git, §17.2)
    patches   a server runner's patch series → bot commits → a pushed refs/celmis/ ref

The design lives in docs/design/ai-sdlc.md (§3, §5.1, §15, §16, §17).
"""
