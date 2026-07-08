# session-triage

A Claude Code skill that helps you decide which old sessions to delete. The `/resume` picker has no delete button, and transcripts pile up — this skill turns them into a reviewable list: one short summary per session, with delete/keep recommendations. It never deletes anything you didn't explicitly list.

## Install

Copy this directory into your skills folder:

```bash
cp -r session-triage ~/.claude/skills/          # or <your CLAUDE_CONFIG_DIR>/skills/
```

## Use

In any project, run `/session-triage` (or just ask: "which sessions can I delete?").

You get a table of the project's past sessions — number, date, branch, size, title, summary, recommendation (🗑/✅/❓). Reply with numbers or ranges ("delete 3-17, 20") and only those sessions are removed.

## How it works

1. `extract_digests.py` parses every session transcript (`<config-dir>/projects/<project>/*.jsonl`) into a small digest: title, dates, branches, first user messages, final assistant output. The current session is excluded automatically.
2. One cheap subagent (haiku) per session summarizes its digest in 1–2 sentences.
3. The main model matches summaries against the current project state (branches, recent work) and recommends what to keep.

## Requirements

Python 3.10+ (stdlib only, no packages).
