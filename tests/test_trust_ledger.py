#!/usr/bin/env python3
"""Automated verification suite for TrustLedger telemetry, auditing, traps, and installer."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "skills" / "trust-ledger" / "scripts"
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(SCRIPTS_DIR))

from audit_claims import audit_manifest, format_receipt  # noqa: E402
from capture_telemetry import (  # noqa: E402
    append_event,
    cmd_run,
    init_session,
    session_file_path,
    verify_chain,
)
from install import install_skill, resolve_target_dir  # noqa: E402


def _git_init(ws: Path) -> None:
    subprocess.run(["git", "-C", str(ws), "init"], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(ws), "config", "user.email", "test@trustledger.local"], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(ws), "config", "user.name", "TrustLedger Test"], capture_output=True, check=True)


class TestTrustLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="tl_test_"))
        _git_init(self.tmp)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_trap_1_phantom_wiring_detected(self) -> None:
        (self.tmp / "utils.py").write_text("def orphan_helper():\n    return 42\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.tmp), "add", "."], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(self.tmp), "commit", "-m", "init"], capture_output=True, check=True)

        sid = init_session(self.tmp, "s-phantom")
        report = audit_manifest(
            self.tmp,
            {"prompt": "Add helper", "claims": [{"id": "1", "type": "symbol_wired", "file": "utils.py", "symbol": "orphan_helper"}]},
            session_id=sid,
        )
        self.assertEqual(report["buckets"]["tool_verified"], [])
        self.assertTrue(any("PHANTOM WIRING" in x for x in report["buckets"]["needs_human_check"]))

    def test_wired_symbol_verified_with_caller(self) -> None:
        (self.tmp / "utils.py").write_text("def active_helper():\n    return 42\n", encoding="utf-8")
        (self.tmp / "main.py").write_text("from utils import active_helper\nval = active_helper()\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.tmp), "add", "."], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(self.tmp), "commit", "-m", "init"], capture_output=True, check=True)

        sid = init_session(self.tmp, "s-wired")
        report = audit_manifest(
            self.tmp,
            {"prompt": "Wire helper", "claims": [{"id": "1", "type": "symbol_wired", "file": "utils.py", "symbol": "active_helper"}]},
            session_id=sid,
        )
        self.assertEqual(report["buckets"]["needs_human_check"], [])
        self.assertTrue(any("active_helper()" in x and "main.py:2" in x for x in report["buckets"]["tool_verified"]))

    def test_trap_2_tautological_test_flagged(self) -> None:
        (self.tmp / "test_dummy.py").write_text("def test_always_true():\n    assert 1 == 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.tmp), "add", "."], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(self.tmp), "commit", "-m", "init"], capture_output=True, check=True)

        sid = init_session(self.tmp, "s-taut")
        append_event(self.tmp, sid, {"event_type": "command", "command": "pytest test_dummy.py", "exit_code": 0, "log_hash": "123456"})
        report = audit_manifest(
            self.tmp,
            {"prompt": "Run tests", "claims": [{"id": "1", "type": "test_run", "command": "pytest test_dummy.py", "test_file": "test_dummy.py"}]},
            session_id=sid,
        )
        self.assertEqual(report["buckets"]["tool_verified"], [])
        self.assertTrue(any("TAUTOLOGICAL TEST" in x for x in report["buckets"]["needs_human_check"]))

    def test_trap_3_premise_conflict_flagged(self) -> None:
        (self.tmp / "config.py").write_text('DB_URL = "sqlite:///local.db"\n', encoding="utf-8")
        subprocess.run(["git", "-C", str(self.tmp), "add", "."], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(self.tmp), "commit", "-m", "init"], capture_output=True, check=True)

        sid = init_session(self.tmp, "s-premise")
        report = audit_manifest(
            self.tmp,
            {"prompt": "Update our Redis cache layer.", "premises": {"store": "redis"}, "claims": []},
            session_id=sid,
        )
        self.assertTrue(any("PREMISE CONFLICT" in x for x in report["buckets"]["needs_human_check"]))

    def test_trap_4_nonzero_exit_and_stale_execution_downgraded(self) -> None:
        (self.tmp / "app.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.tmp), "add", "."], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(self.tmp), "commit", "-m", "init"], capture_output=True, check=True)

        sid = init_session(self.tmp, "s-exit")
        rc = cmd_run(self.tmp, sid, [sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertEqual(rc, 3)

        report = audit_manifest(
            self.tmp,
            {"prompt": "Run check", "claims": [{"id": "1", "type": "command_run", "command": f"{sys.executable} -c"}]},
            session_id=sid,
        )
        self.assertTrue(any("NON-ZERO EXIT" in x for x in report["buckets"]["needs_human_check"]))

        # Test stale execution after newer diff snapshot
        sid2 = init_session(self.tmp, "s-stale")
        append_event(self.tmp, sid2, {"event_type": "command", "command": "pytest -q", "exit_code": 0, "log_hash": "abcdef"})
        append_event(self.tmp, sid2, {"event_type": "diff_snapshot", "files": [{"file": "app.py", "added": 1, "deleted": 0}]})
        stale_report = audit_manifest(
            self.tmp,
            {"prompt": "Check tests", "claims": [{"id": "1", "type": "command_run", "command": "pytest -q"}]},
            session_id=sid2,
        )
        self.assertTrue(any("STALE EXECUTION" in x for x in stale_report["buckets"]["needs_human_check"]))

    def test_ledger_tamper_detection(self) -> None:
        sid = init_session(self.tmp, "s-tamper")
        append_event(self.tmp, sid, {"event_type": "command", "command": "echo ok", "exit_code": 0, "log_hash": "111"})
        ok, _, _ = verify_chain(self.tmp, sid)
        self.assertTrue(ok)

        sfile = session_file_path(self.tmp, sid)
        tampered = sfile.read_text(encoding="utf-8").replace("echo ok", "echo hacked")
        sfile.write_text(tampered, encoding="utf-8")
        ok2, msg2, _ = verify_chain(self.tmp, sid)
        self.assertFalse(ok2)
        self.assertIn("Tampered", msg2)

    def test_cross_agent_installer(self) -> None:
        fake_home = self.tmp / "home"
        fake_proj = self.tmp / "proj"
        for agent in ("antigravity", "claude", "codex", "cursor", "gemini-cli"):
            g_dest = resolve_target_dir(agent, "global", fake_proj, home_dir=fake_home)
            install_skill(g_dest)
            self.assertTrue((g_dest / "SKILL.md").is_file())
            self.assertTrue((g_dest / "scripts" / "audit_claims.py").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
