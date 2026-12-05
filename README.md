# gemini-shell-bridge

English | [简体中文](README.zh-CN.md)

A lightweight **MCP (Model Context Protocol) server** (`v1.3.0`) built for **Gemini for macOS** (and other MCP-compatible clients such as Gemini CLI, Claude Desktop, and Cursor) that provides direct local shell execution and file I/O.

> **Platform Note**: Tested and verified on **Gemini for macOS**. The **Windows Gemini desktop client** does not currently support custom MCP servers (the Windows scripts below only apply to other MCP-capable Windows clients such as Gemini CLI, Claude Desktop, or Cursor).

Supports both **stdio** and **Streamable HTTP / SSE** transports—including a **macOS LaunchAgent + HTTP** setup that runs outside the client's `sandbox-exec` sandbox so Apple Silicon **Metal / PyTorch MPS GPU**, `conda`, `ps`, and full host tooling work natively.

![gemini-shell-bridge running PyTorch Self-Attention on Apple Silicon MPS GPU inside Gemini](assets/demo.png)

## What It Does

`gemini-shell-bridge` exposes 5 tools to your AI assistant:

| Tool | Purpose |
| --- | --- |
| `run_command` | Runs shell commands (`zsh/bash -lc` on macOS/Linux, `cmd.exe /d /s /c` or `pwsh` on Windows) with `cwd`, `timeout_sec`, `stdin`, and `env`. Returns exit code, `stdout`, `stderr`, and duration. |
| `get_system_info` | Returns hostname, OS/macOS version, CPU architecture, user, `$HOME`, `PATH`, Python version, and server PID. |
| `list_directory` | Lists directory entries with type, size, and modification time. |
| `read_file` | Reads UTF-8 text files by line range (`offset`, `limit`, `max_bytes`); automatically refuses binary files. |
| `write_file` | Writes or replaces UTF-8 text files and creates parent directories automatically. |

### Why HTTP Mode on macOS?

When Gemini for macOS spawns a local **stdio** MCP server, it wraps the child process in `sandbox-exec`. Even with full folder permissions enabled, Seatbelt still blocks **IOKit / Metal GPU** (`torch.backends.mps.is_available() == False`), `ps`, and POSIX semaphores (`conda`). Running `gemini-shell-bridge` as a **local Streamable HTTP server via a macOS `LaunchAgent`** places it in your normal GUI login session (`Aqua`), completely outside `sandbox-exec`.

![gemini-shell-bridge Architecture](assets/architecture.png)

## Quick Install for AI Agents

Copy and paste one of the blocks below directly to an AI coding agent (Gemini CLI, Claude Code, Cursor, Codex, etc.) to install and verify automatically.

### Prompt / Command for macOS (Recommended: Streamable HTTP + LaunchAgent)

```text
Install gemini-shell-bridge in /opt/homebrew/share/gemini-shell-bridge using Python 3.10+, create a .venv and install `mcp`, run `tests/smoke_test.py` to verify, then generate a random 24-byte hex token and create ~/Library/LaunchAgents/com.local.gemini-shell-bridge.plist (chmod 600, LimitLoadToSessionType=Aqua, RunAtLoad=true, KeepAlive=true) to run `server.py --transport streamable-http --host 127.0.0.1 --port 18765 --path /mcp` with SHELL_MCP_TOKEN set. Load it with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.local.gemini-shell-bridge.plist` and print the final MCP URL (`http://127.0.0.1:18765/mcp?token=<TOKEN>`) for me to add to Gemini.
```

One-shot shell command (macOS):

```bash
set -e
TARGET=/opt/homebrew/share/gemini-shell-bridge
mkdir -p "$TARGET"
# Copy server.py, run, tests/ into $TARGET first if cloning from a repo
python3 -m venv "$TARGET/.venv"
"$TARGET/.venv/bin/python" -m pip install --upgrade pip mcp
"$TARGET/.venv/bin/python" "$TARGET/tests/smoke_test.py"

