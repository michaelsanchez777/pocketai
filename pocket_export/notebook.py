"""Write notes as Markdown files and maintain the NOTEBOOK.md index."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .notes import Note

NOTES_DIR = "notes"
INDEX_FILE = "NOTEBOOK.md"
STATE_FILE = "state.json"
EXCERPT_CHARS = 280


# ------------------------------------------------------------------ helpers
def slugify(text: str, max_len: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    text = re.sub(r"[\s_-]+", "-", text)
    return text[:max_len].strip("-") or "note"


def fmt_clock(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_datetime(dt: datetime) -> str:
    return dt.strftime("%A, %B %d, %Y at %I:%M %p %Z").replace(" 0", " ")


def excerpt(markdown: str, limit: int = EXCERPT_CHARS) -> str:
    """Flatten markdown to one line of plain text, cut at a word boundary."""
    text = re.sub(r"^#+\s*", "", markdown, flags=re.M)          # headings
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)       # bullets
    text = re.sub(r"[*_`>]+", "", text)                        # emphasis
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)        # links
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


# -------------------------------------------------------------- note files
def note_relpath(note: Note) -> Path:
    dt = note.recorded_at
    name = f"{dt:%Y-%m-%d_%H%M}_{slugify(note.title)}.md"
    return Path(NOTES_DIR) / f"{dt:%Y}" / name


def render_note(note: Note) -> str:
    fm = {
        "id": note.id,
        "title": note.title,
        "date": note.recorded_at.isoformat(timespec="seconds"),
        "duration": fmt_clock(note.duration),
        "language": note.language,
        "tags": note.tags,
        "summary": excerpt(note.summary_md),
        "updated_at": note.updated_at,
    }
    # JSON scalars/arrays are valid YAML, which keeps parsing trivial.
    lines = ["---"] + [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fm.items()] + ["---", ""]

    lines += [f"# {note.title}", ""]
    meta = [f"**Recorded:** {fmt_datetime(note.recorded_at)}"]
    if note.duration:
        meta.append(f"**Duration:** {fmt_clock(note.duration)}")
    if note.tags:
        meta.append("**Tags:** " + ", ".join(note.tags))
    lines += ["  \n".join(meta), ""]

    lines += ["## Summary", "", note.summary_md or "_No summary available._", ""]

    if note.action_items:
        lines += ["## Action items", ""]
        for item in note.action_items:
            extra = []
            if item.due:
                extra.append(f"due {item.due.astimezone(timezone.utc):%Y-%m-%d}")  # dates come as UTC midnight
            if item.assignee:
                extra.append(item.assignee)
            suffix = f" _({', '.join(extra)})_" if extra else ""
            lines.append(f"- [{'x' if item.done else ' '}] {item.text}{suffix}")
        lines.append("")

    lines += ["## Transcript", ""]
    if note.transcript:
        for seg in note.transcript:
            stamp = f"[{fmt_clock(seg.start)}] " if seg.start is not None else ""
            who = f"**{seg.speaker}:** " if seg.speaker else ""
            lines.append(f"{stamp}{who}{seg.text}  ")
    else:
        lines.append("_No transcript available._")
    lines.append("")
    return "\n".join(lines)


def write_note(note: Note, out_dir: Path, old_relpath: str | None = None) -> str:
    rel = note_relpath(note)
    path = out_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_note(note), encoding="utf-8")
    # If the title/date changed, drop the stale file.
    if old_relpath and Path(old_relpath) != rel:
        stale = out_dir / old_relpath
        if stale.is_file():
            stale.unlink()
    return rel.as_posix()


# ------------------------------------------------------------------- index
def read_front_matter(path: Path) -> dict:
    data: dict = {}
    with path.open(encoding="utf-8") as fh:
        if fh.readline().strip() != "---":
            return data
        for line in fh:
            line = line.rstrip("\n")
            if line.strip() == "---":
                break
            key, sep, value = line.partition(":")
            if not sep:
                continue
            try:
                data[key.strip()] = json.loads(value.strip())
            except json.JSONDecodeError:
                data[key.strip()] = value.strip()
    return data


def write_index(out_dir: Path) -> int:
    entries = []
    for path in (out_dir / NOTES_DIR).rglob("*.md"):
        fm = read_front_matter(path)
        try:
            dt = datetime.fromisoformat(fm.get("date", ""))
        except (TypeError, ValueError):
            continue
        entries.append((dt, fm, path.relative_to(out_dir).as_posix()))
    entries.sort(key=lambda e: e[0], reverse=True)

    lines = ["# PocketAI Notebook", "",
             f"_{len(entries)} notes · last updated {datetime.now():%Y-%m-%d %H:%M}_", ""]
    current_month = None
    for dt, fm, rel in entries:
        month = f"{dt:%B %Y}"
        if month != current_month:
            lines += [f"## {month}", ""]
            current_month = month
        meta = f"{dt:%a %b %d, %Y · %I:%M %p}".replace(" 0", " ")
        if fm.get("duration"):
            meta += f" · {fm['duration']}"
        if fm.get("tags"):
            meta += " · " + ", ".join(f"`{t}`" for t in fm["tags"])
        link = rel.replace(" ", "%20")
        lines += [f"### [{fm.get('title') or 'Untitled'}]({link})", "",
                  f"*{meta}*", ""]
        if fm.get("summary"):
            lines += [f"{fm['summary']}", ""]

    (out_dir / INDEX_FILE).write_text("\n".join(lines), encoding="utf-8")
    return len(entries)


# ------------------------------------------------------------------- state
def load_state(out_dir: Path) -> dict:
    path = out_dir / STATE_FILE
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def save_state(out_dir: Path, state: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / STATE_FILE).write_text(json.dumps(state, indent=2), encoding="utf-8")
