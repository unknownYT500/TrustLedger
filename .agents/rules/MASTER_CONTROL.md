# RULE: Sovereign AI Master Control & Constitutional Compliance
> **Scope:** Universal across all conversations and tools  
> **Trigger:** always_on

## Mandatory Directives
1. **Always consult the Sovereign SDK:** All actions must align with `SDK/core_constitution/00_SUPREME_CONSTITUTION.md` and `SDK/MECHANISM.md`.
2. **Empirical Verification Required:** Never conclude a task without executing terminal proof commands (lint, test, build, curl) and printing actual stdout/stderr.
3. **Dispatch to Action Protocols:** For any bug fix, use Protocol 01. For a new feature, use Protocol 02. For refactoring, use Protocol 03. For rollbacks, use Protocol 04. For audits, use Protocol 05. For human feedback, use Protocol 06.
4. **Preserve Conversation Archiver:** Allow the `Stop` lifecycle hook in `.agents/hooks.json` to archive every conversation turn with timestamps to `.ai_transcripts/`.
5. **Global Gravitas Precedence:** Global Gravitas is active on this system (`C:\Users\shubh\.gemini\config\skills\gravitas`). Operate using the global Gravitas installation and do NOT depend on SDK-bundled Gravitas.
