#!/usr/bin/env python3
"""Extract compact per-session digests from Claude Code session transcripts.

Reads every ``<session-id>.jsonl`` in a project's transcript directory and
produces one small human-readable digest per session plus an ``index.json``
with metadata. Digests are sized to fit comfortably into a cheap summarizer
model's context; raw transcripts (which can be megabytes) are never needed
downstream.

Usage:
    extract_digests.py [PROJECT_PATH] [--config-dir DIR]
                       [--transcripts-dir DIR] [--out OUT_DIR]

Transcript directory resolution: ``--transcripts-dir`` wins; otherwise
``<config-dir>/projects/<sanitized-project-path>`` where config-dir is
``--config-dir``, ``$CLAUDE_CONFIG_DIR`` or ``~/.claude``, and the project
path (default: cwd) is sanitized the way Claude Code does it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MAX_USER_MESSAGES = 15
USER_TEXT_LIMIT = 500
ASSISTANT_TEXT_LIMIT = 800
ASSISTANT_TAIL = 2
DIGEST_CHAR_LIMIT = 6000

STRIP_TAGS = re.compile(
    r"<(local-command-caveat|system-reminder)>.*?</\1>", re.DOTALL
)


@dataclass
class SessionDigest:
    session_id: str
    size_bytes: int
    title: str | None = None
    first_ts: str | None = None
    last_ts: str | None = None
    branches: set[str] = field(default_factory=set)
    user_texts: list[str] = field(default_factory=list)
    user_message_count: int = 0
    assistant_tail: list[str] = field(default_factory=list)

    n: int = 0

    def meta(self) -> dict[str, object]:
        return {
            "n": self.n,
            "id": self.session_id,
            "title": self.title,
            "first_ts": self.first_ts,
            "last_ts": self.last_ts,
            "branches": sorted(self.branches),
            "size_bytes": self.size_bytes,
            "user_messages": self.user_message_count,
            "digest": f"digests/{self.session_id}.txt",
        }

    def render(self) -> str:
        size_kb = self.size_bytes / 1024
        lines = [
            f"Session: {self.session_id}",
            f"Title: {self.title or '(none)'}",
            f"Period: {self.first_ts or '?'} .. {self.last_ts or '?'}",
            f"Branches: {', '.join(sorted(self.branches)) or '(unknown)'}",
            f"Size: {size_kb:.1f} KB, user messages: {self.user_message_count}",
            "",
            f"## User messages (first {MAX_USER_MESSAGES})",
        ]
        lines += [f"[{i}] {t}" for i, t in enumerate(self.user_texts, 1)] or ["(none)"]
        lines += ["", "## Final assistant output"]
        lines += self.assistant_tail or ["(none)"]
        text = "\n".join(lines)
        if len(text) > DIGEST_CHAR_LIMIT:
            text = text[:DIGEST_CHAR_LIMIT] + "\n[digest truncated]"
        return text


def sanitize_project_path(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def resolve_transcripts_dir(args: argparse.Namespace) -> Path:
    if args.transcripts_dir:
        return Path(args.transcripts_dir).expanduser()
    config_dir = Path(
        args.config_dir
        or os.environ.get("CLAUDE_CONFIG_DIR")
        or Path.home() / ".claude"
    ).expanduser()
    project = Path(args.project_path or Path.cwd()).expanduser().resolve()
    return config_dir / "projects" / sanitize_project_path(project)


def clean_text(text: str) -> str:
    return STRIP_TAGS.sub("", text).strip()


def text_from_content(content: object) -> str | None:
    """Plain text of a message; None if it carries no text (e.g. tool results)."""
    if isinstance(content, str):
        return clean_text(content) or None
    if isinstance(content, list):
        parts = [
            b["text"]
            for b in content
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text")
        ]
        if parts:
            return clean_text("\n".join(parts)) or None
    return None


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def process_session(path: Path) -> SessionDigest:
    digest = SessionDigest(session_id=path.stem, size_bytes=path.stat().st_size)
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            entry_type = entry.get("type")
            if entry_type == "ai-title":
                digest.title = entry.get("aiTitle") or digest.title
                continue
            if entry_type not in ("user", "assistant"):
                continue
            ts = entry.get("timestamp")
            if isinstance(ts, str):
                digest.first_ts = min(digest.first_ts or ts, ts)
                digest.last_ts = max(digest.last_ts or ts, ts)
            branch = entry.get("gitBranch")
            if branch:
                digest.branches.add(branch)
            message = entry.get("message")
            if not isinstance(message, dict):
                continue
            text = text_from_content(message.get("content"))
            if text is None:
                continue
            if entry_type == "user" and not entry.get("isMeta"):
                digest.user_message_count += 1
                if len(digest.user_texts) < MAX_USER_MESSAGES:
                    digest.user_texts.append(truncate(text, USER_TEXT_LIMIT))
            elif entry_type == "assistant":
                digest.assistant_tail.append(truncate(text, ASSISTANT_TEXT_LIMIT))
                del digest.assistant_tail[:-ASSISTANT_TAIL]
    return digest


def overview_table(sessions: list[dict[str, object]]) -> str:
    header = ("#", "DATE", "UMSG", "SIZE", "BRANCHES", "TITLE")
    rows = [
        (
            str(s["n"]),
            str(s["last_ts"] or "?")[:10],
            str(s["user_messages"]),
            f"{int(str(s['size_bytes'])) // 1024}K",
            ", ".join(map(str, s["branches"]))[:32] or "-",
            str(s["title"] or "(no title)"),
        )
        for s in sessions
    ]
    widths = [max(len(r[i]) for r in (header, *rows)) for i in range(5)]
    right_aligned = {0, 2, 3}
    lines = []
    for r in (header, *rows):
        cells = [
            r[i].rjust(widths[i]) if i in right_aligned else r[i].ljust(widths[i])
            for i in range(5)
        ]
        lines.append("  ".join(cells) + "  " + r[5])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_path", nargs="?", help="project dir (default: cwd)")
    parser.add_argument("--config-dir", help="Claude config dir (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    parser.add_argument("--transcripts-dir", help="transcript dir, overrides project/config resolution")
    parser.add_argument("--out", help="output dir (default: a fresh temp dir)")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="SESSION_ID",
        help="session id to skip (repeatable); the current session from $CLAUDE_CODE_SESSION_ID is always skipped",
    )
    args = parser.parse_args()

    transcripts_dir = resolve_transcripts_dir(args)
    if not transcripts_dir.is_dir():
        print(f"error: transcript directory not found: {transcripts_dir}", file=sys.stderr)
        return 1

    out_dir = Path(args.out).expanduser() if args.out else Path(tempfile.mkdtemp(prefix="session-triage-"))
    digests_dir = out_dir / "digests"
    digests_dir.mkdir(parents=True, exist_ok=True)

    excluded_ids = set(args.exclude)
    current_session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if current_session:
        excluded_ids.add(current_session)

    digests = []
    excluded_found = []
    for jsonl in sorted(transcripts_dir.glob("*.jsonl")):
        if jsonl.stem in excluded_ids:
            excluded_found.append(jsonl.stem)
            continue
        digest = process_session(jsonl)
        (digests_dir / f"{digest.session_id}.txt").write_text(digest.render(), encoding="utf-8")
        digests.append(digest)

    digests.sort(key=lambda d: d.last_ts or "")
    for i, digest in enumerate(digests, 1):
        digest.n = i
    sessions = [d.meta() for d in digests]

    (out_dir / "index.json").write_text(
        json.dumps({"transcripts_dir": str(transcripts_dir), "sessions": sessions}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(overview_table(sessions))
    print()
    print(f"{len(sessions)} sessions from {transcripts_dir}")
    for session_id in excluded_found:
        marker = " (current session)" if session_id == current_session else ""
        print(f"excluded: {session_id}{marker}")
    print(f"output: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
