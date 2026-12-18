from datetime import datetime, timezone

from pocket_export.notebook import read_front_matter, write_index, write_note
from pocket_export.notes import build_note, extract_summary

RECORDING = {
    "id": "rec_123",
    "title": "Weekly sync: Q3 planning",
    "recording_at": "2026-12-15T17:30:00Z",
    "created_at": "2026-12-15T18:00:00Z",
    "updated_at": "2026-12-15T18:05:00Z",
    "duration": 1865,
    "language": "en",
    "state": "completed",
    "tags": [{"id": "t1", "name": "work", "color": "#f00"}],
    "summarizations": {
        "sum_1": {"v2": {
            "summary": {"title": "Q3 planning", "markdown": "## Overview\n- Budget approved\n- Hiring two engineers",
                        "bulletPoints": ["Budget approved"]},
            "actionItems": {"version": "3", "message": None, "actions": [
                {"label": "Send budget to finance", "isCompleted": False,
                 "dueDate": "2027-01-10T00:00:00Z", "assignee": "Alex"},
                {"label": "Post job listing", "isCompleted": True, "dueDate": None, "assignee": ""},
            ]},
        }}
    },
    "transcript": {"segments": [
        {"start": 0, "end": 3, "text": "Let's get started.", "speakerName": "Alex", "speaker": "A"},
        {"start": 65.2, "end": 70, "text": "Budget is approved.", "speaker": "B"},
        {"start": 71, "end": 72, "text": "  "},
    ]},
}


def test_build_note_fields():
    note = build_note(RECORDING)
    assert note.id == "rec_123"
    assert note.title == "Weekly sync: Q3 planning"
    assert note.recorded_at == datetime(2026, 12, 15, 17, 30, tzinfo=timezone.utc)
    assert "Budget approved" in note.summary_md
    assert [a.text for a in note.action_items] == ["Send budget to finance", "Post job listing"]
    assert [a.done for a in note.action_items] == [False, True]
    assert note.action_items[0].assignee == "Alex"
    assert [l.speaker for l in note.transcript] == ["Alex", "B"]
    assert note.tags == ["work"]


def test_summary_shapes():
    assert extract_summary(None) == ("", [], "")
    md, actions, _ = extract_summary([{"summary": "plain text", "action_items": ["x"]}])
    assert md == "plain text" and [a.text for a in actions] == ["x"]
    md, _, _ = extract_summary({"v2": {"summary": {"bulletPoints": ["a", "b"]}}})
    assert md == "- a\n- b"


def test_missing_fields_fallbacks():
    note = build_note({"id": "x", "created_at": 1765900000000})
    assert note.title.startswith("Recording ")
    assert note.summary_md == "" and note.transcript == []


def test_write_note_and_index(tmp_path):
    note = build_note(RECORDING)
    rel = write_note(note, tmp_path)
    path = tmp_path / rel
    text = path.read_text(encoding="utf-8")
    assert "## Summary" in text and "## Action items" in text and "## Transcript" in text
    assert "[01:05] **B:** Budget is approved." in text
    assert "- [ ] Send budget to finance _(due 2027-01-10, Alex)_" in text
    assert "- [x] Post job listing" in text
    assert "- [ ] 3" not in text  # metadata must not leak in as an action item

    fm = read_front_matter(path)
    assert fm["title"] == note.title and fm["tags"] == ["work"]

    # older second note to check ordering
    older = dict(RECORDING, id="rec_0", title="Old idea", recording_at="2026-11-01T09:00:00Z")
    write_note(build_note(older), tmp_path)

    assert write_index(tmp_path) == 2
    index = (tmp_path / "NOTEBOOK.md").read_text(encoding="utf-8")
    assert index.index("Weekly sync") < index.index("Old idea")
    assert "## December 2026" in index and "## November 2026" in index
    assert "Budget approved" in index


def test_renamed_note_removes_stale_file(tmp_path):
    rel1 = write_note(build_note(RECORDING), tmp_path)
    rel2 = write_note(build_note(dict(RECORDING, title="Renamed")), tmp_path, rel1)
    assert rel1 != rel2
    assert not (tmp_path / rel1).exists() and (tmp_path / rel2).exists()
