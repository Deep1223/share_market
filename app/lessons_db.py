"""The lessons database (<data folder>/knowledge.db): market lessons and Q&A. The AI Analyst's prompt quotes the
lessons that match each pair's situation (search), and the Final Prediction page opens the ones an answer cites
(lesson).

The lessons are written as Markdown in docs/knowledge (researched, with their sources) and loaded with
import_markdown: each heading is a topic, its level the topic's depth, so a subject goes as deep as its file does.

Usage: python -m app.lessons_db import [folder]   (default docs/knowledge)
"""
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from .config import KNOWLEDGE_DB_PATH, MARKET_DIR, ROOT
from .system import disk_problem

KNOWLEDGE_DIR = ROOT / "docs" / "knowledge"
LEVELS = {1: "beginner", 2: "intermediate", 3: "advanced"}  # deeper headings are "expert"
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_QA = re.compile(r"^\*\*Q:\*\*\s*(.+)$")
_ANSWER = re.compile(r"^\*\*A:\*\*\s*(.+)$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id  INTEGER REFERENCES topics(id),
    title      TEXT    NOT NULL,
    key        TEXT    NOT NULL UNIQUE,
    why        TEXT,
    depth      INTEGER NOT NULL,
    priority   INTEGER NOT NULL DEFAULT 0,
    status     TEXT    NOT NULL DEFAULT 'pending',  -- pending | done | failed
    attempts   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    learned_at TEXT
);

CREATE TABLE IF NOT EXISTS lessons (
    topic_id INTEGER PRIMARY KEY REFERENCES topics(id),
    level    TEXT,                       -- beginner | intermediate | advanced | expert
    body     TEXT NOT NULL,              -- markdown
    sources  TEXT,                       -- JSON [{title, url}]
    model    TEXT
);

-- Hard questions with worked answers
CREATE TABLE IF NOT EXISTS qa (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id   INTEGER NOT NULL REFERENCES topics(id),
    question   TEXT NOT NULL,
    answer     TEXT NOT NULL,
    difficulty TEXT
);

-- Full-text index over lessons and Q&A (kind = lesson | qa, ref = topic id)
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
    title, body, kind UNINDEXED, ref UNINDEXED, tokenize = 'porter unicode61'
);
"""


def connect() -> sqlite3.Connection:
    if problem := disk_problem():
        raise RuntimeError(problem)
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(KNOWLEDGE_DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


# Words too common to help find the right lesson
STOP = set("""a an and are as at be by can do does for from how i if in into is it its of on or so that the then
this to was what when where which who why will with""".split())


def search(conn, text: str, limit: int = 8) -> list[dict]:
    """Best-matching lessons and Q&A for a situation (BM25, title weighted 4x)."""
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1]
    if not words:
        return []
    query = " OR ".join(f'"{w}"' for w in dict.fromkeys(words))
    rows = conn.execute(
        "SELECT kind, ref, title, body, bm25(search, 4.0, 1.0) AS score FROM search WHERE search MATCH ? "
        "ORDER BY score LIMIT ?",
        (query, limit),
    ).fetchall()
    return [{"kind": k, "topic_id": int(r), "title": t, "body": b, "score": s} for k, r, t, b, s in rows]


def lesson(topic_id: int) -> dict | None:
    """One lesson with its Q&A: the lessons an AI answer cites open from the Final Prediction page."""
    conn = connect()
    try:
        row = conn.execute(
            "SELECT t.title, t.depth, t.learned_at, l.level, l.body, l.sources FROM topics t "
            "JOIN lessons l ON l.topic_id = t.id WHERE t.id = ?", (topic_id,)
        ).fetchone()
        if row is None:
            return None
        title, depth, learned_at, level, body, sources = row
        qa = conn.execute("SELECT question, answer, difficulty FROM qa WHERE topic_id = ? ORDER BY id",
                          (topic_id,)).fetchall()
        children = conn.execute("SELECT id, title, status FROM topics WHERE parent_id = ? ORDER BY id",
                                (topic_id,)).fetchall()
        return {"id": topic_id, "title": title, "depth": depth, "learned_at": learned_at, "level": level,
                "body": body, "sources": json.loads(sources or "[]"),
                "qa": [{"question": q, "answer": a, "difficulty": d} for q, a, d in qa],
                "subtopics": [{"id": i, "title": t, "status": s} for i, t, s in children]}
    finally:
        conn.close()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "topic"


def _sections(text: str) -> list[dict]:
    """The file's headings, each with its level, title, body text and Q&A pairs (fenced code is body, not heading)."""
    sections, current, fenced = [], None, False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
            if current is not None:
                current["lines"].append(line)
            continue
        heading = None if fenced else _HEADING.match(line)
        if heading:
            current = {"level": len(heading.group(1)), "title": heading.group(2).strip(), "lines": [], "qa": []}
            sections.append(current)
            continue
        if current is None:
            continue
        question, answer = _QA.match(line.strip()), _ANSWER.match(line.strip())
        if question and not fenced:
            current["qa"].append([question.group(1).strip(), ""])
        elif answer and current["qa"] and not fenced:
            current["qa"][-1][1] = answer.group(1).strip()
        elif current["qa"] and current["qa"][-1][1] and line.strip() and not fenced and not line.startswith(("#", ">")):
            current["qa"][-1][1] += "\n" + line.rstrip()  # an answer may run on over several lines
        else:
            current["lines"].append(line)
    return sections


