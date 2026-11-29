# Legacy compatibility

The v0.2 home path uses the scoped Memory API and MCP for assistants. Home Compose disables the OpenClaw endpoints and automatic workspace sync. The older development path still has an explicit OpenClaw option.

| Item | Role and retirement path |
| --- | --- |
| [OpenClaw guides and demo](../docs/openclaw/omnimemory-openclaw-integration.md) | Historical. Treat the architecture and workflows as reference for existing installs. |
| [OpenClaw skill scripts](../docs/openclaw/skills/omnimemory/SKILL.md) | Compatibility files. The [development CLI setup](../apps/cli/src/commands/setup.ts) installs them from their current path. Move them here only after retiring or relocating that installer entry point and updating its references. |
| [OpenClaw routes](../services/api/app/routes/openclaw.py) and [workspace sync](../services/api/app/integrations/openclaw_sync.py) | Live compatibility code. Retire together with the client routes, worker hooks, settings, and configuration. Preserve existing records and give current users an export and migration path before removing the integration. |
| [Old user ID migration command](../services/api/app/scripts/migrate_user_id.py) | Retired implementation. The current file is a shim that directs old commands to supported tools. Keep the shim during upgrades. |
| Built-in chat and recap features | Existing product behavior. Keep saved conversations, summaries, and edits readable and exportable. Retire these only after auditing their callers and history. |

The active upgrade flow uses [OIDC identity binding and legacy data claim](../docs/authentication-upgrade.md). Use the [embedding profile tooling](../docs/embedding-profiles.md) for model changes and the [backup and restore guide](../docs/backup-restore.md) for migration rehearsals.
