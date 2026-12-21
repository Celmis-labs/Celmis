# Celmis on the Martian offline set: the files behind the table

The Results section of the main README is built from these files.

| File | What it is |
|---|---|
| `claude-opus-4-5-20251101/evaluations.json` | The judge's verdict on every Celmis comment, per pull request: true positives, false positives, false negatives |
| `claude-sonnet-4-5-20250929/evaluations.json` | The same, Claude Sonnet 4.5 as the judge |
| `gpt-5.2/evaluations.json` | The same, GPT-5.2 as the judge |
| `cost.json` | Model spend for the whole run, read from Celmis's own `llm_spend` table: USD, tokens in and out, per review agent |
| `offline_table.py` | Merges one of these files with Martian's published evaluations for the same judge and ranks every tool by F1 |

The run: 25 August 2026, 50 pull requests, `gemini-3.6-flash` at temperature 0.1 with no
reasoning tokens, on a build from before the public history of this repository starts
(internal commit `e0db376`; the first public commit is release v0.1.0 of 26 August).
The judges and their prompts are Martian's own, run through Martian's pipeline.

## Reproduce the table

```bash
git clone https://github.com/withmartian/code-review-benchmark
python3 bench/martian-offline/offline_table.py code-review-benchmark anthropic_claude-sonnet-4-5-20250929
```

The other judges are `anthropic_claude-opus-4-5-20251101` and `openai_gpt-5.2`. Martian's
rows are read as published, and nobody is re-scored. On Martian's repository as of
18 December 2026 (commit `268e69c`), Celmis is 17th of 50 under all three judges, the same
place as on the August snapshot the README was first written against.

This reproduces the table from the published verdicts. Re-running the review itself needs
the 50 pull requests forked to an account the tool can comment on, a model key, and
Martian's pipeline (`step0_fork_prs` to `step3_judge_comments`).
