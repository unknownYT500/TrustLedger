param(
    [ValidateSet("antigravity", "claude", "codex", "cursor", "gemini-cli", "all")]
    [string]$Agent = "antigravity",
    [ValidateSet("global", "project")]
    [string]$Scope = "global",
    [string]$Project = "."
)
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
python "$ScriptDir\install.py" --agent $Agent --scope $Scope --project $Project
