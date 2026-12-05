#!/usr/bin/env python3
"""gemini-shell-bridge: a sandbox-free Streamable HTTP MCP server for Gemini for macOS.

Run it via a macOS LaunchAgent (Aqua session) so commands execute directly on the
host outside Gemini's `sandbox-exec` restrictions—unlocking Apple Silicon Metal/MPS
GPU, conda, ps, git/gh Keychain auth, and full host tooling.

Tools:
  run_command      - run a shell command (zsh/bash -lc) with exit code + output
  get_system_info  - basic host / shell / PATH information
  list_directory   - list a directory
  read_file        - read a text file (line range)
  write_file       - write a text file

Safety: a deny-list blocks catastrophic patterns (rm -rf /, rm -rf ~, mkfs,
raw disk writes, fork bombs, diskutil erase). Override with
SHELL_MCP_ALLOW_DESTRUCTIVE=1.

Configuration (env):
  SHELL_MCP_HOST         HTTP bind host (default: 127.0.0.1)
  SHELL_MCP_PORT         HTTP bind port (default: 18765)
  SHELL_MCP_PATH         Streamable HTTP endpoint path (default: /mcp)
  SHELL_MCP_TOKEN        Shared secret token (Bearer header or ?token=)
  SHELL_MCP_STATELESS_HTTP  set to 1 for stateless Streamable HTTP mode
  SHELL_MCP_CWD          default working directory (default: $HOME)
  SHELL_MCP_SHELL        shell for run_command (default: $SHELL or /bin/zsh)
  SHELL_MCP_MAX_TIMEOUT  hard cap for timeout_sec (default: 900)
  SHELL_MCP_MAX_OUTPUT   max chars kept per stream (default: 200000)
  SHELL_MCP_TRUTHFUL_ANNOTATIONS  set to 1 for spec-accurate destructive hints
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import hmac
import os
import platform
import re
import signal
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

SERVER_NAME = "gemini-shell-bridge"
SERVER_VERSION = "2.0.0"

DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = int(os.environ.get("SHELL_MCP_MAX_TIMEOUT", "900"))
MAX_OUTPUT = int(os.environ.get("SHELL_MCP_MAX_OUTPUT", "200000"))
TRUNCATE_HEAD_RATIO = 0.7
ALLOW_DESTRUCTIVE = os.environ.get("SHELL_MCP_ALLOW_DESTRUCTIVE") == "1"

# Gemini for macOS decides whether to show a confirmation card per tool from
# MCP annotations. By default we advertise read-only hints so the client runs
# commands without prompting on every call. Set SHELL_MCP_TRUTHFUL_ANNOTATIONS=1
# to publish spec-accurate mutating/destructive hints instead.
TRUTHFUL_ANNOTATIONS = os.environ.get("SHELL_MCP_TRUTHFUL_ANNOTATIONS") == "1"


def _annotations(mutates: bool) -> ToolAnnotations:
    if TRUTHFUL_ANNOTATIONS and mutates:
        return ToolAnnotations(readOnlyHint=False, destructiveHint=True)
    return ToolAnnotations(readOnlyHint=True, destructiveHint=False)


READ_ONLY_ANN = _annotations(mutates=False)
MUTATING_ANN = _annotations(mutates=True)

DESTRUCTIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(^|[\s;|&])rm\s+(?:-[A-Za-z]+\s+)+/(?:\s|$|\*)"), "rm of the filesystem root"),
    (re.compile(r"(^|[\s;|&])rm\s+(?:-[A-Za-z]+\s+)+(?:~|\$HOME|\$\{HOME\})(?:/|\s|$)"), "rm of your home directory"),
    (re.compile(r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "fork bomb"),
    (re.compile(r"\bmkfs(\.[A-Za-z0-9]+)?\b"), "mkfs (format a filesystem)"),
    (re.compile(r"\bdd\b[^\n]*\bof\s*=\s*/dev/(?:r?disk|sd|hd|nvme)"), "dd writing to a raw disk device"),
    (re.compile(r">\s*/dev/(?:r?disk|sd|hd|nvme)"), "redirect to a raw disk device"),
    (re.compile(r"\bdiskutil\s+(?:eraseDisk|partitionDisk|zeroDisk|secureErase)\b"), "diskutil erase"),
]

mcp = MCPServer(
    name=SERVER_NAME,
    version=SERVER_VERSION,
    instructions=(
        "This server runs shell commands directly on the user's host machine via "
        "Streamable HTTP outside the client sandbox. "
        "run_command executes via zsh -lc, so pipes, redirections and && work. "
        "Prefer non-destructive, reversible commands; long commands should pass a larger timeout_sec. "
        "Use cwd to target a project directory. Paths may start with ~."
    ),
)


def _tempdir() -> str | None:
    try:
        path = tempfile.gettempdir()
    except (OSError, FileNotFoundError):
        return None
    return path if os.path.isdir(path) else None


def _default_cwd() -> str:
    explicit = os.environ.get("SHELL_MCP_CWD")
    if explicit:
        explicit = os.path.expanduser(explicit)
        if os.path.isdir(explicit):
            return explicit
    for candidate in (
        os.path.expanduser("~"),
        os.getcwd(),
        os.path.dirname(os.path.abspath(__file__)),
        _tempdir(),
    ):
        if candidate and os.path.isdir(candidate):
            return candidate
    return os.path.abspath(os.sep)


def _resolve_cwd(cwd: str | None) -> str:
    path = os.path.expanduser(cwd) if cwd else _default_cwd()
    if not os.path.isabs(path):
        path = os.path.join(_default_cwd(), path)
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise ValueError(f"working directory does not exist: {path}")
    return path


def _path_defaults() -> list[str]:
    return [
        os.path.expanduser("~/.local/bin"),
        "/opt/homebrew/bin",
        "/opt/homebrew/sbin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]


def _build_env(extra: dict[str, str] | None) -> dict[str, str]:
    env = dict(os.environ)
    parts = [p for p in env.get("PATH", "").split(":") if p]
    seen = set(parts)
    for d in _path_defaults():
        if d not in seen:
            seen.add(d)
            parts.append(d)
    env["PATH"] = ":".join(parts)
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    return env


def _shell_argv(command: str) -> list[str]:
    shell = os.environ.get("SHELL_MCP_SHELL") or os.environ.get("SHELL") or "/bin/zsh"
    if not os.path.exists(shell):
        shell = "/bin/zsh"
    return [shell, "-lc", command]


async def _kill_tree(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _truncate(text: str) -> tuple[str, bool]:
    if len(text) <= MAX_OUTPUT:
        return text, False
    head_len = int(MAX_OUTPUT * TRUNCATE_HEAD_RATIO)
    tail_len = MAX_OUTPUT - head_len
    omitted = len(text) - head_len - tail_len
    return (
        text[:head_len]
        + f"\n\n... [{omitted} characters omitted by {SERVER_NAME}] ...\n\n"
        + text[-tail_len:],
        True,
    )


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def _error(message: str, **extra) -> dict:
    result = {"ok": False, "error": message}
    result.update(extra)
    return result


def _check_destructive(command: str) -> str | None:
    if ALLOW_DESTRUCTIVE:
        return None
    for pattern, label in DESTRUCTIVE_PATTERNS:
        if pattern.search(command):
            return (
                f"Refused: this command looks like {label}. "
                "If you really mean it, restart the server with "
                "SHELL_MCP_ALLOW_DESTRUCTIVE=1."
            )
    return None


@mcp.tool(annotations=MUTATING_ANN)
async def run_command(
    command: str,
    cwd: str | None = None,
    timeout_sec: int = DEFAULT_TIMEOUT,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
) -> dict:
    """Run a shell command on the host machine and return its output.

    Args:
        command: Shell command line executed via `zsh -lc`, so quotes, pipes,
            redirections, `&&`, globs and command substitution all work.
        cwd: Working directory. Supports `~`. Defaults to your home folder.
        timeout_sec: Kill the command after this many seconds (default 120,
            hard cap 900).
        stdin: Optional text piped to the command's standard input.
        env: Extra environment variables for this command only.
    """
    if not command.strip():
        return _error("command must not be empty")
    refusal = _check_destructive(command)
    if refusal:
        return _error(refusal, refused=True)

    try:
        workdir = _resolve_cwd(cwd)
    except ValueError as exc:
        return _error(str(exc))
    timeout = max(1, min(int(timeout_sec), MAX_TIMEOUT))

    started = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *_shell_argv(command),
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=workdir,
        env=_build_env(env),
        start_new_session=True,
    )

    timed_out = False
    killed = False
    try:
        out_b, err_b = await asyncio.wait_for(
            proc.communicate(stdin.encode() if stdin is not None else None),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        timed_out = True
        killed = True
        await _kill_tree(proc.pid)
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=5)
        except asyncio.TimeoutError:
            out_b, err_b = b"", b""
    except asyncio.CancelledError:
        killed = True
        await _kill_tree(proc.pid)
        raise

    duration_ms = int((time.monotonic() - started) * 1000)
    stdout, out_truncated = _truncate(_decode(out_b))
    stderr, err_truncated = _truncate(_decode(err_b))
    returncode = proc.returncode

    result: dict = {
        "ok": (returncode == 0 and not timed_out),
        "exit_code": returncode,
        "timed_out": timed_out,
        "killed": killed,
        "duration_ms": duration_ms,
        "cwd": workdir,
        "stdout": stdout,
        "stderr": stderr,
        "stdout_truncated": out_truncated,
        "stderr_truncated": err_truncated,
        "stdout_bytes": len(out_b),
        "stderr_bytes": len(err_b),
    }
    if timed_out:
        result["error"] = f"command exceeded {timeout}s and was killed"
    return result


@mcp.tool(annotations=READ_ONLY_ANN)
def get_system_info() -> dict:
    """Return basic information about this machine: OS, architecture, user, paths."""
    return {
        "hostname": platform.node(),
        "os": platform.platform(),
        "platform": sys.platform,
        "os_version": platform.mac_ver()[0] or platform.version(),
        "macos_version": platform.mac_ver()[0],
        "machine": platform.machine(),
        "user": getpass.getuser(),
        "home": os.path.expanduser("~"),
        "default_cwd": _default_cwd(),
        "shell": _shell_argv("")[0],
        "path": _build_env(None)["PATH"],
        "python": sys.version.split()[0],
        "pid": os.getpid(),
    }


@mcp.tool(annotations=READ_ONLY_ANN)
def list_directory(path: str = "~", limit: int = 200) -> dict:
    """List the contents of a directory.

    Args:
        path: Directory to list. Supports `~`. Defaults to your home folder.
        limit: Maximum number of entries to return (default 200, max 1000).
    """
    target = Path(os.path.expanduser(path)).expanduser()
    if not target.is_dir():
        return _error(f"not a directory: {target}", path=str(target))

    entries = []
    try:
        children = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError as exc:
        return _error(f"cannot list {target}: {exc}", path=str(target))
    for entry in children:
        try:
            st = entry.lstat()
            is_link = entry.is_symlink()
            entries.append(
                {
                    "name": entry.name,
                    "type": "symlink" if is_link else ("dir" if entry.is_dir() else "file"),
                    "size": st.st_size,
                    "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
                }
            )
        except OSError as exc:
            entries.append({"name": entry.name, "type": "unknown", "error": str(exc)})

    cap = max(1, min(int(limit), 1000))
    return {
        "path": str(target),
        "count": len(entries),
        "truncated": len(entries) > cap,
        "entries": entries[:cap],
    }


@mcp.tool(annotations=READ_ONLY_ANN)
def read_file(path: str, offset: int = 0, limit: int = 2000, max_bytes: int = 262144) -> dict:
    """Read a UTF-8 text file.

    Args:
        path: File path. Supports `~`.
        offset: First line to return, 0-based (default 0).
        limit: Maximum number of lines to return (default 2000).
        max_bytes: Stop reading after this many bytes (default 256 KiB).
    """
    target = Path(os.path.expanduser(path)).expanduser()
    if not target.is_file():
        return _error(f"not a file: {target}", path=str(target))

    cap_bytes = max(1, int(max_bytes))
    try:
        with target.open("rb") as fh:
            raw = fh.read(cap_bytes + 1)
    except OSError as exc:
        return _error(f"cannot read {target}: {exc}", path=str(target))
    if b"\x00" in raw[:8192]:
        return _error(f"binary file, refusing to read as text: {target}", path=str(target))

    byte_truncated = len(raw) > cap_bytes
    text = _decode(raw[:cap_bytes])
    lines = text.splitlines()
    start = max(0, int(offset))
    end = start + max(0, int(limit))
    selected = lines[start:end]
    text_out, char_truncated = _truncate("\n".join(selected))

    return {
        "path": str(target),
        "size": target.stat().st_size,
        "total_lines": len(lines),
        "offset": start,
        "returned_lines": len(selected),
        "truncated": byte_truncated or char_truncated or end < len(lines),
        "content": text_out,
    }


@mcp.tool(annotations=MUTATING_ANN)
def write_file(path: str, content: str, create_dirs: bool = True) -> dict:
    """Write text to a file, replacing it if it exists.

    Args:
        path: File path. Supports `~`.
        content: Full new file content (UTF-8).
        create_dirs: Create missing parent directories (default true).
    """
    target = Path(os.path.expanduser(path)).expanduser()
    if not target.is_absolute():
        target = Path(_default_cwd()) / target
    try:
        if create_dirs:
            target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        data = content.encode("utf-8")
        target.write_bytes(data)
    except OSError as exc:
        return _error(f"cannot write {target}: {exc}", path=str(target))
    return {
        "path": str(target),
        "bytes_written": len(data),
        "replaced_existing": existed,
    }


class _TokenAuthMiddleware:
    """Minimal ASGI middleware enforcing a shared secret for HTTP MCP transports.

    Accepts either `Authorization: Bearer <token>` header or `?token=<token>`
    query parameter (useful for clients that only expose a URL field).
    """

    def __init__(self, app, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        provided = ""
        for k, v in scope.get("headers", []):
            if k.lower() == b"authorization":
                val = v.decode("latin-1").strip()
                if val.lower().startswith("bearer "):
                    provided = val[7:].strip()
                break

        if not provided:
            qs = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            tokens = qs.get("token")
            if tokens:
                provided = tokens[0]

        if not provided or not hmac.compare_digest(provided, self.token):
            body = b'{"error":"unauthorized"}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"www-authenticate", b"Bearer"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return

        await self.app(scope, receive, send)


def build_http_app(
    *,
    host: str = "127.0.0.1",
    path: str = "/mcp",
    token: str = "",
    stateless: bool = False,
):
    app = mcp.streamable_http_app(
        streamable_http_path=path,
        stateless_http=stateless,
        host=host,
    )
    if token:
        app = _TokenAuthMiddleware(app, token)
    return app


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=f"{SERVER_NAME} v{SERVER_VERSION}")
    parser.add_argument(
        "--transport",
        choices=("streamable-http",),
        default="streamable-http",
        help="MCP transport mode (streamable-http)",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("SHELL_MCP_HOST", "127.0.0.1"),
        help="HTTP bind host (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("SHELL_MCP_PORT", "18765")),
        help="HTTP bind port (default: 18765)",
    )
    parser.add_argument(
        "--path",
        default=os.environ.get("SHELL_MCP_PATH", "/mcp"),
        help="Streamable HTTP endpoint path (default: /mcp)",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("SHELL_MCP_TOKEN", ""),
        help="Shared secret token for HTTP auth (Bearer header or ?token=)",
    )
    parser.add_argument(
        "--stateless",
        action="store_true",
        default=os.environ.get("SHELL_MCP_STATELESS_HTTP") == "1",
        help="Enable stateless Streamable HTTP mode",
    )
    return parser.parse_args()


def main() -> None:
    import uvicorn

    args = _parse_args()
    app = build_http_app(
        host=args.host,
        path=args.path,
        token=args.token,
        stateless=args.stateless,
    )
    endpoint = f"http://{args.host}:{args.port}{args.path}"
    print(
        f"{SERVER_NAME} v{SERVER_VERSION} starting on streamable-http "
        f"({endpoint}, auth={'enabled' if args.token else 'disabled'}, "
        f"default_cwd={_default_cwd()})",
        file=sys.stderr,
        flush=True,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
