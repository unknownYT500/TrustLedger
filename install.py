#!/usr/bin/env python3
"""
TrustLedger Cross-Agent Universal Installer.

Installs the `skills/trust-ledger` Agent Skill cleanly into:
- Antigravity (global `~/.gemini/config/skills/` or project `.agents/skills/`)
- Claude Code (global `~/.claude/skills/` or project `.claude/skills/`)
- OpenAI Codex (global `~/.codex/skills/` or project `.codex/skills/`)
- Cursor (global `~/.cursor/skills/` or project `.cursor/skills/`)
- Gemini CLI (global `~/.gemini/skills/` or project `.gemini/skills/`)
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent
SKILL_SRC = REPO_ROOT / "skills" / "trust-ledger"

AGENT_TARGETS: dict[str, tuple[str, str]] = {
    "antigravity": (".gemini/config/skills", ".agents/skills"),
    "claude": (".claude/skills", ".claude/skills"),
    "codex": (".codex/skills", ".codex/skills"),
    "cursor": (".cursor/skills", ".cursor/skills"),
    "gemini-cli": (".gemini/skills", ".gemini/skills"),
}


def resolve_target_dir(agent: str, scope: str, project_dir: Path, home_dir: Path | None = None) -> Path:
    home = home_dir or Path.home()
    global_rel, project_rel = AGENT_TARGETS[agent]
    if scope == "global":
        return home / global_rel / "trust-ledger"
    return project_dir.resolve() / project_rel / "trust-ledger"


def install_skill(dest: Path) -> Path:
    if not (SKILL_SRC / "SKILL.md").is_file():
        raise FileNotFoundError(f"Source skill not found at {SKILL_SRC}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        SKILL_SRC,
        dest,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".trustledger"),
    )
    return dest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Install TrustLedger skill into Antigravity, Claude Code, Codex, Cursor, or Gemini CLI.")
    parser.add_argument(
        "--agent",
        choices=[*AGENT_TARGETS.keys(), "all"],
        default="antigravity",
        help="Target agentic AI tool (default: antigravity).",
    )
    parser.add_argument(
        "--scope",
        choices=["global", "project"],
        default="global",
        help="Install globally for all projects or scoped to --project (default: global).",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path("."),
        help="Project root path when --scope project is used.",
    )
    parser.add_argument(
        "--home-dir",
        type=Path,
        default=None,
        help="Optional home directory override (useful for testing).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    agents = list(AGENT_TARGETS.keys()) if args.agent == "all" else [args.agent]
    installed_paths: list[Path] = []

    for agent in agents:
        dest = resolve_target_dir(agent, args.scope, args.project, home_dir=args.home_dir)
        install_skill(dest)
        installed_paths.append(dest)
        print(f"  [+] Installed trust-ledger for {agent} ({args.scope}) -> {dest}")

    print(f"\n[SUCCESS] TrustLedger installed across {len(installed_paths)} target(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
