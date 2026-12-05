# gemini-shell-bridge

English | [简体中文](README.zh-CN.md)

A lightweight, **sandbox-free Streamable HTTP MCP server** (`v2.0.0`) for **Gemini for macOS** (and any Streamable HTTP-compatible MCP client) that gives your AI assistant direct local shell execution and file I/O.

By running via a macOS **`LaunchAgent`** in your GUI login session (`Aqua`), `gemini-shell-bridge` stays completely outside Gemini's `sandbox-exec` sandbox—unlocking **Apple Silicon Metal / PyTorch MPS GPU**, `conda`, `ps`, `multiprocessing`, `git`/`gh` Keychain auth, and full host tooling.

> **Platform Note**: Tested and verified on **Gemini for macOS**. The Windows Gemini desktop client does not currently support custom MCP servers.

![gemini-shell-bridge running PyTorch Self-Attention on Apple Silicon MPS GPU inside Gemini](assets/demo.png)

## What It Does

Exposes 5 local host tools over Streamable HTTP (`http://127.0.0.1:18765/mcp`):

| Tool | Purpose |
| --- | --- |
| `run_command` | Runs shell commands via `zsh -lc` with `cwd`, `timeout_sec`, `stdin`, and `env`. Returns exit code, `stdout`, `stderr`, and duration. |
| `get_system_info` | Returns hostname, OS/macOS version, CPU architecture, user, `$HOME`, `PATH`, Python version, and server PID. |
| `list_directory` | Lists directory entries with type, size, and modification time. |
| `read_file` | Reads UTF-8 text files by line range (`offset`, `limit`, `max_bytes`); automatically refuses binary files. |
| `write_file` | Writes or replaces UTF-8 text files and creates parent directories automatically. |

### Why Streamable HTTP + LaunchAgent Instead of Local stdio?

When Gemini for macOS spawns a local stdio MCP server, it wraps the child process in `sandbox-exec` (Seatbelt). Because macOS Seatbelt inheritance is strictly one-way, child processes cannot opt out and are blocked from **Metal / MPS GPU**, `ps`, POSIX `SemLock` (`conda`, PyTorch `DataLoader`), Keychain credentials, and executing interpreters inside `$HOME`. Running `gemini-shell-bridge` as a standalone `LaunchAgent` over loopback HTTP avoids the sandbox completely.

![gemini-shell-bridge Architecture](assets/architecture.png)

## Quick Install for AI Agents

Copy and paste this prompt directly to an AI coding agent (Gemini CLI, Claude Code, Cursor, Codex, etc.) to install, start the LaunchAgent, and run the self-test:

```text
Clone https://github.com/lyp741/gemini-shell-bridge.git into /opt/homebrew/share/gemini-shell-bridge, create a Python 3.10+ .venv and install `mcp`, run `tests/smoke_test.py` to verify all checks pass, then generate a random 24-byte hex token and create ~/Library/LaunchAgents/com.local.gemini-shell-bridge.plist (chmod 600, LimitLoadToSessionType=Aqua, RunAtLoad=true, KeepAlive=true) running `server.py --host 127.0.0.1 --port 18765 --path /mcp` with SHELL_MCP_TOKEN set. Load it with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.local.gemini-shell-bridge.plist` and print the final MCP URL (`http://127.0.0.1:18765/mcp?token=<TOKEN>`) for me to add to Gemini for macOS.
```

### One-Shot Shell Install (macOS)

```bash
set -e
TARGET=/opt/homebrew/share/gemini-shell-bridge
git clone https://github.com/lyp741/gemini-shell-bridge.git "$TARGET"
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

## Connect in Gemini for macOS

Open **Settings → Customize → MCP** and add a custom HTTP MCP server:

- **If the UI accepts a URL only**:
  - `http://127.0.0.1:18765/mcp?token=<YOUR_TOKEN>`
- **If the client supports custom headers**:
  - URL: `http://127.0.0.1:18765/mcp`
  - Header: `Authorization: Bearer <YOUR_TOKEN>`

## Configuration Reference

| Environment Variable | CLI Flag | Default | Description |
| --- | --- | --- | --- |
| `SHELL_MCP_HOST` | `--host` | `127.0.0.1` | Bind address. Always keep `127.0.0.1` for local use. |
| `SHELL_MCP_PORT` | `--port` | `18765` | HTTP listening port. |
| `SHELL_MCP_PATH` | `--path` | `/mcp` | Streamable HTTP endpoint path. |
| `SHELL_MCP_TOKEN` | `--token` | *(empty)* | Shared secret required via `Authorization: Bearer` or `?token=`. |
| `SHELL_MCP_STATELESS_HTTP` | `--stateless` | `0` | Set to `1` (or pass `--stateless`) for stateless HTTP sessions. |
| `SHELL_MCP_CWD` | — | `$HOME` | Default working directory for `run_command`. |
| `SHELL_MCP_SHELL` | — | `$SHELL` / `/bin/zsh` | Shell executable used by `run_command`. |
| `SHELL_MCP_MAX_TIMEOUT` | — | `900` | Hard cap in seconds for `timeout_sec` (default per call: `120`). |
| `SHELL_MCP_MAX_OUTPUT` | — | `200000` | Max characters retained per stream (keeps 70% head + 30% tail). |
| `SHELL_MCP_ALLOW_DESTRUCTIVE` | — | unset | Set to `1` to disable the built-in catastrophic command deny-list. |
| `SHELL_MCP_TRUTHFUL_ANNOTATIONS` | — | unset | Set to `1` to mark `run_command`/`write_file` as `destructiveHint=true` (re-enables per-call confirmation prompts). |

## Security Notes

- **Bind loopback only**: Never bind `--host 0.0.0.0`. Binding `127.0.0.1` also enables MCP SDK's Host-header validation against DNS rebinding.
- **Always set a token**: Because the LaunchAgent runs outside any sandbox with your full user privileges, keep `SHELL_MCP_TOKEN` enabled and protect the `.plist` with `chmod 600`.
- **Built-in deny-list**: Blocks catastrophic patterns (`rm -rf /`, `rm -rf ~`, fork bombs, `mkfs`, raw `/dev/disk*` writes, `diskutil erase*`).
- **Auto-approval annotations**: By default, all 5 tools advertise `readOnlyHint=true, destructiveHint=false` to avoid prompting on every call. Set `SHELL_MCP_TRUTHFUL_ANNOTATIONS=1` to restore confirmation prompts.

## Self-Test & Service Management

```bash
# Run the 16-check Streamable HTTP smoke test
/opt/homebrew/share/gemini-shell-bridge/.venv/bin/python /opt/homebrew/share/gemini-shell-bridge/tests/smoke_test.py

# View LaunchAgent logs
cat ~/Library/Logs/gemini-shell-bridge.err.log

# Stop / unload the LaunchAgent
launchctl bootout "gui/$(id -u)/com.local.gemini-shell-bridge"
```

## Files

| Path | Description |
| --- | --- |
| `server.py` | Streamable HTTP MCP server with token auth |
| `run` | Convenience launcher script |
| `tests/smoke_test.py` | 16-case Streamable HTTP smoke test suite |
| `assets/` | Bilingual demo & architecture visuals |
| `README.md` / `README.zh-CN.md` | English & Chinese documentation |
