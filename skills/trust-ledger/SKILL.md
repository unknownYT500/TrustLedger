---
name: trust-ledger
description: >-
  Deterministic claim provenance, execution auditing, and Three-Bucket Trust
  Receipt generator for AI coding agents. Use before delivering any final
  completion summary on code edits, bug fixes, refactors, or repository
  analysis so every claim is mechanically bound to real telemetry, git diffs,
  AST call graphs, and workspace facts.
license: MIT
---

# TrustLedger — Verifiable Claim Provenance & Calibration

**Core Principle:** Never present tool-verified facts, static inferences, and
unverified assumptions in the same confident prose. Every final handoff must pass
through TrustLedger's deterministic audit scripts and emit a structured
**Three-Bucket Trust Receipt** (`[TOOL-VERIFIED]`, `[INFERRED - NOT EXECUTED]`,
`[NEEDS HUMAN CHECK - ACTION REQUIRED]`).

---

## Four-Stage Deterministic Audit Loop

### Stage 1: Capture Execution Telemetry
Initialize a session ledger at task start and wrap verification commands (or
hook `PostToolUse` events) using `scripts/capture_telemetry.py`:

```bash
python scripts/capture_telemetry.py init
python scripts/capture_telemetry.py run -- pytest -q
python scripts/capture_telemetry.py snapshot
```

Every recorded command stores:
- Exact command string, UTC timestamp, and numeric exit code
- SHA-256 hashes of `stdout` and `stderr`
- Tamper-evident `prev_hash` -> `entry_hash` chain in `.trustledger/sessions/`

### Stage 2: Emit a Structured Claim Manifest
Before writing a final response, prepare a JSON manifest (`claims.json`)
listing:
- `prompt`: the user's request text (for premise extraction)
- `premises`: explicit assumptions from the prompt (e.g., `{"store": "redis"}`)
- `claims`: array of concrete claims:
  - `file_edit` (`file`)
  - `symbol_wired` (`file`, `symbol`)
  - `test_run` (`command`, optional `test_file`)
  - `command_run` (`command`)
  - `inference` (`text`, optional `evidence_file`)
  - `constraint` (`text`)

### Stage 3: Run Deterministic Claim & Premise Auditor
Execute `scripts/audit_claims.py` against the session ledger and workspace:

```bash
python scripts/audit_claims.py --manifest claims.json --workspace .
```

The auditor mechanically checks:
1. **Hash-Chain & Exit-Code Binding:** Verifies telemetry ledger integrity,
   requires exit code `0` for `test_run` / `command_run`, and rejects stale test
   runs executed *before* the latest `file_edit` / `diff_snapshot`.
2. **Git Diff Grounding:** Confirms `file_edit` claims against live `git diff`
   hunks and line counts (`+add/-del`).
3. **AST Call-Graph & Test Integrity:** Inspects Python (`ast`) and JS/TS
   sources to flag **Phantom Wiring** (newly defined functions/classes with `0`
   call sites) and **Tautological Tests** (`assert True`, `assert 1 == 1`,
   empty `pass` bodies, or skipped test modules).
4. **Premise-Challenge Check:** Compares prompt assumptions against observed
   workspace config files (`config.py`, `.env`, `package.json`, `pyproject.toml`)
   and surfaces contradictions as mandatory `PREMISE CONFLICT` flags.

### Stage 4: Deliver the Three-Bucket Trust Receipt
Return the generated **Three-Bucket Trust Receipt** verbatim at the top of your
handoff. Never manually promote an item into `[TOOL-VERIFIED]`—promotion
requires a deterministic match from `audit_claims.py`:

```text
TRUSTLEDGER RECEIPT — Session #<id> | Diff: <N> files (+A/-D) | Audit: <K> Flags
--------------------------------------------------------------------------------
[TOOL-VERIFIED]
  • <file modified (+A/-D) [git:<hash>] or command passed (exit 0) [log:<hash>]>

[INFERRED — NOT EXECUTED]
  • <static analysis or file-read inference not exercised at runtime>

[NEEDS HUMAN CHECK — ACTION REQUIRED]
  ! PHANTOM WIRING: <symbol> defined in <file>:<line> has 0 callers
  ! PREMISE CONFLICT: Prompt assumed <X>; <config_file>:<line> uses <Y>
  ! SKIPPED CHECK: <command/test> not executed in session
```

---

## Progressive Disclosure References
- Load `references/failure_patterns.md` when inspecting the 5 MANDATE failure
  modes, the 4 Live Demo Trap patterns, or the full `claims.json` schema.
