# Documentation index

Every root document, classified. **Current** = authoritative now; **history** =
retained record; **reference** = design detail; **draft** = planning artifact to
retire.

## Canonical entrypoints (read in this order)

| Path | Kind | Purpose |
|---|---|---|
| [`../README.md`](../README.md) | current | Overview, components, quick start. |
| [`../STATUS.md`](../STATUS.md) | current | **Only file that says what is current.** |
| [`../ROADMAP.md`](../ROADMAP.md) | current | Remaining work. |
| [`../CHANGELOG.md`](../CHANGELOG.md) | current | Delivered work, newest first. |
| [`../CONTRIBUTING.md`](../CONTRIBUTING.md) | current | Build/test/PR rules. |
| [`../AGENTS.md`](../AGENTS.md) | current | Agent read order and safety rules. |

## Root documents

| Path | Kind | Notes |
|---|---|---|
| `../NOTES.md` | history | Chronological work log. |
| `../SECURITY.md` | current | Vulnerability reporting and credential scope. |
| `../CODE_OF_CONDUCT.md` | current | Community policy. |
| `../LICENSE` | current | License. |
| `../Profiles_Runbook.md` | reference | Profile file schema and usage. |
| `../TELNET-DRIVER.md` | reference | Driver behaviour and CLI. |
| `../BRIDGE.md` | reference | TLS bridge design and policy. |
| `../HERCULES-EC2-STARTUP.md` | runbook | Hercules/EC2 startup procedure. |
| `../Production_Runbook.md` | runbook | Production promotion and rollout. |
| `../STEADY_STATE.md` | draft | Planning notes; fold into STATUS/ROADMAP. |
| `../PR_DESCRIPTION.md` | draft | PR body draft; safe to retire. |

## `docs/` documents

| Path | Kind | Notes |
|---|---|---|
| `OE_BFS.md` | current | OpenExtensions/BFS inventory, gaps, logon mount. |
| `TLS_ASSESSMENT.md` | current | Outbound TLS ceiling and network reach of the 6.3 guest. |
| `HTTPS_PROXY.md` | current | Host TLS termination for arbitrary guest HTTPS GET/HEAD, safety rails, and limits. |
| `FIND_DB.md` | current | Minidisk filename database and the `FIND` command on MAINT's A disk. |
| `TOOLS.md` | current | Native CMS tooling: `PATCH`, `GREP`, exit codes, and the CMS behaviours that break Unix-shaped tools. |
| `DIRMAINT_REMOVAL.md` | current | DirMaint removal phases, candidate directory, `DIRECTXA`, and the 2026-11-26 GIT600 definition restoration. |
| `CAPABILITIES.md` | reference | Capability inventory, evidence status, runnable examples, target limits, and `cms-git` integration. |
