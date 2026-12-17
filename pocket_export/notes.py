"""Turn a raw Pocket recording into a normalized Note."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class TranscriptLine:
    start: float | None
    speaker: str
    text: str


@dataclass
class Note:
    id: str
    title: str
    recorded_at: datetime  # local time, tz-aware
    summary_md: str = ""
    action_items: list[str] = field(default_factory=list)
    transcript: list[TranscriptLine] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    duration: float | None = None
    language: str = ""
    updated_at: str = ""


# ------------------------------------------------------------------- dates
def parse_datetime(value: Any) -> datetime | None:
    """Parse ISO-8601 strings or Unix timestamps (s or ms) into local tz-aware datetimes."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
            num = float(value)
            if num > 1e11:  # milliseconds
                num /= 1000.0
            dt = datetime.fromtimestamp(num, tz=timezone.utc)
        else:
            text = str(value).strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None
    return dt.astimezone()


# ----------------------------------------------------------- summarization
def _iter_summarizations(raw: Any) -> list[dict]:
    """Accept dict-keyed-by-id, list, or single object shapes."""
    if not raw:
        return []
    if isinstance(raw, list):
        return [s for s in raw if isinstance(s, dict)]
    if isinstance(raw, dict):
        # A single summarization object vs. a mapping of id -> summarization.
        if any(k in raw for k in ("v2", "summary", "markdown", "actionItems")):
            return [raw]
        return [v for v in raw.values() if isinstance(v, dict)]
    return []


def _as_text_list(items: Any) -> list[str]:
    out: list[str] = []
    if isinstance(items, dict):
        # e.g. {"actionItems": [...]} nested one level deeper
        for key in ("actionItems", "items", "bulletPoints"):
            if key in items:
                return _as_text_list(items[key])
        items = list(items.values())
    if not isinstance(items, list):
        return out
    for item in items:
        if isinstance(item, str):
            text = item
        elif isinstance(item, dict):
            text = next((str(item[k]) for k in
                         ("title", "text", "content", "description", "label", "name")
                         if item.get(k)), "")
        else:
            text = ""
        text = text.strip()
        if text:
            out.append(text)
    return out


def extract_summary(raw: Any) -> tuple[str, list[str], str]:
    """Return (summary_markdown, action_items, summary_title) from summarizations."""
    for s in _iter_summarizations(raw):
        body = s.get("v2") if isinstance(s.get("v2"), dict) else s
        summary = body.get("summary")
        md, title = "", ""
        if isinstance(summary, dict):
            md = summary.get("markdown") or summary.get("text") or ""
            title = summary.get("title") or ""
            if not md and summary.get("bulletPoints"):
                md = "\n".join(f"- {b}" for b in _as_text_list(summary["bulletPoints"]))
        elif isinstance(summary, str):
            md = summary
        if not md:
            md = body.get("markdown") or body.get("text") or ""
        actions = _as_text_list(body.get("actionItems") or body.get("action_items") or [])
        if md or actions:
            return md.strip(), actions, title.strip()
    return "", [], ""


# -------------------------------------------------------------- transcript
def extract_transcript(raw: Any) -> list[TranscriptLine]:
    if not raw:
        return []
    segments = raw.get("segments") if isinstance(raw, dict) else raw
    if isinstance(raw, str):
        return [TranscriptLine(None, "", raw.strip())]
    lines: list[TranscriptLine] = []
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        text = (seg.get("text") or seg.get("originalText") or "").strip()
        if not text:
            continue
        speaker = seg.get("speakerName") or seg.get("speaker") or ""
        start = seg.get("start")
        lines.append(TranscriptLine(
            float(start) if isinstance(start, (int, float)) else None,
            str(speaker), text))
    return lines


# ------------------------------------------------------------------- build
def build_note(rec: dict) -> Note:
    summary_md, actions, summary_title = extract_summary(rec.get("summarizations"))
    recorded = (parse_datetime(rec.get("recording_at"))
                or parse_datetime(rec.get("created_at"))
                or datetime.now().astimezone())
    title = (rec.get("title") or summary_title or "").strip() or \
        f"Recording {recorded:%Y-%m-%d %H:%M}"
    tags = [t.get("name") for t in rec.get("tags") or [] if isinstance(t, dict) and t.get("name")]
    duration = rec.get("duration")
    return Note(
        id=str(rec.get("id", "")),
        title=title,
        recorded_at=recorded,
        summary_md=summary_md,
        action_items=actions,
        transcript=extract_transcript(rec.get("transcript")),
        tags=tags,
        duration=float(duration) if isinstance(duration, (int, float)) else None,
        language=rec.get("language") or "",
        updated_at=str(rec.get("updated_at") or ""),
    )
