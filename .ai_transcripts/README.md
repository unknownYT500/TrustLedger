# AI Conversation & Trajectory Transcripts
> **Project:** TrustLedger  
> **Archiving Engine:** Sovereign SDK Conversation Archiver  
> **Trigger:** Automated Antigravity `Stop` Lifecycle Hook (`.agents/hooks.json`)

## Overview
All conversations with AI agents during the build, audit, and refactor phases are automatically archived here as timestamped Markdown files (`conversation_<id>_<timestamp>.md`).

Each archived transcript captures:
- Exact cleaned user prompts with UTC timestamps
- Complete agent reasoning, plans, and architectural responses
- Expandable logs of every tool call, parameter, and execution result
- Full auditability for git commits, architectural retrospectives, and compliance audits

## Manual Archiving
You can also trigger manual archiving of any active conversation at any time:
```bash
python ./.agents/scripts/archive_conversation.py --conversation-id <CONVERSATION_ID>
```
