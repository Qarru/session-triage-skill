---
name: session-triage
description: Triages accumulated Claude Code sessions of a project before manual cleanup, producing per-session summaries and delete/keep recommendations. Use when the user wants to review, summarize, or decide which old sessions to delete from the /resume picker ("clean up my sessions", "triage sessions", "which sessions can I delete").
---

# Session Triage

Produce a reviewable list of a project's past Claude Code sessions — one short summary each — so the user can decide which to delete. This skill NEVER deletes anything the user did not explicitly list.

## Step 1 — Extract digests

Run [extract_digests.py](extract_digests.py) — bundled in this skill's directory, Python 3.10+ stdlib only, no dependencies. Resolve its path against this skill's directory (the working directory stays the project):

```bash
python3 path/to/this/skill/extract_digests.py --out "$(mktemp -d)"
```

By default it targets the current project (cwd) inside `$CLAUDE_CONFIG_DIR` (or `~/.claude`). Useful overrides: a positional project path, `--config-dir`, or `--transcripts-dir` to point straight at any `projects/<sanitized-path>` directory. The current session (from `$CLAUDE_CODE_SESSION_ID`) is excluded automatically; add `--exclude <id>` for anything else.

The script prints a ready overview table (`# | DATE | UMSG | SIZE | BRANCHES | TITLE`) — use it as-is. Do NOT hand-roll python one-liners or f-strings to render tables. Then read `<out>/index.json`: every session has an ordinal `n` (stable, oldest first — this is what the user will reference), id, title, dates, branches, size and its digest path.

## Step 2 — Summarize each session with a cheap model

For every session in the index, spawn a summarizer subagent: `subagent_type: general-purpose`, `model: haiku`. Launch them in parallel batches of ~10 per message — the number is not magic, it just keeps each message manageable; the harness caps concurrent subagents anyway. Do NOT use large models here — summaries must stay cheap. Prompt template:

> Read the file `<out>/digests/<id>.txt` — a digest of one Claude Code session. Reply with ONLY a 1–2 sentence summary: the topic, what was done, and how it ended. No recommendations, no verdicts, no judgement about whether the session is worth keeping.

Summarizers must not judge usefulness — they cannot see the project's current state.

## Step 3 — Orchestrator recommendations

You (the orchestrator) judge usefulness, using context the summarizers lack: active git branches, recent commits, work you know is ongoing. Build a markdown table sorted by `n`:

| # | date | branch | size | title | summary | rec |

`rec` is an emoji only: 🗑 (delete candidate) / ✅ (keep) / ❓ (unsure) — no explanations inside the table. After the table add per-emoji counts, and short one-line reasons ONLY for the ❓ rows. Do not print deletion commands — deletion is a conversation step, not a copy-paste step.

## Step 4 — Deletion (explicit only)

The user replies with ordinals, ranges, or ids (e.g. "delete 3-17, 20"). Map ordinals to session ids via `index.json`, then for each id remove both the transcript and its sidechain dir (if present) under `transcripts_dir` from `index.json`:

```bash
rm <transcripts-dir>/<id>.jsonl
rm -rf <transcripts-dir>/<id>/
```

Report exactly what was deleted. Delete only what the user explicitly listed — never expand the list, never act on your own recommendations alone.
