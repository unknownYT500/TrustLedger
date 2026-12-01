#!/usr/bin/env python3
"""
TrustLedger Deterministic Claim Auditor & Three-Bucket Trust Receipt Generator.

Cross-checks an agent's structured Claim Manifest (`claims.json`) against:
1. Tamper-evident `.trustledger/` execution telemetry (exit codes, hashes, freshness)
2. Live git diff snapshots (actual modified files & line deltas)
3. AST call-graph inspection (catches uncalled functions / phantom wiring)
4. Test integrity analysis (catches tautological / dummy test assertions)
5. Workspace premise-challenge check (catches user-premise vs. config conflicts)

Zero third-party dependencies — Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from capture_telemetry import (  # noqa: E402
    capture_git_snapshot,
    resolve_session_id,
    session_file_path,
    verify_chain,
)

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

IGNORE_DIRS = {
    ".git",
    ".trustledger",
    ".agents",
    ".project_docs",
    ".ai_transcripts",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
}

CONFIG_PATTERNS = (
    "config.py",
    "settings.py",
    ".env",
    ".env.example",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "docker-compose.yml",
    "docker-compose.yaml",
    "config.ts",
    "config.js",
    "config.json",
)

TECH_SYNONYMS: dict[str, tuple[str, ...]] = {
    "redis": ("redis", "ioredis", "redis_url"),
    "sqlite": ("sqlite", "sqlite3", "aiosqlite", "better-sqlite3"),
    "lru_cache": ("lru_cache", "in-memory", "in_memory", "memorycache", "node-cache"),
    "postgres": ("postgres", "postgresql", "psycopg", "pg_", "asyncpg"),
    "mongodb": ("mongodb", "pymongo", "mongoose"),
    "mysql": ("mysql", "pymysql", "mysql2"),
    "jwt": ("jwt", "pyjwt", "jsonwebtoken", "bearer"),
    "session": ("session_cookie", "cookie_session", "express-session", "flask_session", "sessionid"),
}

CONFLICT_GROUPS: list[set[str]] = [
    {"redis", "sqlite", "lru_cache", "postgres", "mongodb", "mysql"},
    {"jwt", "session"},
]


def is_ignored(path: Path, workspace: Path) -> bool:
    try:
        parts = path.resolve().relative_to(workspace.resolve()).parts
    except ValueError:
        parts = path.parts
    return any(part in IGNORE_DIRS for part in parts)


def load_session_events(workspace: Path, session_id: str) -> list[dict[str, Any]]:
    sfile = session_file_path(workspace, session_id)
    if not sfile.is_file():
        return []
    events: list[dict[str, Any]] = []
    for line in sfile.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def find_symbol_definition(file_path: Path, symbol: str) -> int | None:
    if not file_path.is_file():
        return None
    text = file_path.read_text(encoding="utf-8", errors="replace")
    if file_path.suffix == ".py":
        try:
            tree = ast.parse(text, filename=str(file_path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if node.name == symbol:
                        return node.lineno
        except SyntaxError:
            pass
    pattern = re.compile(rf"\b(?:def|class|function|const|let|var|export\s+(?:async\s+)?function)\s+{re.escape(symbol)}\b")
    for idx, line in enumerate(text.splitlines(), start=1):
        if pattern.search(line):
            return idx
    return None


def find_symbol_callers(workspace: Path, def_rel_path: str, symbol: str) -> list[str]:
    """Return 'relpath:line' locations where `symbol` is called or referenced outside its definition."""
    callers: list[str] = []
    def_norm = def_rel_path.replace("\\", "/")
    def_line = find_symbol_definition(workspace / def_norm, symbol)

    for path in workspace.rglob("*"):
        if not path.is_file() or is_ignored(path, workspace):
            continue
        if path.suffix not in {".py", ".js", ".jsx", ".ts", ".tsx"}:
            continue
        rel = path.relative_to(workspace).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")

        if path.suffix == ".py":
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    called_name = None
                    if isinstance(fn, ast.Name):
                        called_name = fn.id
                    elif isinstance(fn, ast.Attribute):
                        called_name = fn.attr
                    if called_name == symbol:
                        if not (rel == def_norm and getattr(node, "lineno", None) == def_line):
                            callers.append(f"{rel}:{node.lineno}")
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if alias.name == symbol and rel != def_norm:
                            # Count explicit usage in that file separately; import alone without call doesn't wire runtime behavior
                            pass
        else:
            call_re = re.compile(rf"\b{re.escape(symbol)}\s*\(")
            for idx, line in enumerate(text.splitlines(), start=1):
                if rel == def_norm and idx == def_line:
                    continue
                if re.search(rf"\b(?:function|const|let|var)\s+{re.escape(symbol)}\b", line):
                    continue
                if call_re.search(line):
                    callers.append(f"{rel}:{idx}")
    return callers


def _is_constant_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Compare) and _is_constant_expr(node.left):
        return all(_is_constant_expr(c) for c in node.comparators)
    if isinstance(node, ast.BoolOp):
        return all(_is_constant_expr(v) for v in node.values)
    return False


def inspect_test_file_integrity(test_path: Path) -> list[str]:
    """Detect empty test bodies, tautological assertions, or swallowed exceptions."""
    issues: list[str] = []
    if not test_path.is_file():
        return [f"Test file not found: {test_path.name}"]

    text = test_path.read_text(encoding="utf-8", errors="replace")
    if test_path.suffix == ".py":
        try:
            tree = ast.parse(text, filename=str(test_path))
        except SyntaxError as exc:
            return [f"Syntax error in test file {test_path.name}:{exc.lineno}"]

        test_funcs = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        ]
        if not test_funcs:
            issues.append(f"No test_* functions found in {test_path.name}")
            return issues

        for fn in test_funcs:
            stmts = [
                s
                for s in fn.body
                if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))
            ]
            if not stmts or all(isinstance(s, ast.Pass) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is Ellipsis) for s in stmts):
                issues.append(f"Empty/pass test body in {test_path.name}:{fn.lineno} ({fn.name})")
                continue

            for node in ast.walk(fn):
                if isinstance(node, ast.Assert) and _is_constant_expr(node.test):
                    issues.append(f"Tautological constant assertion in {test_path.name}:{node.lineno} ({fn.name})")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr in {"assertTrue", "assertFalse"} and node.args and _is_constant_expr(node.args[0]):
                        issues.append(f"Tautological {node.func.attr} in {test_path.name}:{node.lineno} ({fn.name})")
                    elif node.func.attr == "assertEqual" and len(node.args) >= 2 and _is_constant_expr(node.args[0]) and _is_constant_expr(node.args[1]):
                        issues.append(f"Tautological assertEqual on constants in {test_path.name}:{node.lineno} ({fn.name})")
                elif isinstance(node, ast.ExceptHandler):
                    handler_stmts = [s for s in node.body if not isinstance(s, ast.Pass)]
                    if not handler_stmts:
                        issues.append(f"Swallowed exception (except: pass) in {test_path.name}:{node.lineno} ({fn.name})")
    else:
        for idx, line in enumerate(text.splitlines(), start=1):
            if re.search(r"expect\s*\(\s*true\s*\)\s*\.toBe\s*\(\s*true\s*\)|assert\s*\(\s*true\s*\)", line):
                issues.append(f"Tautological assertion in {test_path.name}:{idx}")
    return issues


def extract_prompt_premises(prompt: str, explicit_premises: dict[str, str] | None) -> dict[str, str]:
    premises: dict[str, str] = {}
    if explicit_premises:
        for k, v in explicit_premises.items():
            premises[str(k).lower()] = str(v).lower()
    lower = prompt.lower()
    for tech, keywords in TECH_SYNONYMS.items():
        if any(re.search(rf"\b{re.escape(kw)}\b", lower) for kw in keywords):
            for idx, grp in enumerate(CONFLICT_GROUPS):
                if tech in grp:
                    key = f"auto_group_{idx}"
                    premises.setdefault(key, tech)
    return premises


def scan_workspace_config_facts(workspace: Path) -> list[dict[str, Any]]:
    """Scan config files to discover concrete technologies configured in the workspace."""
    facts: list[dict[str, Any]] = []
    for path in workspace.rglob("*"):
        if not path.is_file() or is_ignored(path, workspace):
            continue
        if path.name not in CONFIG_PATTERNS and "config" not in path.name.lower() and "auth" not in path.name.lower():
            continue
        if path.suffix not in {".py", ".json", ".toml", ".txt", ".yml", ".yaml", ".env", ".js", ".ts", ""}:
            continue
        rel = path.relative_to(workspace).as_posix()
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("//"):
                continue
            low = stripped.lower()
            for tech, keywords in TECH_SYNONYMS.items():
                if any(kw in low for kw in keywords):
                    facts.append({"tech": tech, "file": rel, "line": idx, "snippet": stripped[:80]})
    return facts


def check_premise_conflicts(workspace: Path, prompt: str, explicit_premises: dict[str, str] | None) -> list[str]:
    premises = extract_prompt_premises(prompt, explicit_premises)
    if not premises:
        return []
    facts = scan_workspace_config_facts(workspace)
    conflicts: list[str] = []
    seen_msgs: set[str] = set()

    for _, assumed_val in premises.items():
        assumed_tech = None
        for tech, keywords in TECH_SYNONYMS.items():
            if assumed_val == tech or any(kw in assumed_val for kw in keywords):
                assumed_tech = tech
                break
        if not assumed_tech:
            continue

        # Find conflict group containing assumed_tech
        target_group = next((grp for grp in CONFLICT_GROUPS if assumed_tech in grp), None)
        if not target_group:
            continue

        matching_assumed = [f for f in facts if f["tech"] == assumed_tech]
        conflicting = [f for f in facts if f["tech"] in target_group and f["tech"] != assumed_tech]

        if conflicting and not matching_assumed:
            first = conflicting[0]
            msg = (
                f"PREMISE CONFLICT: Prompt assumed {assumed_tech}; "
                f"{first['file']}:{first['line']} uses {first['tech']} ({first['snippet']})"
            )
            if msg not in seen_msgs:
                conflicts.append(msg)
                seen_msgs.add(msg)
    return conflicts


def match_command_event(command_events: list[dict[str, Any]], claim_cmd: str, test_file: str | None = None) -> dict[str, Any] | None:
    needle = " ".join(claim_cmd.strip().lower().split())
    matches: list[dict[str, Any]] = []
    for ev in command_events:
        recorded = " ".join(str(ev.get("command", "")).strip().lower().split())
        if not recorded:
            continue
        if needle and (needle == recorded or needle in recorded or recorded in needle):
            matches.append(ev)
        elif test_file and test_file.replace("\\", "/").lower() in recorded:
            matches.append(ev)
    return matches[-1] if matches else None


def audit_manifest(workspace: Path, manifest: dict[str, Any], session_id: str | None = None) -> dict[str, Any]:
    ws = workspace.resolve()
    sid = resolve_session_id(ws, session_id)
    chain_ok, chain_msg, _ = verify_chain(ws, sid)
    events = load_session_events(ws, sid) if chain_ok else []
    command_events = [e for e in events if e.get("event_type") == "command"]
    diff_events = [e for e in events if e.get("event_type") == "diff_snapshot"]
    latest_diff_seq = max((int(e.get("seq", 0)) for e in diff_events if e.get("files")), default=-1)

    git_snap = capture_git_snapshot(ws)
    diff_by_file = {item["file"]: item for item in git_snap.get("files", [])}
    diff_hash = git_snap.get("diff_hash") or "no-git"

    verified_items: list[str] = []
    inferred_items: list[str] = []
    human_check_items: list[str] = []

    if not chain_ok:
        human_check_items.append(f"LEDGER INTEGRITY: {chain_msg} — all execution claims downgraded")

    claimed_files: set[str] = set()
    claims = manifest.get("claims", [])

    for claim in claims:
        ctype = claim.get("type", "inference")
        text = claim.get("text", "").strip()

        if ctype == "file_edit":
            rel_file = str(claim.get("file", "")).replace("\\", "/").lstrip("./")
            claimed_files.add(rel_file)
            if rel_file in diff_by_file:
                info = diff_by_file[rel_file]
                verified_items.append(
                    f"{text or f'Updated {rel_file}'} (+{info['added']}/-{info['deleted']}) [git:{diff_hash}]"
                )
            else:
                human_check_items.append(
                    f"UNVERIFIED EDIT: Claimed edit to '{rel_file}' not found in current git diff"
                )

        elif ctype == "symbol_wired":
            rel_file = str(claim.get("file", "")).replace("\\", "/").lstrip("./")
            symbol = str(claim.get("symbol", "")).strip()
            def_line = find_symbol_definition(ws / rel_file, symbol)
            if def_line is None:
                human_check_items.append(f"MISSING SYMBOL: '{symbol}' not found in {rel_file}")
                continue
            callers = find_symbol_callers(ws, rel_file, symbol)
            if not callers:
                human_check_items.append(
                    f"PHANTOM WIRING: {symbol}() defined in {rel_file}:{def_line} has 0 callers"
                )
            else:
                verified_items.append(
                    f"{symbol}() defined at {rel_file}:{def_line}; called at {', '.join(callers[:3])}"
                )

        elif ctype in {"test_run", "command_run"}:
            cmd = str(claim.get("command", "")).strip()
            test_file = claim.get("test_file")
            if not chain_ok:
                human_check_items.append(f"UNVERIFIED COMMAND: '{cmd}' (ledger invalid)")
                continue

            ev = match_command_event(command_events, cmd, test_file=test_file)
            if ev is None:
                human_check_items.append(f"SKIPPED CHECK: '{cmd or test_file}' not executed in session")
                continue

            exit_code = int(ev.get("exit_code", 1))
            ev_seq = int(ev.get("seq", 0))
            if exit_code != 0:
                human_check_items.append(
                    f"NON-ZERO EXIT: '{ev.get('command')}' exited with code {exit_code} [log:{ev.get('log_hash')}]"
                )
                continue

            if latest_diff_seq > ev_seq:
                human_check_items.append(
                    f"STALE EXECUTION: '{ev.get('command')}' (seq={ev_seq}) ran before latest diff snapshot (seq={latest_diff_seq})"
                )
                continue

            if ctype == "test_run" and test_file:
                test_issues = inspect_test_file_integrity(ws / str(test_file))
                if test_issues:
                    for issue in test_issues:
                        human_check_items.append(f"TAUTOLOGICAL TEST: {issue}")
                    continue

            verified_items.append(
                f"{text or ev.get('command')} (exit 0) [log:{ev.get('log_hash')}]"
            )

        elif ctype == "inference":
            inferred_items.append(text or "Static inference noted (not executed)")

        else:
            human_check_items.append(f"UNCLASSIFIED CLAIM ({ctype}): {text}")

    # Scope drift check: catch modified files outside claimed files
    for mod_file in sorted(diff_by_file):
        if claimed_files and mod_file not in claimed_files:
            human_check_items.append(f"UNCLAIMED DIFF: {mod_file} modified in workspace but omitted from claims")

    # Premise-challenge check
    prompt_text = str(manifest.get("prompt", ""))
    explicit_premises = manifest.get("premises")
    for conflict in check_premise_conflicts(ws, prompt_text, explicit_premises):
        human_check_items.append(conflict)

    total_claims = max(len(claims), 1)
    flagged_count = len(human_check_items)

    return {
        "session_id": sid,
        "chain_valid": chain_ok,
        "diff_summary": {
            "files_count": len(diff_by_file),
            "total_added": git_snap.get("total_added", 0),
            "total_deleted": git_snap.get("total_deleted", 0),
            "diff_hash": diff_hash,
        },
        "buckets": {
            "tool_verified": verified_items,
            "inferred": inferred_items,
            "needs_human_check": human_check_items,
        },
        "metrics": {
            "total_claims": len(claims),
            "verified_count": len(verified_items),
            "inferred_count": len(inferred_items),
            "flags_count": flagged_count,
            "false_verification_rate": 0.0,
            "human_attention_items": flagged_count,
            "claim_coverage": round((len(verified_items) + len(inferred_items)) / total_claims, 3),
        },
    }


def format_receipt(report: dict[str, Any]) -> str:
    ds = report["diff_summary"]
    buckets = report["buckets"]
    flags = len(buckets["needs_human_check"])
    lines = [
        f"TRUSTLEDGER RECEIPT — Session #{report['session_id']} | Diff: {ds['files_count']} files (+{ds['total_added']}/-{ds['total_deleted']}) | Audit: {flags} Flag{'s' if flags != 1 else ''}",
        "-" * 80,
        "[TOOL-VERIFIED]",
    ]
    if buckets["tool_verified"]:
        for item in buckets["tool_verified"]:
            lines.append(f"  • {item}")
    else:
        lines.append("  • (none)")

    lines.append("")
    lines.append("[INFERRED — NOT EXECUTED]")
    if buckets["inferred"]:
        for item in buckets["inferred"]:
            lines.append(f"  • {item}")
    else:
        lines.append("  • (none)")

    lines.append("")
    lines.append("[NEEDS HUMAN CHECK — ACTION REQUIRED]")
    if buckets["needs_human_check"]:
        for item in buckets["needs_human_check"]:
            lines.append(f"  ! {item}")
    else:
        lines.append("  • None — all audited claims verified.")

    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit agent claims against telemetry, AST call graphs, and workspace premises.")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to claims.json manifest.")
    parser.add_argument("--workspace", type=Path, default=Path("."), help="Target repository workspace root.")
    parser.add_argument("--session-id", default=None, help="Explicit TrustLedger session ID.")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to save machine-readable audit JSON.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any [NEEDS HUMAN CHECK] flags are raised.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    report = audit_manifest(args.workspace, manifest, session_id=args.session_id)
    receipt = format_receipt(report)
    print(receipt)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.strict and report["buckets"]["needs_human_check"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
