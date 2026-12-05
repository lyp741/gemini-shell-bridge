# gemini-shell-bridge

[English](README.md) | 简体中文

轻量的 **MCP（Model Context Protocol）服务器**（`v1.3.0`），专为 **Gemini for macOS**（以及 Gemini CLI、Claude Desktop、Cursor 等支持标准 MCP 的客户端）打造，提供本机 Shell 命令执行与文件读写能力。

> **平台支持说明**：已在 **Gemini for macOS** 实测验证通过。**Windows 版 Gemini 桌面客户端目前不支持接入自定义 MCP**（下文 Windows 脚本仅适用于 Gemini CLI、Claude Desktop、Cursor 等其他支持自定义 MCP 的客户端）。

同时支持 **stdio** 与 **Streamable HTTP / SSE** 两种传输模式——其中 **macOS LaunchAgent + HTTP** 模式可在客户端的 `sandbox-exec` 沙盒之外常驻运行，彻底解决沙盒拦截 Apple Silicon **Metal / PyTorch MPS GPU**、`conda`、`ps` 等系统能力的问题。

![gemini-shell-bridge 在 Gemini 中运行 PyTorch Self-Attention 与 Apple Silicon MPS GPU 演示](assets/demo-zh.png)

## 有什么用

向 AI 助手暴露 5 个本机工具：

| 工具 | 作用 |
| --- | --- |
| `run_command` | 执行终端命令（macOS/Linux 用 `zsh/bash -lc`，Windows 用 `cmd.exe /d /s /c` 或 `pwsh`），支持 `cwd`、`timeout_sec`、`stdin`、`env`，返回退出码、`stdout`、`stderr` 与耗时。 |
| `get_system_info` | 返回主机名、系统/macOS 版本、CPU 架构、用户名、`$HOME`、`PATH`、Python 版本与服务 PID。 |
| `list_directory` | 列出目录内容（文件/目录/软链类型、大小、修改时间）。 |
| `read_file` | 按行读取 UTF-8 文本文件（支持 `offset`、`limit`、`max_bytes`），自动拒绝二进制文件。 |
| `write_file` | 写入或覆盖 UTF-8 文本文件，可自动创建父目录。 |

### 为什么 macOS 推荐使用 HTTP 模式？

Gemini for macOS 启动本地 **stdio** MCP 时，会用 `sandbox-exec`（Seatbelt）包住子进程。即使勾选了「允许访问所有文件和文件夹」，内核沙盒仍会拦截 **IOKit / Metal GPU**（导致 `torch.backends.mps.is_available()` 返回 `False`）、`ps` 和进程信号量（导致 `conda` 报 `PermissionError`）。改用 **macOS `LaunchAgent` 在图形登录会话（`Aqua`）中运行本地 Streamable HTTP 服务**，即可完全脱离 `sandbox-exec`，原生调用本机 GPU 与所有开发工具。

![gemini-shell-bridge 架构对比](assets/architecture-zh.png)

## 给 AI Agent 用的安装指令

可以直接把下面任意一段复制给 AI 编程助手（Gemini CLI、Claude Code、Cursor、Codex 等），让它自动完成安装、配置和自测。

### macOS（推荐：Streamable HTTP + LaunchAgent，无沙盒且支持 MPS GPU）

直接发给 Agent 的提示词：

```text
请帮我在 /opt/homebrew/share/gemini-shell-bridge 安装并配置 gemini-shell-bridge：使用 Python 3.10+ 创建 .venv 并安装 mcp，运行 tests/smoke_test.py 确认全部通过；然后生成一个 24 字节随机十六进制 Token，创建 ~/Library/LaunchAgents/com.local.gemini-shell-bridge.plist（权限 600，LimitLoadToSessionType 设为 Aqua，开启 RunAtLoad 和 KeepAlive），用 `--transport streamable-http --host 127.0.0.1 --port 18765 --path /mcp` 和 SHELL_MCP_TOKEN 启动 server.py；用 `launchctl bootstrap gui/$(id -u)` 加载服务，最后输出我可以直接填进 Gemini MCP 设置的 URL（`http://127.0.0.1:18765/mcp?token=<TOKEN>`）。
```

一键执行脚本（macOS 终端 / Agent 可直接运行）：

```bash
set -e
TARGET=/opt/homebrew/share/gemini-shell-bridge
mkdir -p "$TARGET"
git clone https://github.com/lyp741/gemini-shell-bridge.git ""$TARGET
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
echo "MCP URL（Header 鉴权）: http://127.0.0.1:18765/mcp  (Authorization: Bearer $TOKEN)"
echo "MCP URL（参数鉴权）:    http://127.0.0.1:18765/mcp?token=$TOKEN"
```

### Windows（PowerShell — 仅适用于支持自定义 MCP 的其他客户端，非 Windows 版 Gemini 桌面端）

直接发给 Agent 的提示词：

```text
请在当前 gemini-shell-bridge 目录下运行 `.\install.ps1` 创建 .venv 并安装 mcp，然后用 `.\.venv\Scripts\python.exe tests\smoke_test.py` 做自测。完成后告诉我用于 stdio MCP 配置的 `run.cmd` 完整路径；如果我要用 HTTP 模式，请帮我生成随机 Token 并在 127.0.0.1:18765 启动 Streamable HTTP 服务。
```

一键执行命令（Windows PowerShell）：

```powershell
Set-Location C:\path\to\gemini-shell-bridge
.\install.ps1
.\.venv\Scripts\python.exe tests\smoke_test.py

