#!/usr/bin/env python3
"""Red/Yellow/Green gate for employee CSVs, as a CLI and a Claude Code hook.

Framework: https://nickdowler.com/writing/the-pii-problem/
"""
import argparse
import csv
import glob
import io
import json
import os
import re
import shlex
import sys
from pathlib import Path

# Never shared, on any plan.
RED = re.compile(
    r"\bssn\b|social ?security"
    r"|salar|compensation|\bcomp\b|\bcompa\b|\bpay|\bwages?\b|bonus|commission|hourly ?rate"
    r"|health|medical|dental|insurance|diagnos|disabilit|dependent"
    r"|benefits? ?(tier|election|level)|coverage ?(tier|level)|\belections?\b"
    r"|disciplin|\bpip\b|written ?warning|corrective ?action"
    r"|\bvisa|immigra|citizenship|work ?auth|\bi ?9\b"
    r"|background ?check|criminal"
    r"|sexual ?orientation"
    r"|\bunion"
)
SSN_VALUE = re.compile(r"(?<!\d)\d{3}[- ]\d{2}[- ]\d{4}(?!\d)")

GREEN = {"benefits plan name", "benefit plan name", "headcount", "job title count", "hires"}

# The article's eight fields that cover most analyses (benefits plan name is in GREEN).
DEFAULT_NEED = {
    "employee id", "emp id", "department", "dept", "title", "job title",
    "start date", "hire date", "location", "work location", "manager id",
    "employment status",
}
YELLOW = DEFAULT_NEED | {
    "name", "full name", "employee name", "first name", "last name", "preferred name",
    "email", "work email", "email address", "manager", "manager name",
}


def normalize(header):
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", header)
    return re.sub(r"[\W_]+", " ", spaced).strip().lower()


def load(path):
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")  # Excel's plain "CSV" format on Windows
    return list(csv.reader(io.StringIO(text, newline="")))


def scan(rows, need):
    """Return one (tier, keep, label) per column. Unrecognized columns count as yellow."""
    width = max(map(len, rows), default=0)
    header = rows[0] if rows else []
    columns = []
    for i in range(width):
        name = normalize(header[i]) if i < len(header) else ""
        # Unrecognized headers are not echoed: in a headerless file they are data.
        label = f"column {i + 1} (unrecognized header)"
        if name in GREEN:
            tier, label = "green", name
        elif RED.search(name):
            tier, label = "red", name
        else:
            tier = "yellow"
            if name in YELLOW:
                label = name
        if any(i < len(row) and SSN_VALUE.search(row[i]) for row in rows):
            tier, label = "red", f"column {i + 1} (SSN pattern in values)"
        keep = tier == "green" or (tier == "yellow" and name in need)
        columns.append((tier, keep, label))
    return columns


def report(columns):
    groups = (
        ("RED, blocked", [c[2] for c in columns if c[0] == "red"]),
        ("YELLOW, not needed", [c[2] for c in columns if c[0] == "yellow" and not c[1]]),
        ("YELLOW, kept", [c[2] for c in columns if c[0] == "yellow" and c[1]]),
        ("GREEN", [c[2] for c in columns if c[0] == "green"]),
    )
    return "\n".join(f"{title}: {', '.join(labels)}" for title, labels in groups if labels)


def is_own_command(command, cwd):
    """True only for a lone `python hr_pii_gate.py ...`, with nothing chained or substituted."""
    unquoted = re.sub(r'"[^"$`]*"', "", command)
    if re.search(r"[;&|<>()$`\r\n]", unquoted):
        return False
    words = shlex.split(command)
    return (
        len(words) > 1
        and Path(words[0]).name.startswith("python")
        and (cwd / words[1]).resolve() == Path(__file__).resolve()
    )


