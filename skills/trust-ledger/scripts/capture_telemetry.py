#!/usr/bin/env python3
"""
TrustLedger Execution Telemetry Capture Engine.

Records tamper-evident (SHA-256 hash-chained) execution telemetry for shell
commands, hook payloads, and git diff snapshots inside `.trustledger/`.
Zero third-party dependencies — Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

LEDGER_DIR_NAME = ".trustledger"
SESSIONS_DIR_NAME = "sessions"
CURRENT_SESSION_FILE = "current_session.json"
GENESIS_HASH = "0" * 64


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def ledger_root(workspace: Path) -> Path:
    return workspace.resolve() / LEDGER_DIR_NAME


def session_file_path(workspace: Path, session_id: str) -> Path:
    return ledger_root(workspace) / SESSIONS_DIR_NAME / f"{session_id}.jsonl"


def resolve_session_id(workspace: Path, explicit_session: str | None) -> str:
    if explicit_session:
        return explicit_session
    pointer = ledger_root(workspace) / CURRENT_SESSION_FILE
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8"))
            sid = data.get("session_id")
            if isinstance(sid, str) and sid:
                return sid
        except (OSError, json.JSONDecodeError):
            pass
    return init_session(workspace, explicit_id=None)


def init_session(workspace: Path, explicit_id: str | None = None) -> str:
    root = ledger_root(workspace)
    sessions_dir = root / SESSIONS_DIR_NAME
    sessions_dir.mkdir(parents=True, exist_ok=True)

    session_id = explicit_id or f"tl-{uuid.uuid4().hex[:8]}"
    pointer = root / CURRENT_SESSION_FILE
    pointer.write_text(
        json.dumps({"session_id": session_id, "created_at": utc_now_iso()}, indent=2),
        encoding="utf-8",
    )

    sfile = session_file_path(workspace, session_id)
    if not sfile.exists():
        append_event(
            workspace,
            session_id,
            {
                "event_type": "session_start",
                "workspace": str(workspace.resolve()),
            },
        )
    return session_id


def read_last_hash(sfile: Path) -> tuple[int, str]:
    if not sfile.is_file():
        return 0, GENESIS_HASH
    lines = [ln for ln in sfile.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return 0, GENESIS_HASH
    last = json.loads(lines[-1])
    return int(last.get("seq", len(lines) - 1)) + 1, str(last.get("entry_hash", GENESIS_HASH))


def append_event(workspace: Path, session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    sfile = session_file_path(workspace, session_id)
    sfile.parent.mkdir(parents=True, exist_ok=True)
    seq, prev_hash = read_last_hash(sfile)

    entry = {
        "seq": seq,
        "session_id": session_id,
        "timestamp": utc_now_iso(),
        **payload,
        "prev_hash": prev_hash,
    }
    entry_hash = sha256_text(canonical_json(entry))
    entry["entry_hash"] = entry_hash

    with sfile.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def verify_chain(workspace: Path, session_id: str) -> tuple[bool, str, int]:
    sfile = session_file_path(workspace, session_id)
    if not sfile.is_file():
        return False, f"Session ledger not found: {sfile}", 0

    expected_prev = GENESIS_HASH
    count = 0
    for idx, line in enumerate(sfile.read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            return False, f"Malformed JSON at line {idx + 1}: {exc}", count

        recorded_hash = entry.get("entry_hash")
        if entry.get("prev_hash") != expected_prev:
            return False, f"Hash-chain break at seq {idx}: prev_hash mismatch", count
        if entry.get("seq") != idx:
            return False, f"Sequence break at line {idx + 1}: got seq={entry.get('seq')}", count

        unsigned = {k: v for k, v in entry.items() if k != "entry_hash"}
        recomputed = sha256_text(canonical_json(unsigned))
        if recorded_hash != recomputed:
            return False, f"Tampered entry detected at seq {idx}: hash mismatch", count

        expected_prev = str(recorded_hash)
        count += 1

    return True, "OK", count


def capture_git_snapshot(workspace: Path) -> dict[str, Any]:
    """Inspect working tree git diff and status safely."""
    ws = str(workspace.resolve())
    is_git = subprocess.run(
        ["git", "-C", ws, "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if is_git.returncode != 0:
        return {"git_available": False, "files": [], "total_added": 0, "total_deleted": 0, "diff_hash": None}

    numstat = subprocess.run(
        ["git", "-C", ws, "diff", "HEAD", "--numstat"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    # Fallback when HEAD doesn't exist yet (fresh git init before first commit)
    if numstat.returncode != 0:
        numstat = subprocess.run(
            ["git", "-C", ws, "diff", "--cached", "--numstat"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    files: list[dict[str, Any]] = []
    total_added = 0
    total_deleted = 0
    for line in numstat.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            add_s, del_s, path_s = parts
            added = int(add_s) if add_s.isdigit() else 0
            deleted = int(del_s) if del_s.isdigit() else 0
            total_added += added
            total_deleted += deleted
            files.append({"file": path_s.replace("\\", "/"), "added": added, "deleted": deleted, "status": "modified"})

    # Also capture untracked files via git status --porcelain
    status_proc = subprocess.run(
        ["git", "-C", ws, "status", "--porcelain"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    seen = {item["file"] for item in files}
    for line in status_proc.stdout.splitlines():
        if len(line) < 4:
            continue
        code = line[:2].strip()
        rel_path = line[3:].strip().strip('"').replace("\\", "/")
        if rel_path.startswith(f"{LEDGER_DIR_NAME}/") or rel_path == LEDGER_DIR_NAME:
            continue
        if rel_path not in seen:
            line_count = 0
            candidate = workspace / rel_path
            if candidate.is_file():
                try:
                    line_count = len(candidate.read_text(encoding="utf-8", errors="replace").splitlines())
                except OSError:
                    line_count = 0
            total_added += line_count
            files.append({"file": rel_path, "added": line_count, "deleted": 0, "status": code or "untracked"})
            seen.add(rel_path)

    diff_raw = subprocess.run(
        ["git", "-C", ws, "diff", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    diff_hash = sha256_text(diff_raw.stdout + "\n" + status_proc.stdout)[:12]
    return {
        "git_available": True,
        "files": files,
        "total_added": total_added,
        "total_deleted": total_deleted,
        "diff_hash": diff_hash,
    }


def cmd_run(workspace: Path, session_id: str, command_parts: list[str]) -> int:
    if command_parts and command_parts[0] == "--":
        command_parts = command_parts[1:]
    if not command_parts:
        print("Error: no command specified after 'run'", file=sys.stderr)
        return 2

    cmd_str = " ".join(command_parts) if len(command_parts) > 1 else command_parts[0]
    use_shell = len(command_parts) == 1
    started = time.monotonic()
    proc = subprocess.run(
        cmd_str if use_shell else command_parts,
        cwd=str(workspace.resolve()),
        shell=use_shell,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    duration_ms = int((time.monotonic() - started) * 1000)

    if proc.stdout:
        sys.stdout.write(proc.stdout)
    if proc.stderr:
        sys.stderr.write(proc.stderr)

    stdout_hash = sha256_text(proc.stdout)
    stderr_hash = sha256_text(proc.stderr)
    combined_hash = sha256_text(proc.stdout + "\n---STDERR---\n" + proc.stderr)

    entry = append_event(
        workspace,
        session_id,
        {
            "event_type": "command",
            "command": cmd_str,
            "exit_code": proc.returncode,
            "duration_ms": duration_ms,
            "stdout_hash": stdout_hash[:12],
            "stderr_hash": stderr_hash[:12],
            "log_hash": combined_hash[:12],
            "stdout_preview": proc.stdout[:500],
            "stderr_preview": proc.stderr[:500],
        },
    )
    print(
        f"[trustledger] seq={entry['seq']} exit={proc.returncode} log={entry['log_hash']} session={session_id}",
        file=sys.stderr,
    )
    return proc.returncode


def cmd_record(workspace: Path, session_id: str, args: argparse.Namespace) -> int:
    if args.from_stdin:
        raw = sys.stdin.read().strip()
        data = json.loads(raw) if raw else {}
        tool_input = data.get("tool_input") or {}
        tool_resp = data.get("tool_response") or {}
        command = (
            args.command
            or data.get("command")
            or tool_input.get("command")
            or tool_input.get("CommandLine")
            or ""
        )
        exit_code = args.exit_code
        if exit_code is None:
            exit_code = data.get("exit_code", tool_resp.get("exit_code", 0))
        stdout_txt = args.stdout or str(data.get("stdout") or tool_resp.get("stdout") or "")
        stderr_txt = args.stderr or str(data.get("stderr") or tool_resp.get("stderr") or "")
    else:
        command = args.command or ""
        exit_code = 0 if args.exit_code is None else args.exit_code
        stdout_txt = args.stdout or ""
        stderr_txt = args.stderr or ""

    if not command:
        print("Error: --command is required when recording telemetry.", file=sys.stderr)
        return 2

    combined_hash = sha256_text(stdout_txt + "\n---STDERR---\n" + stderr_txt)
    entry = append_event(
        workspace,
        session_id,
        {
            "event_type": "command",
            "command": command,
            "exit_code": int(exit_code),
            "duration_ms": 0,
            "stdout_hash": sha256_text(stdout_txt)[:12],
            "stderr_hash": sha256_text(stderr_txt)[:12],
            "log_hash": combined_hash[:12],
            "stdout_preview": stdout_txt[:500],
            "stderr_preview": stderr_txt[:500],
        },
    )
    print(json.dumps({"recorded": True, "seq": entry["seq"], "log_hash": entry["log_hash"], "session_id": session_id}))
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="TrustLedger deterministic telemetry capture CLI.")
    parser.add_argument("--workspace", type=Path, default=Path("."), help="Target repository workspace root.")
    parser.add_argument("--session-id", default=None, help="Explicit TrustLedger session ID.")

    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_init = sub.add_parser("init", help="Initialize a new TrustLedger telemetry session.")
    p_init.add_argument("--id", default=None, help="Optional custom session ID.")

    p_run = sub.add_parser("run", help="Run a shell command and log exit code + output hashes.")
    p_run.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute.")

    p_rec = sub.add_parser("record", help="Record an executed command or hook payload.")
    p_rec.add_argument("--command", default="", help="Executed command string.")
    p_rec.add_argument("--exit-code", type=int, default=None, help="Numeric exit code.")
    p_rec.add_argument("--stdout", default="", help="Captured stdout.")
    p_rec.add_argument("--stderr", default="", help="Captured stderr.")
    p_rec.add_argument("--from-stdin", action="store_true", help="Parse PostToolUse JSON payload from stdin.")

    sub.add_parser("snapshot", help="Capture current git diff snapshot into the session ledger.")
    sub.add_parser("verify-chain", help="Verify SHA-256 hash chain integrity of the session ledger.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ws = args.workspace.resolve()

    if args.subcmd == "init":
        sid = init_session(ws, explicit_id=args.id or args.session_id)
        print(json.dumps({"session_id": sid, "ledger": str(session_file_path(ws, sid))}, indent=2))
        return 0

    sid = resolve_session_id(ws, args.session_id)

    if args.subcmd == "run":
        return cmd_run(ws, sid, args.cmd)
    if args.subcmd == "record":
        return cmd_record(ws, sid, args)
    if args.subcmd == "snapshot":
        snap = capture_git_snapshot(ws)
        entry = append_event(ws, sid, {"event_type": "diff_snapshot", **snap})
        print(json.dumps({"session_id": sid, "seq": entry["seq"], **snap}, indent=2))
        return 0
    if args.subcmd == "verify-chain":
        ok, msg, count = verify_chain(ws, sid)
        print(json.dumps({"session_id": sid, "valid": ok, "entries": count, "message": msg}, indent=2))
        return 0 if ok else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