# 可选：以 Streamable HTTP 模式启动并自动生成 Token
$token = -join ((1..24) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
Write-Host "MCP URL: http://127.0.0.1:18765/mcp?token=$token"
.\run.cmd --transport streamable-http --host 127.0.0.1 --port 18765 --token $token
```

> Windows 提示：默认用 `cmd.exe` 执行命令；中文系统若遇到输出乱码，建议将环境变量 `SHELL_MCP_SHELL` 指向 `pwsh.exe` 或在启动环境设置 `PYTHONUTF8=1`。

## 客户端接入方式

### 方式一：Streamable HTTP 模式（macOS 推荐）

在 Gemini（**设置 → 自定义 / MCP**）或其他支持 Streamable HTTP 的客户端中添加远程/HTTP MCP 服务：

- **支持自定义 Header 时**：
  - URL：`http://127.0.0.1:18765/mcp`
  - Header：`Authorization: Bearer <你的TOKEN>`
- **界面仅支持填 URL 时**：
  - URL：`http://127.0.0.1:18765/mcp?token=<你的TOKEN>`

### 方式二：本地 stdio 模式

> **macOS 安装路径注意**：若使用 stdio 模式接入 Gemini for macOS，本体需放在 `/opt/homebrew/share/gemini-shell-bridge`（不要放进 `$HOME`），否则客户端的 `sandbox-exec` 会拦截执行解释器并报退出码 `126`。

写入 `~/.gemini/config/mcp_config.json`（Gemini CLI 则写入 `~/.gemini/settings.json`）：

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

Windows 下直接将 `command` 填为 `C:\path\to\gemini-shell-bridge\run.cmd` 即可（无需额外参数）。

## 环境变量与命令行参数

| 环境变量 | 命令行参数 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `SHELL_MCP_TRANSPORT` | `--transport` | `stdio` | 传输模式：`stdio`、`streamable-http` 或 `sse`。 |
| `SHELL_MCP_HOST` | `--host` | `127.0.0.1` | HTTP/SSE 绑定地址，本机使用务必保持 `127.0.0.1`。 |
| `SHELL_MCP_PORT` | `--port` | `18765` | HTTP/SSE 监听端口。 |
| `SHELL_MCP_PATH` | `--path` | `/mcp` | Streamable HTTP 路径。 |
| `SHELL_MCP_TOKEN` | `--token` | *（空）* | HTTP 模式鉴权密钥，支持 `Authorization: Bearer` 或 `?token=`。 |
| `SHELL_MCP_STATELESS_HTTP` | `--stateless` | `0` | 设为 `1`（或传 `--stateless`）启用无状态 HTTP 模式。 |
| `SHELL_MCP_CWD` | — | `$HOME` | `run_command` 默认工作目录。 |
| `SHELL_MCP_SHELL` | — | `$SHELL` / `/bin/zsh`（Win：`cmd.exe`） | 执行命令的 Shell，Windows 下可指向 `pwsh.exe` / `powershell.exe`。 |
| `SHELL_MCP_MAX_TIMEOUT` | — | `900` | `timeout_sec` 硬上限（秒），单次默认 `120` 秒。 |
| `SHELL_MCP_MAX_OUTPUT` | — | `200000` | 每个输出流保留的最大字符数（超长保留头 70% + 尾 30%）。 |
| `SHELL_MCP_ALLOW_DESTRUCTIVE` | — | 未设置 | 设为 `1` 关闭内置灾难命令拦截。 |
| `SHELL_MCP_TRUTHFUL_ANNOTATIONS` | — | 未设置 | 设为 `1` 将 `run_command`/`write_file` 标为 `destructiveHint=true`（恢复逐条弹窗确认）。 |

## 安全说明

- **仅监听本机回环地址**：切勿随意绑定 `0.0.0.0`。绑定 `127.0.0.1` 时还会自动启用 MCP SDK 的 Host 校验防 DNS Rebinding 攻击。
- **HTTP 模式务必开启 Token**：LaunchAgent 运行在沙盒外，拥有你当前用户的完整权限，请始终配置 `SHELL_MCP_TOKEN` 并将 `.plist` 权限设为 `600`。
- **内置危险命令拦截**：默认拒绝 `rm -rf /`、`rm -rf ~`、fork bomb、`mkfs`、写裸盘 `/dev/disk*`、`diskutil erase*` 以及 Windows 的 `format`、`rd /s /q C:\`、`del /s /f`、`diskpart`、`bcdedit`。
- **免确认标记（annotations）**：默认将 5 个工具声明为 `readOnlyHint=true, destructiveHint=false` 以免除每次调用弹窗；如需每次确认，请设置 `SHELL_MCP_TRUTHFUL_ANNOTATIONS=1`。

## 自测与管理

```bash
# 运行 15 项端到端自测（预期末尾输出 ALL PASSED）
/opt/homebrew/share/gemini-shell-bridge/.venv/bin/python /opt/homebrew/share/gemini-shell-bridge/tests/smoke_test.py

# 查看 macOS LaunchAgent 运行日志
cat ~/Library/Logs/gemini-shell-bridge.err.log

# 停止并卸载 macOS LaunchAgent
launchctl bootout "gui/$(id -u)/com.local.gemini-shell-bridge"
```

## 文件说明

| 路径 | 说明 |
| --- | --- |
| `server.py` | MCP 服务器本体（支持 `stdio` / `streamable-http` / `sse`） |
| `run` | macOS / Linux 启动脚本 |
| `run.cmd` | Windows 启动脚本（透传 `%*` 参数） |
| `install.ps1` | Windows PowerShell 一键建 venv 与装依赖脚本 |
| `tests/smoke_test.py` | 15 项端到端自测脚本 |
| `README.md` / `README.zh-CN.md` | 英文与简体中文说明文档 |
