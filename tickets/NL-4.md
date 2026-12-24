# NL-4: Adapt prompts, permissions and checks

**Type:** Factory · **Depends on:** NL-2, NL-11 · **Built by:** Claude session

## Description

The three role prompts, the Builder's permissions and the test command all describe the unit converter.

## Acceptance criteria

- The prompts describe the `api/`, `web/` and `mcp/` stack and their conventions
- The Builder can edit only `api/src`, `mcp/src` and the `web/` source folders, not `package.json`, `.github/`, `factory/` or `tickets/`
- No agent can read `api/.env` or `mcp/.env`
- Agents start with `--strict-mcp-config` and no MCP servers, so personal servers cannot affect a run
- Python runs typecheck and tests for `api/`, `web/` and `mcp/`, and any failure goes back to the Builder
- Offline tests cover the permissions and a failing check

## Security

**Risk:** High

- Wrong permissions could expose secrets or allow edits outside the app: tests cover both `.env` files and the forbidden folders
- Shell access stays limited to the listed check commands
