# NL-4: Adapt prompts, permissions and checks

**Type:** Factory · **Depends on:** NL-2, NL-11 · **Built by:** Claude session

## Description

The three role prompts, the Builder's permissions and the test command all describe the unit converter.

## Acceptance criteria

- The prompts describe the `api/`, `web/` and `mcp/` stack and their conventions
- The Builder can edit only `api/src`, `mcp/src` and the `web/` source folders, not `package.json`, `.github/`, `factory/` or `tickets/`
- No agent can read `api/.env` or `mcp/.env`
- Agents start with `--strict-mcp-config` and no MCP servers, so personal servers cannot affect a run
- Personal Claude settings are not loaded either (`--setting-sources`), and `--tools` lists only the tools a role needs, so a personal permission such as `git push` never reaches an agent
- Python runs typecheck and tests for `api/`, `web/` and `mcp/`, and any failure goes back to the Builder
- Offline tests cover the permissions and a failing check
- `NL-4` is removed from `OPEN_TICKETS` in `factory/project.py`

## Security

**Risk:** High

- Wrong permissions could expose secrets or allow edits outside the app: tests cover both `.env` files and the forbidden folders
- Shell access stays limited to the listed check commands
- Running the tests runs code the Builder wrote, with your permissions, so it could read `.env` files despite the tool rules: decide how to contain this, for example with Claude Code's sandbox, or record it as an accepted risk
