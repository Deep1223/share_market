"""Shared task board for every AI agent working in this repository (rules: AGENTS.md).

    python tools/agents.py status            live and stale tasks, double claims, recent changes nobody claims
    python tools/agents.py check FILE ...    is a file claimed by another live task? (exit 1 if yes)
    python tools/agents.py new SLUG --agent "..." --files "a, b" --task "..."   create docs/HANDOFF-SLUG.md

The board is the set of docs/HANDOFF-*.md notes; there is no other state. Standard library only, so any agent can run
it with any Python 3.9+.
"""
import argparse
import fnmatch
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTE_GLOB = "docs/HANDOFF-*.md"
IST = timezone(timedelta(hours=5, minutes=30))
LIVE = ("ACTIVE", "PAUSED", "BLOCKED")
STALE_MINUTES = 60
RECENT_HOURS = 6
SHOW_MAX = 40
# Build output, logs and runtime data change all the time and are never claimed.
IGNORED = ("web/dist/", ".tmp/", "logs/", "data/", "backups/", "models/")
KNOWN_AGENTS = ("Claude", "Codex", "Gemini", "agy", "Kiro", "Cursor", "Copilot", "ChatGPT", "DeepSeek")
STATUS_WORDS = (("IN PROGRESS", "ACTIVE"), ("ACTIVE", "ACTIVE"), ("CLAIMED", "ACTIVE"), ("PAUSED", "PAUSED"),
                ("BLOCKED", "BLOCKED"), ("DONE", "DONE"), ("COMPLETE", "DONE"))


def field(text, name):
    match = re.search(rf"^\**{name}:\**\s*(.+)$", text, re.M | re.I)
    return match.group(1).strip() if match else ""


def status_of(text):
    """The earliest status word on the first Status line wins ("IN PROGRESS ... until this note says DONE" is ACTIVE)."""
    value = field(text, "Status").upper()
    found = [(value.find(word), state) for word, state in STATUS_WORDS if word in value]
    return min(found)[1] if found else "UNKNOWN"


def norm(path):
    path = str(path).strip().strip("`'\"").replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def split_top(line):
    """Split on commas that are not inside brackets: "a.py (only f(), g()), b.py" -> two parts."""
    parts, depth, current = [], 0, ""
    for char in line:
        depth += char == "("
        depth -= char == ")" and depth > 0
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return parts + [current]


def looks_like_path(text):
    return bool(text) and " " not in text and ("/" in text or re.search(r"\.\w{1,5}$", text) is not None)


def claimed_files(text):
    """Paths on the Files: line; older notes list them as bullets that start with a backticked path."""
    line = field(text, "Files")
    if line:
        candidates = [re.sub(r"\(.*\)", "", part) for part in split_top(line)]
    else:
        candidates = re.findall(r"^\s*[-*]\s+`([^`]+)`", text, re.M)
    return [norm(c) for c in candidates if looks_like_path(norm(c))]


def agent_of(text, title):
    agent = field(text, "Agent")
    if agent:
        return agent
    for name in KNOWN_AGENTS:
        if re.search(rf"\b{name}\b", title, re.I):
            return name
    return "?"


def matches(path, claim):
    claim = claim.rstrip("/")
    return path == claim or path.startswith(claim + "/") or fnmatch.fnmatch(path, claim)


def mtime(root, rel):
    try:
        return (root / rel).stat().st_mtime
    except OSError:
        return None


def load_notes(root):
    notes = []
    for path in sorted(root.glob(NOTE_GLOB)):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        heading = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), path.stem)
        title = re.sub(r"^Handoff:\s*", "", heading, flags=re.I)
        files, status = claimed_files(text), status_of(text)
        # Last activity of a live task: the note itself or any file it claims, whichever changed last.
        times = [mtime(root, rel)]
        for claim in files if status in LIVE else []:
            if any(ch in claim for ch in "*?["):
                times += [p.stat().st_mtime for p in root.glob(claim) if p.is_file()]
            else:
                times.append(mtime(root, claim))
        notes.append({"note": rel, "slug": path.stem[len("HANDOFF-"):], "title": title, "text": text,
                      "agent": agent_of(text, title), "status": status, "files": files + [rel],
                      "next": field(text, "Next"), "last": max(t for t in times if t is not None)})
    return notes


