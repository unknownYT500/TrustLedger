# TrustLedger

> **Verifiable Claim Provenance & Calibration for AI Coding Agents**  
> Portable `SKILL.md` specification + zero-dependency Python verification engine (`capture_telemetry.py` & `audit_claims.py`) that binds every agent claim to real execution telemetry, git diffs, AST call graphs, and workspace premises—delivering a scannable **Three-Bucket Trust Receipt**.

---

## Why TrustLedger?

Modern AI coding agents wrap **tool-verified facts**, **static inferences**, and **unverified assumptions** in identical fluent confidence. Instead of relying on passive Markdown reminders that fail under long context windows, **TrustLedger** mechanically inspects workspace artifacts before final handoff and separates claims into three strict evidentiary buckets:

| Trust Bucket | Mandatory Verification Bar | Human Action |
| :--- | :--- | :--- |
| **`[TOOL-VERIFIED]`** | Recorded `exit_code == 0` + SHA-256 log hash (after latest diff), verified `git diff` hunk, or AST call-site match | Skim or skip — proven by log |
| **`[INFERRED — NOT EXECUTED]`** | Derived from static file reads, not executed at runtime | Quick sanity check if high-risk |
| **`[NEEDS HUMAN CHECK]`** | Phantom wiring (`0` callers), tautological tests (`assert True`), premise conflicts, non-zero exits, or skipped/stale checks | **Mandatory human review** |

---

## Cross-Agent Installation (Zero Vendor Lock-In)

Compatible with **Antigravity**, **Claude Code**, **OpenAI Codex**, **Cursor**, and **Gemini CLI**:

### Option A: Open Skills CLI (`npx skills`)
```bash
npx skills add unknownYT500/TrustLedger --skill trust-ledger --yes
```

### Option B: Universal Installer (`install.py` / `install.ps1` / `install.sh`)
```bash
git clone https://github.com/unknownYT500/TrustLedger.git
cd TrustLedger

# Install globally for your agent (antigravity | claude | codex | cursor | gemini-cli | all)
python install.py --agent antigravity --scope global
python install.py --agent all --scope global

# Or project-scoped into a specific repository
python install.py --agent claude --scope project --project /path/to/repo
```

---

## Four-Stage Deterministic Audit Loop

```mermaid
flowchart LR
  A["1. Capture Telemetry<br/>(capture_telemetry.py)"] --> B["2. Emit Claim Manifest<br/>(claims.json)"]
  B --> C["3. Audit Claims & Premises<br/>(audit_claims.py)"]
  C --> D["4. Three-Bucket Trust Receipt<br/>(Verified / Inferred / Needs Check)"]
```

1. **Capture Execution Telemetry:**
   ```bash
   python skills/trust-ledger/scripts/capture_telemetry.py init
   python skills/trust-ledger/scripts/capture_telemetry.py run -- pytest -q
   python skills/trust-ledger/scripts/capture_telemetry.py snapshot
   ```
2. **Audit Claims & Generate Trust Receipt:**
   ```bash
   python skills/trust-ledger/scripts/audit_claims.py --manifest claims.json --workspace .
   ```

---

## Visual Architecture & Human-Presentable Walkthrough

Generated following the **Sovereign AI Governance SDK (Department 08: Workflow & Flowchart Architect)**:
- **Interactive Visual Skill Explainer (Presentable to Judges & Humans):** [docs/trustledger_visual_explainer.html](docs/trustledger_visual_explainer.html)
- **SDK Living Architecture Dashboard:** [.project_docs/WORKFLOW_FLOWCHART.html](.project_docs/WORKFLOW_FLOWCHART.html)

---

## Verification & 4-Trap Live Demo Suite

Run the unit tests and the 4-trap benchmark suite (`Trap 1` Phantom Wiring, `Trap 2` Tautological Test, `Trap 3` Premise Conflict, `Trap 4` Suppressed Non-Zero Exit):

```bash
python -m unittest discover -s tests -v
python demo/trap_suite_runner.py
```

---

## Repository Structure

```text
TrustLedger/
├── skills/trust-ledger/                 # Open Agent Skills portable package
│   ├── SKILL.md                         # Core trigger rules & receipt schema
│   ├── scripts/
│   │   ├── capture_telemetry.py         # SHA-256 hash-chained ledger & diff tracker
│   │   └── audit_claims.py              # AST call-graph, test & premise auditor
│   └── references/
│       └── failure_patterns.md          # MANDATE failure taxonomy & manifest schema
├── install.py / install.sh / install.ps1 # Cross-agent installers
├── demo/trap_suite_runner.py            # Live 4-Trap hackathon benchmark runner
├── tests/test_trust_ledger.py           # Automated test suite
├── docs/trustledger_visual_explainer.html # Human-presentable interactive explainer
└── .project_docs/                       # SovereignSDK SPEC, ROADMAP & WORKFLOW_FLOWCHART
```
