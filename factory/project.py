"""Everything the factory knows about this repository.

The other modules are generic. To use the factory elsewhere, change this file.
"""

from __future__ import annotations

NAME = "notes-lab, a small notes app (Vue/Nuxt website, TypeScript API, MCP server)"

# Tickets that must be done before the factory may run agents here. Until then
# it cannot see Vitest tests being removed (NL-3), and its prompts and agent
# setup are not adapted (NL-4). Each ticket removes its own entry.
OPEN_TICKETS = ("NL-3", "NL-4")

# The only paths the Builder may change. Folders end with a slash.
IN_SCOPE = (
    "api/src/",
    "mcp/src/",
    "web/app.vue",
    "web/assets/",
    "web/components/",
    "web/middleware/",
    "web/pages/",
    "web/stores/",
)

# Never shown to an agent: secrets, and the reports of earlier runs.
HIDDEN = ("**/.env", "factory/runs/**")

# A change to one of these always gets a security review: login, note ownership,
# storage, MCP, agent permissions, configuration. `*` also matches slashes.
SECURITY_CHECKLIST = "tickets/SECURITY.md"
SENSITIVE = (
    "api/src/app.ts", "api/src/auth*", "api/src/aws*", "api/src/config*", "api/src/index.ts",
    "mcp/*", "lambda/*", "factory/*", "localstack/*", ".github/*", ".claude/*", "CLAUDE.md",
    "web/middleware/*", "web/pages/login.vue", "web/nuxt.config.ts",
    "*package.json", "*package-lock.json", "*Dockerfile", "docker-compose.yml",
)
# So does an added line that matches this, in any file.
RISKY_CODE = (
    r"v-html|innerHTML|\beval\(|new Function\(|child_process|process\.env|cookie|localStorage|sessionStorage"
    r"|Authorization|http://|ignore previous|@ts-(?:ignore|nocheck)"
)

# Snapshots notice changes in these file types, except in these folders.
# .env files have no listed type on purpose: a diff must never contain secrets.
SNAPSHOT_SUFFIXES = {
    ".cjs", ".cfg", ".css", ".html", ".ini", ".js", ".json", ".md", ".mjs",
    ".py", ".sh", ".toml", ".ts", ".txt", ".vue", ".yaml", ".yml",
}
SKIP_DIRS = {
    ".git", ".idea", ".venv", "venv", "__pycache__", ".pytest_cache",
    "node_modules", ".nuxt", ".output", ".data", ".package", "dist", "coverage", "runs",
}

# Run by Python after every build round. They are also the only shell commands
# the Builder may use.
CHECKS = tuple(
    command
    for app in ("api", "web", "mcp")
    for command in (f"npm --prefix {app} run typecheck", f"npm --prefix {app} test")
)