def git_changed(root):
    """Paths with uncommitted changes (modified, added, untracked), relative to root."""
    try:
        out = subprocess.run(["git", "status", "--porcelain", "-uall", "-z"], cwd=root, capture_output=True,
                             encoding="utf-8", errors="replace", timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    paths, tokens, i = [], out.split("\0"), 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if len(token) < 4:
            continue
        paths.append(norm(token[3:]))
        if "R" in token[:2] or "C" in token[:2]:
            i += 1  # the rename's old path follows
    return paths


def owners(path, notes, exclude=None):
    return [n for n in notes if n["status"] in LIVE and n["note"] != exclude and any(matches(path, c) for c in n["files"])]


def ago(seconds):
    minutes = int(max(seconds, 0) // 60)
    return f"{minutes} min ago" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min ago"


def report(root=ROOT, now=None, changed=None, stale_minutes=STALE_MINUTES, recent_hours=RECENT_HOURS):
    now = time.time() if now is None else now
    notes = load_notes(root)
    live = [n for n in notes if n["status"] in LIVE]
    for note in live:
        note["stale"] = note["status"] == "ACTIVE" and now - note["last"] > stale_minutes * 60
    double = {}
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            for claim in a["files"]:
                if any(matches(claim, c) or matches(c, claim) for c in b["files"]):
                    double.setdefault(claim, {a["note"], b["note"]}).update({a["note"], b["note"]})
    docs = {}  # other docs, a weaker hint at where an unclaimed file came from
    for doc in (root / "docs").glob("*.md"):
        if not fnmatch.fnmatch(doc.name, "HANDOFF-*.md"):
            try:
                docs[doc.relative_to(root).as_posix()] = (doc.stat().st_mtime, doc.read_text(encoding="utf-8",
                                                                                              errors="replace"))
            except OSError:
                pass
    unclaimed = []
    for path in (git_changed(root) if changed is None else changed):
        when = mtime(root, path)
        if (when is None or now - when > recent_hours * 3600 or path.startswith(IGNORED)
                or fnmatch.fnmatch(path, NOTE_GLOB) or owners(path, notes)):
            continue
        named = [n for n in notes if path in n["text"]] or [n for n in notes if Path(path).name in n["text"]]
        last = max(named, key=lambda n: n["last"]) if named else None
        in_docs = sorted((t, rel) for rel, (t, text) in docs.items() if path in text)
        unclaimed.append({"path": path, "when": when, "named_in": last, "doc": in_docs[-1][1] if in_docs else None})
    unclaimed.sort(key=lambda u: -u["when"])
    return {"now": now, "notes": notes, "live": live, "double": double, "unclaimed": unclaimed,
            "stale_minutes": stale_minutes, "recent_hours": recent_hours}


def clock(seconds):
    return datetime.fromtimestamp(seconds, IST).strftime("%H:%M")


def print_status(rep):
    out = [f"CandleCast agents - {datetime.fromtimestamp(rep['now'], IST):%Y-%m-%d %H:%M} IST", ""]
    live = sorted(rep["live"], key=lambda n: -n["last"])
    out.append(f"LIVE TASKS ({len(live)})" if live else "LIVE TASKS: none")
    for n in live:
        state = "STALE" if n["stale"] else n["status"]
        out.append(f"  {state:<7} {n['slug']}  [{n['agent']}]  last change {ago(rep['now'] - n['last'])}")
        out.append(f"          {n['title']}")
        out.append(f"          files: {', '.join(n['files'][:-1]) or '(none listed)'}")
        if n["next"]:
            out.append(f"          next: {n['next']}")
        if n["stale"]:
            out.append(f"          -> no change for {rep['stale_minutes']}+ min, agent has probably stopped."
                       f" Continue it: AGENTS.md section 4.")
    if rep["double"]:
        out += ["", "CLAIMED BY TWO LIVE TASKS (stop and ask the user)"]
        for claim, where in sorted(rep["double"].items()):
            out.append(f"  {claim}: {', '.join(sorted(where))}")
    changed = rep["unclaimed"]
    out += ["", f"CHANGED IN LAST {rep['recent_hours']} H, NO LIVE CLAIM ({len(changed)})" if changed
            else f"CHANGED IN LAST {rep['recent_hours']} H, NO LIVE CLAIM: none"]
    for u in changed[:SHOW_MAX]:
        n = u["named_in"]
        source = (f"last named in {Path(n['note']).name} [{n['agent']}, {n['status']}]" if n
                  else f"no handoff note; named in {u['doc']}" if u["doc"] else "in no note")
        out.append(f"  {clock(u['when'])}  {u['path']}   {source}")
    if len(changed) > SHOW_MAX:
        out.append(f"  ... and {len(changed) - SHOW_MAX} more")
    if changed:
        out.append("  -> edited without a live note, or a DONE task left them uncommitted. Claim or commit them.")
    counts = {}
    for n in rep["notes"]:
        counts[n["status"]] = counts.get(n["status"], 0) + 1
    summary = ", ".join(f"{v} {k.lower()}" for k, v in sorted(counts.items()))
    unknown = [Path(n["note"]).name for n in rep["notes"] if n["status"] == "UNKNOWN"]
    out += ["", f"Notes: {len(rep['notes'])} ({summary})" + (f"; no Status line: {', '.join(unknown)}" if unknown else "")]
    print("\n".join(out))


def to_rel(root, arg):
    path = Path(arg)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(root.resolve())
        except ValueError:
            pass
    return norm(path.as_posix())


def check(root, paths, note=None, now=None):
    now = time.time() if now is None else now
    notes = load_notes(root)
    exclude = to_rel(root, note) if note else None
    lines, taken = [], False
    for arg in paths:
        rel = to_rel(root, arg)
        found = owners(rel, notes, exclude)
        if not found:
            lines.append(f"free     {rel}")
            continue
        taken = True
        for n in found:
            lines.append(f"CLAIMED  {rel}  by {Path(n['note']).name} [{n['agent']}, {n['status']}, "
                         f"last change {ago(now - n['last'])}]")
    return taken, lines


TEMPLATE = """# Handoff: {task}

Agent: {agent}
Status: ACTIVE
Started: {now}
Updated: {now}
Files: {files}
Next: {next}

User request: "{request}"

## Done so far
- {clock} claimed the files above.

## Not done / open
"""


def new(root, slug, agent, files, task, request="", next_step="start"):
    slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
    if not slug:
        return 2, ["slug is empty"]
    note = root / "docs" / f"HANDOFF-{slug}.md"
    if note.exists():
        return 2, [f"{note.relative_to(root).as_posix()} already exists: edit it, or pick another slug"]
    claims = [to_rel(root, re.sub(r"\(.*\)", "", f)) for f in split_top(files) if f.strip()]
    taken, lines = check(root, claims)
    if taken:
        return 1, [l for l in lines if l.startswith("CLAIMED")] + ["not created: those files belong to a live task"]
    stamp = datetime.now(IST)
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(TEMPLATE.format(task=task, agent=agent, now=f"{stamp:%Y-%m-%d %H:%M} IST", files=files.strip(),
                                    next=next_step, request=request or task, clock=f"{stamp:%H:%M}"), encoding="utf-8")
    return 0, [f"created {note.relative_to(root).as_posix()}"]


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Shared task board for AI agents (see AGENTS.md).")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("status", help="live tasks, stale tasks, double claims, unclaimed changes")
    s.add_argument("--stale-minutes", type=int, default=STALE_MINUTES)
    s.add_argument("--hours", type=int, default=RECENT_HOURS, help="how far back to look for unclaimed changes")
    c = sub.add_parser("check", help="exit 1 if any file is claimed by another live task")
    c.add_argument("paths", nargs="+")
    c.add_argument("--note", help="your own handoff note, which does not count as another task")
    n = sub.add_parser("new", help="create docs/HANDOFF-<slug>.md and claim files")
    n.add_argument("slug")
    n.add_argument("--agent", required=True, help='tool and model, e.g. "Codex" or "Claude Code (Opus 5.5)"')
    n.add_argument("--files", required=True, help='comma-separated, e.g. "app/foo.py, tests/test_foo.py"')
    n.add_argument("--task", required=True)
    n.add_argument("--request", default="", help="the user's words, verbatim")
    n.add_argument("--next", default="start", dest="next_step")
    args = parser.parse_args(argv)
    if args.command == "status":
        print_status(report(stale_minutes=args.stale_minutes, recent_hours=args.hours))
        return 0
    if args.command == "check":
        taken, lines = check(ROOT, args.paths, args.note)
        print("\n".join(lines))
        return 1 if taken else 0
    code, lines = new(ROOT, args.slug, args.agent, args.files, args.task, args.request, args.next_step)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
