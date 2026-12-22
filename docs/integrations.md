# AI & IDE Integrations (MCP)

TederCLI exposes one shared `service.py` layer through the `antenna mcp` stdio server.
Copy the ready-made config for your tool — zero extra build or port required.

> Prerequisite: `python -m pip install "antenna-cli[mcp]"` (add `hfss,fab,plot,optimize` on licensed Windows hosts).

---

## Antigravity Plugin

Ready-to-use bundle in [`integrations/antigravity/`](https://github.com/TederRF/TederCLI/tree/main/integrations/antigravity):

- `plugin.json` — plugin metadata
- `mcp_config.json` — launches `antenna mcp`
- `skills/antenna-design/SKILL.md` — enforces preflight-first, budget-safe workflow
- `rules/AGENTS.md` — guardrails forbidding unverified claims and duplicate solves

Install globally by copying the folder to:

```powershell
Copy-Item -Recurse integrations\antigravity "$env:USERPROFILE\.gemini\config\plugins\tedercli"
```

---

## VS Code (GitHub Copilot / MCP)

Copy [`integrations/vscode/mcp.json`](https://github.com/TederRF/TederCLI/blob/main/integrations/vscode/mcp.json) to `.vscode/mcp.json` in your antenna project:

```json
{
  "servers": {
    "tedercli": {
      "type": "stdio",
      "command": "antenna",
      "args": ["mcp"],
      "env": {
        "ANTENNA_HOME": "${workspaceFolder}/.antenna"
      }
    }
  }
}
```

---

## OpenCode

Copy [`integrations/opencode/opencode.json`](https://github.com/TederRF/TederCLI/blob/main/integrations/opencode/opencode.json) to your project root as `opencode.json` (or merge the `mcp.tedercli` block into your existing config):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "tedercli": {
      "type": "local",
      "command": ["antenna", "mcp"],
      "enabled": true,
      "environment": {
        "ANTENNA_HOME": "./.antenna"
      }
    }
  }
}
```

---

## Kiro

Copy [`integrations/kiro/mcp.json`](https://github.com/TederRF/TederCLI/blob/main/integrations/kiro/mcp.json) to `.kiro/settings/mcp.json` and [`integrations/kiro/steering/antenna-workflow.md`](https://github.com/TederRF/TederCLI/blob/main/integrations/kiro/steering/antenna-workflow.md) to `.kiro/steering/antenna-workflow.md`.

Read-only tools (`doctor`, `families_list`, `kb_*`, `explain`, `recommend`, `synth`, `design_validate`, `runs_*`) are pre-listed in `autoApprove`; mutating or HFSS-launching tools still ask for approval.

---

## Safe Agent Workflow (All Clients)

```mermaid
flowchart LR
  A["doctor"] --> B["recommend / explain / synth"]
  B --> C["design_new"]
  C --> D["design_validate (DRC + mesh)"]
  D --> E["sim_submit (with request_id)"]
  E --> F["sim_status / sim_results"]
  F --> G["export_fab (only on pass)"]
```