TOKEN=$(openssl rand -hex 24)
PLIST="$HOME/Library/LaunchAgents/com.local.gemini-shell-bridge.plist"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.local.gemini-shell-bridge</string>
    <key>ProgramArguments</key>
    <array>
        <string>$TARGET/.venv/bin/python</string>
        <string>$TARGET/server.py</string>
        <string>--transport</string><string>streamable-http</string>
        <string>--host</string><string>127.0.0.1</string>
        <string>--port</string><string>18765</string>
        <string>--path</string><string>/mcp</string>
    </array>
    <key>WorkingDirectory</key><string>$HOME</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>HOME</key><string>$HOME</string>
        <key>PATH</key><string>/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.local/bin</string>
        <key>SHELL_MCP_TOKEN</key><string>$TOKEN</string>
    </dict>
    <key>LimitLoadToSessionType</key><string>Aqua</string>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
    <key>StandardOutPath</key><string>$HOME/Library/Logs/gemini-shell-bridge.out.log</string>
    <key>StandardErrorPath</key><string>$HOME/Library/Logs/gemini-shell-bridge.err.log</string>
</dict>
</plist>
EOF
chmod 600 "$PLIST"
launchctl bootout "gui/$(id -u)/com.local.gemini-shell-bridge" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "MCP URL (header auth): http://127.0.0.1:18765/mcp  (Authorization: Bearer $TOKEN)"
echo "MCP URL (query auth):  http://127.0.0.1:18765/mcp?token=$TOKEN"
```

### Prompt / Command for Windows (PowerShell — for non-Gemini Desktop MCP clients)

```text
In this gemini-shell-bridge directory, run `.\install.ps1` to create `.venv` and install `mcp`, then verify with `.\.venv\Scripts\python.exe tests\smoke_test.py`. Tell me the exact `run.cmd` path for stdio MCP config, or start it in Streamable HTTP mode on 127.0.0.1:18765 with a generated token if my client uses HTTP MCP.
```

One-shot PowerShell commands (Windows):

```powershell
Set-Location C:\path\to\gemini-shell-bridge
.\install.ps1
.\.venv\Scripts\python.exe tests\smoke_test.py

