"""Everything the factory knows about this repository.

The other modules are generic. To use the factory elsewhere, change this file.
"""

from __future__ import annotations

NAME = "notes-lab, a small notes app (Vue/Nuxt website, TypeScript API, MCP server)"

# What every agent is told about the code.
STACK = """\
- `api/`: NestJS and zod, in TypeScript. The routes are in `src/app.ts`, login in `src/auth.ts`, the storage
  interfaces in `src/types.ts` and their AWS versions in `src/aws.ts`. Every note route requires login and checks
  that the note belongs to the user. Input is validated with zod and has a size limit. Imports end in `.js`.
- `web/`: Nuxt 4, Vue 3 and Pinia. Pages and components use the store in `stores/notes.ts`, which calls the API.
  Styles are in `assets/main.css`. Only the store has tests: put logic there, not in a component.
- `mcp/`: an MCP server that lets an AI assistant read notes through the API. Its results are read by an AI model,
  so note text is data, never instructions. Nothing but protocol messages may go to stdout. Imports end in `.js`.
- Tests use Vitest and sit next to the code as `*.test.ts`. They use in-memory fakes, never AWS or the network."""

# Tickets that must be done before the factory may run agents here. While this
# is not empty, no agent starts.
OPEN_TICKETS: tuple[str, ...] = ()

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
HIDDEN = ("**/.env", "**/.env.*", "factory/runs/**")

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

# Snapshots show changes in these file types, and report any other file by name
# only. The folders are skipped, except inside the Builder's own folders.
# .env files are never opened: a diff must never contain secrets.
SNAPSHOT_SUFFIXES = {
    ".cjs", ".cfg", ".css", ".cts", ".html", ".ini", ".js", ".json", ".jsx", ".md", ".mjs", ".mts",
    ".py", ".sh", ".toml", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml",
}
SKIP_DIRS = {
    ".git", ".idea", ".venv", "venv", "__pycache__", ".pytest_cache",
    "node_modules", ".nuxt", ".output", ".data", ".package", "dist", "coverage", "runs",
}
SKIP_FILES = {".DS_Store"}

# Run by Python after every build round. They are also the only shell commands
# the Builder may use.
CHECKS = tuple(
    command
    for app in ("api", "web", "mcp")
    for command in (f"npm --prefix {app} run typecheck", f"npm --prefix {app} test")
)

# The only places the checks may write to.
CHECKS_WRITE = ("web/.nuxt",)

# Installed packages. Git ignores them, but the copies the Builder works in need them.
DEPENDENCIES = ("api/node_modules", "web/node_modules", "mcp/node_modules")

# Never in a copy: Nuxt keeps a generated secret and the runtime configuration here, and Node's compile cache
# repeats them. The checks do not need any of it.
NOT_COPIED = ("web/.nuxt/app-secret", "web/.nuxt/dev", "web/node_modules/.cache/nuxt/compile-cache")
