"""Thin wrapper around the Claude Code CLI in headless mode (`claude -p`).

Each call is one agent run: a role-specific system prompt, a restricted tool
list, and (optionally) a JSON schema for structured output. The CLI's JSON
output gives us the agent's final answer plus cost, token usage and turns.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


@dataclass
class AgentResult:
    role: str
    text: str
    structured: dict | None = None
    is_error: bool = False
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    num_turns: int = 0
    duration_s: float = 0.0
    session_id: str | None = None
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


def parse_cli_output(role: str, stdout: str, duration_s: float = 0.0) -> AgentResult:
    """Turn `claude -p --output-format json` stdout into an AgentResult.

    Defensive about missing keys: the CLI's output shape can change between
    versions, and a broken run should still produce a readable report.
    """
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return AgentResult(role=role, text=stdout.strip(), is_error=True, duration_s=duration_s)

    # Some versions emit a list of events; the final "result" event holds the summary.
    if isinstance(data, list):
        results = [e for e in data if isinstance(e, dict) and e.get("type") == "result"]
        data = results[-1] if results else {}

    usage = data.get("usage") or {}
    return AgentResult(
        role=role,
        text=str(data.get("result") or ""),
        structured=data.get("structured_output"),
        is_error=bool(data.get("is_error")) or data.get("subtype") not in (None, "success"),
        cost_usd=float(data.get("total_cost_usd") or 0.0),
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        cache_read_tokens=int(usage.get("cache_read_input_tokens") or 0),
        cache_write_tokens=int(usage.get("cache_creation_input_tokens") or 0),
        num_turns=int(data.get("num_turns") or 0),
        duration_s=duration_s,
        session_id=data.get("session_id"),
        raw=data,
    )


def run_agent(
    role: str,
    prompt: str,
    *,
    system_prompt: str,
    allowed_tools: list[str],
    cwd: Path,
    settings: dict,
    disallowed_tools: list[str] | None = None,
    json_schema: dict | None = None,
    max_budget_usd: float = 2.0,
    model: str | None = None,
    server: str | None = None,
    timeout_s: int = 900,
) -> AgentResult:
    """Run one headless agent and return its result."""
    cmd = build_command(
        prompt, system_prompt, allowed_tools, disallowed_tools or [], settings, json_schema, max_budget_usd, model
    )
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
            env = server_env(server, model, empty) if server else agent_env()
            proc = subprocess.run(
                cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL
            )
    except subprocess.TimeoutExpired:
        return AgentResult(role, f"stopped after {timeout_s} seconds", is_error=True, duration_s=timeout_s)
    duration = time.monotonic() - started

    stdout, stderr = proc.stdout, proc.stderr
    token = os.environ.get(SERVER_TOKEN) if server else None
    if token:  # a server may repeat it in an error, and results are saved
        for form in (token, json.dumps(token)[1:-1]):  # as it is, and as written in JSON
            stdout, stderr = stdout.replace(form, "[server token]"), stderr.replace(form, "[server token]")
    result = parse_cli_output(role, stdout, duration)
    if proc.returncode != 0 and not result.text:
        result.is_error = True
        result.text = stderr.strip() or f"claude exited with code {proc.returncode}"
    return result


# What an agent gets from your shell. Other variables may hold secrets.
_ENV = (
    "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "HTTPS_PROXY", "NODE_EXTRA_CA_CERTS", "CLAUDE_CONFIG_DIR",
    "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN",
)


def agent_env() -> dict[str, str]:
    return {
        **{name: os.environ[name] for name in _ENV if name in os.environ},
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",  # personal notes do not belong in a run
        "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1",  # keeps the login out of shell commands
        "npm_config_update_notifier": "false",
    }


# The login for another model server. Not an option, because other programs can see the command line.
SERVER_TOKEN = "FACTORY_SERVER_TOKEN"
_CLAUDE_LOGIN = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")


def server_problem(server: str, model: str | None) -> str | None:
    """Why this server cannot be used, or None. The message never repeats the URL, which may hold a password."""
    try:
        url = urlsplit(server)
        host, _ = url.hostname, url.port  # reading the port checks it
    except ValueError:
        return "--server is not a valid URL."
    if url.scheme not in ("http", "https") or not host:
        return "--server needs a full URL, such as http://localhost:11434."
    if "@" in url.netloc or url.query or url.fragment:
        return f"--server must be a plain URL. Put the server's token in {SERVER_TOKEN}."
    if url.scheme == "http" and host not in ("localhost", "127.0.0.1", "::1"):
        return "--server must use https, because it gets your code. Only this computer may use http."
    if not model:
        return "--server needs --model with the name of a model on that server."
    return None


def server_env(server: str, model: str | None, empty: str) -> dict[str, str]:
    """The environment for another model server. It must never get the Claude login.

    `empty` is an empty folder for Claude Code's own files, so it cannot find a login saved on this computer.
    """
    problem = server_problem(server, model)
    if problem:
        raise ValueError(problem)
    return {
        **{name: value for name, value in agent_env().items() if name not in _CLAUDE_LOGIN},
        "ANTHROPIC_BASE_URL": server,
        "CLAUDE_CONFIG_DIR": empty,
        "ANTHROPIC_AUTH_TOKEN": os.environ.get(SERVER_TOKEN) or "none",  # required, even if the server needs none
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,  # for small background tasks
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }


def build_command(
    prompt: str,
    system_prompt: str,
    allowed_tools: list[str],
    disallowed_tools: list[str],
    settings: dict,
    json_schema: dict | None,
    max_budget_usd: float,
    model: str | None,
) -> list[str]:
    cmd = [
        "claude",
        "-p",
        prompt,
        "--output-format",
        "json",
        "--append-system-prompt",
        system_prompt,
        # Nothing personal: no settings, permissions, hooks, plugins, skills or MCP servers.
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--settings",
        json.dumps(settings),
        # The tools that exist for this role. The next option says how they may be used.
        "--tools",
        ",".join(dict.fromkeys(rule.partition("(")[0] for rule in allowed_tools)),
        *(["--allowedTools", *allowed_tools] if allowed_tools else []),
        # Anything not in allowed_tools is denied rather than prompting:
        # there is no human at the keyboard inside an agent run.
        "--permission-mode",
        "dontAsk",
        "--max-budget-usd",
        str(max_budget_usd),
    ]
    if disallowed_tools:
        cmd += ["--disallowedTools", *disallowed_tools]
    if json_schema is not None:
        cmd += ["--json-schema", json.dumps(json_schema)]
    if model:
        cmd += ["--model", model]
    return cmd