def csv_paths(event):
    """CSV files that a hook event is about to put in front of Claude."""
    cwd = Path(event.get("cwd") or ".")
    tool = event.get("tool_input") or {}
    # shortcut: only .csv paths spelled out in the call are seen, not `cat data/*` or a script
    # that opens the file itself; add an OS-level sandbox if you need to stop those.
    if "prompt" in event:
        found = re.findall(r'@"([^"]+\.csv)"|@([^\s"]+\.csv)', event["prompt"], re.I)
    elif "command" in tool:
        if is_own_command(tool["command"], cwd):
            return []
        found = re.findall(
            r""""([^"]+\.csv)"|'([^']+\.csv)'|([^\s"'|<>;&=()]+\.csv)""", tool["command"], re.I
        )
    else:
        target = tool.get("file_path") or tool.get("path") or ""
        found = [(target,)] if target.lower().endswith(".csv") else []

    paths = []
    for name in ("".join(groups) for groups in found):
        if os.name == "nt":
            name = re.sub(r"^/([a-zA-Z])/", r"\1:/", name)  # Git Bash drive paths
        full = cwd / os.path.expanduser(os.path.expandvars(name))
        paths += [full] if full.is_file() else map(Path, glob.glob(str(full)))
    return [p for p in paths if p.is_file()]


def hook(need, need_arg):
    messages = []
    for path in csv_paths(json.load(sys.stdin.buffer)):
        columns = scan(load(path), need)
        if all(keep for _, keep, _ in columns):
            continue
        command = (
            f'{Path(sys.executable).stem} "{Path(__file__).resolve().as_posix()}" '
            f'"{path.as_posix()}" --out "{path.with_suffix(".clean.csv").as_posix()}"'
        )
        if need_arg:
            command += f' --need "{need_arg}"'
        messages.append(
            f"hr-pii-gate blocked {path.name}\n{report(columns)}\n"
            f"Make a minimized copy and use that instead:\n  {command}"
        )
    if messages:
        print("\n\n".join(messages), file=sys.stderr)
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description="Red/Yellow/Green gate for employee CSVs.")
    parser.add_argument("csv", nargs="?", help="CSV file to scan")
    parser.add_argument("--need", help="comma-separated yellow columns to keep, replacing the default list")
    parser.add_argument("--out", help="write a copy without red and unneeded yellow columns")
    parser.add_argument("--hook", action="store_true", help="read a Claude Code hook event from stdin")
    args = parser.parse_args()
    need = DEFAULT_NEED
    if args.need is not None:
        need = {normalize(n) for n in args.need.split(",")} - {""}

    if args.hook:
        try:
            return hook(need, args.need)
        except Exception as error:  # Claude Code lets the call through on any exit code but 2
            print(f"hr-pii-gate could not check this, so it is blocked: {type(error).__name__}", file=sys.stderr)
            return 2

    if not args.csv:
        parser.error("a CSV file is required")
    try:
        rows = load(args.csv)
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        parser.error(f"cannot read {args.csv}: {type(error).__name__}")
    columns = scan(rows, need)
    if args.need is not None:
        names = {normalize(h): columns[i][0] for i, h in enumerate(rows[0] if rows else [])}
        for name in sorted(need):
            if name not in names:
                parser.error(f"--need {name}: no such column")
            if names[name] == "red":
                parser.error(f"--need {name}: red data is never kept")
    print(report(columns))

    if not args.out:
        return 0 if all(keep for _, keep, _ in columns) else 1
    kept = [i for i, column in enumerate(columns) if column[1]]
    if not kept:
        parser.error("no columns left to write")
    try:
        with open(args.out, "x", newline="", encoding="utf-8") as f:  # "x": never overwrite
            csv.writer(f).writerows([row[i] if i < len(row) else "" for i in kept] for row in rows)
    except OSError as error:
        parser.error(f"cannot write {args.out}: {error.strerror}")
    print(f"Wrote {args.out} with {len(kept)} of {len(columns)} columns.")
    if any(columns[i][0] == "yellow" for i in kept):
        print("It still holds yellow data: Team or Enterprise plan only.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