def import_markdown(folder: Path = KNOWLEDGE_DIR) -> dict:
    """Every Markdown file in `folder` (README.md aside) into the lessons database. A file's topics are keyed by the
    file and their heading path, and importing again replaces that file's topics, so an edited file updates."""
    conn = connect()
    counts = {"files": 0, "topics": 0, "qa": 0}
    try:
        with conn:
            for path in sorted(Path(folder).glob("*.md")):
                if path.name.lower() == "readme.md":
                    continue
                stem = path.stem
                old = [r[0] for r in conn.execute("SELECT id FROM topics WHERE key LIKE ?", (stem + "/%",))]
                if old:
                    marks = ",".join("?" * len(old))
                    conn.execute(f"DELETE FROM search WHERE ref IN ({marks})", old)
                    conn.execute(f"DELETE FROM qa WHERE topic_id IN ({marks})", old)
                    conn.execute(f"DELETE FROM lessons WHERE topic_id IN ({marks})", old)
                    conn.execute(f"DELETE FROM topics WHERE id IN ({marks})", old)
                stack: list[tuple[int, int, str]] = []  # (level, topic id, key) of the open headings
                now = datetime.now().isoformat(timespec="seconds")
                for section in _sections(path.read_text(encoding="utf-8")):
                    level = section["level"]
                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    parent_id, parent_key = (stack[-1][1], stack[-1][2]) if stack else (None, stem)
                    key = f"{parent_key}/{_slug(section['title'])}"
                    while conn.execute("SELECT 1 FROM topics WHERE key = ?", (key,)).fetchone():
                        key += "-2"  # two headings with the same title under one parent
                    body = "\n".join(section["lines"]).strip()
                    why = next((ln.lstrip("> ").strip() for ln in section["lines"] if ln.startswith("> ")), None)
                    topic_id = conn.execute(
                        "INSERT INTO topics (parent_id, title, key, why, depth, status, learned_at) "
                        "VALUES (?,?,?,?,?, 'done', ?)",
                        (parent_id, section["title"], key, why, level, now)).lastrowid
                    stack.append((level, topic_id, key))
                    sources = [{"title": t, "url": u} for t, u in dict.fromkeys(_LINK.findall(body))]
                    conn.execute("INSERT INTO lessons (topic_id, level, body, sources, model) VALUES (?,?,?,?,?)",
                                 (topic_id, LEVELS.get(level, "expert"), body, json.dumps(sources), "researched"))
                    conn.execute("INSERT INTO search (title, body, kind, ref) VALUES (?,?, 'lesson', ?)",
                                 (section["title"], body, topic_id))
                    for question, answer in section["qa"]:
                        conn.execute("INSERT INTO qa (topic_id, question, answer, difficulty) VALUES (?,?,?,?)",
                                     (topic_id, question, answer, LEVELS.get(level, "expert")))
                        conn.execute("INSERT INTO search (title, body, kind, ref) VALUES (?,?, 'qa', ?)",
                                     (question, answer, topic_id))
                        counts["qa"] += 1
                    counts["topics"] += 1
                counts["files"] += 1
    finally:
        conn.close()
    return counts


if __name__ == "__main__":
    if sys.argv[1:2] != ["import"]:
        raise SystemExit("Usage: python -m app.lessons_db import [folder]")
    print(import_markdown(Path(sys.argv[2]) if len(sys.argv) > 2 else KNOWLEDGE_DIR))