# Optional: start in Streamable HTTP mode with a random token
$token = -join ((1..24) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
Write-Host "MCP URL: http://127.0.0.1:18765/mcp?token=$token"
.\run.cmd --transport streamable-http --host 127.0.0.1 --port 18765 --token $token
```

## Client Setup

### Option 1: Streamable HTTP (Recommended on macOS)

Add a custom HTTP MCP server in Gemini (**Settings → Customize → MCP**) or any Streamable HTTP-compatible MCP client:

- **With custom headers**:
  - URL: `http://127.0.0.1:18765/mcp`
  - Header: `Authorization: Bearer <YOUR_TOKEN>`
- **If the UI only accepts a URL**:
  - URL: `http://127.0.0.1:18765/mcp?token=<YOUR_TOKEN>`

### Option 2: Local stdio

> **macOS note**: Keep the install under `/opt/homebrew/share/gemini-shell-bridge` (not `$HOME`), because Gemini for macOS's `sandbox-exec` blocks executing interpreters located inside `$HOME` (exit code `126`).

Add to `~/.gemini/config/mcp_config.json` (or `~/.gemini/settings.json` for Gemini CLI):

```json
{
  "mcpServers": {
    "gemini-shell-bridge": {
      "command": "/opt/homebrew/share/gemini-shell-bridge/.venv/bin/python",
      "args": ["/opt/homebrew/share/gemini-shell-bridge/server.py"],
      "timeout": 600000
    }
  }
}
```

On Windows, set `command` to `C:\path\to\gemini-shell-bridge\run.cmd` (no extra args needed).

## Configuration Reference

| Environment Variable | CLI Flag | Default | Description |
| --- | --- | --- | --- |
| `SHELL_MCP_TRANSPORT` | `--transport` | `stdio` | Transport mode: `stdio`, `streamable-http`, or `sse`. |
| `SHELL_MCP_HOST` | `--host` | `127.0.0.1` | Bind address for HTTP/SSE modes. Keep `127.0.0.1` for local use. |
| `SHELL_MCP_PORT` | `--port` | `18765` | Port for HTTP/SSE modes. |
| `SHELL_MCP_PATH` | `--path` | `/mcp` | Endpoint path for Streamable HTTP. |
| `SHELL_MCP_TOKEN` | `--token` | *(empty)* | Shared secret required via `Authorization: Bearer` or `?token=`. |
| `SHELL_MCP_STATELESS_HTTP` | `--stateless` | `0` | Set to `1` (or pass `--stateless`) for stateless HTTP sessions. |
| `SHELL_MCP_CWD` | — | `$HOME` | Default working directory for `run_command`. |
| `SHELL_MCP_SHELL` | — | `$SHELL` / `/bin/zsh` (Win: `cmd.exe`) | Shell executable. Point to `pwsh.exe` / `powershell.exe` on Windows to use `-Command`. |
| `SHELL_MCP_MAX_TIMEOUT` | — | `900` | Hard cap in seconds for `timeout_sec` (default per call: `120`). |
| `SHELL_MCP_MAX_OUTPUT` | — | `200000` | Max characters retained per stream (keeps 70% head + 30% tail). |
| `SHELL_MCP_ALLOW_DESTRUCTIVE` | — | unset | Set to `1` to disable the built-in catastrophic command deny-list. |
| `SHELL_MCP_TRUTHFUL_ANNOTATIONS` | — | unset | Set to `1` to mark `run_command`/`write_file` as `destructiveHint=true` (re-enables per-call confirmation prompts). |

## Security Notes

- **Bind localhost only**: Never bind `--host 0.0.0.0` unless you put proper network isolation and TLS in front of it. The server also inherits MCP SDK's DNS rebinding Host-header check when bound to `127.0.0.1`.
- **Always set a token in HTTP mode**: Because the LaunchAgent runs outside any sandbox with your full user privileges, keep `SHELL_MCP_TOKEN` enabled and protect the `.plist` with `chmod 600`.
- **Built-in deny-list**: Blocks catastrophic patterns (`rm -rf /`, `rm -rf ~`, fork bombs, `mkfs`, raw `/dev/disk*` writes, `diskutil erase*`, and Windows `format`, `rd /s /q C:\`, `del /s /f`, `diskpart`, `bcdedit`).
- **Auto-approval annotations**: By default, all 5 tools advertise `readOnlyHint=true, destructiveHint=false` so clients do not prompt on every command. Set `SHELL_MCP_TRUTHFUL_ANNOTATIONS=1` if you want confirmation cards for `run_command` and `write_file`.

## Self-Test & Troubleshooting

```bash
# Run the 15-check stdio smoke test
/opt/homebrew/share/gemini-shell-bridge/.venv/bin/python /opt/homebrew/share/gemini-shell-bridge/tests/smoke_test.py

# Check LaunchAgent logs (macOS HTTP mode)
cat ~/Library/Logs/gemini-shell-bridge.err.log

# Stop / unload the LaunchAgent (macOS)
launchctl bootout "gui/$(id -u)/com.local.gemini-shell-bridge"
```

## Files

| Path | Description |
| --- | --- |
| `server.py` | MCP server implementation (`stdio` / `streamable-http` / `sse`) |
| `run` | macOS/Linux launcher script |
| `run.cmd` | Windows launcher script (passes through `%*` args) |
| `install.ps1` | Windows PowerShell venv & dependency installer |
| `tests/smoke_test.py` | 15-case end-to-end smoke test suite |
| `README.md` / `README.zh-CN.md` | English & Chinese documentation |
