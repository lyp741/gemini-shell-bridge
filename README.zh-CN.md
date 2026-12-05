# gemini-shell-bridge

[English](README.md) | 简体中文

轻量、**无沙盒的 Streamable HTTP MCP 服务器**（`v2.0.0`），专为 **Gemini for macOS**（以及支持 Streamable HTTP 的标准 MCP 客户端）打造，提供原生本机 Shell 执行与文件读写能力。

通过 macOS **`LaunchAgent`** 在图形登录会话（`Aqua`）中独立常驻，彻底脱离 Gemini 客户端的 `sandbox-exec` 限制——原生支持 **Apple Silicon Metal / PyTorch MPS GPU**、`conda`、`ps`、多进程 `multiprocessing`、`git`/`gh` 钥匙串认证与完整本机工具链。

> **平台说明**：已在 **Gemini for macOS** 实测验证通过；Windows 版 Gemini 桌面客户端目前暂不支持自定义 MCP。

![gemini-shell-bridge 在 Gemini 中运行 PyTorch Self-Attention 与 Apple Silicon MPS GPU 演示](assets/demo-zh.png)

## 有什么用

通过本地 Streamable HTTP（`http://127.0.0.1:18765/mcp`）向 AI 助手暴露 5 个宿主机工具：

| 工具 | 作用 |
| --- | --- |
| `run_command` | 通过 `zsh -lc` 执行终端命令，支持 `cwd`、`timeout_sec`、`stdin`、`env`，返回退出码、`stdout`、`stderr` 与耗时。 |
| `get_system_info` | 返回主机名、系统/macOS 版本、CPU 架构、用户名、`$HOME`、`PATH`、Python 版本与服务 PID。 |
| `list_directory` | 列出目录内容（文件/目录/软链类型、大小、修改时间）。 |
| `read_file` | 按行读取 UTF-8 文本文件（支持 `offset`、`limit`、`max_bytes`），自动拒绝二进制文件。 |
| `write_file` | 写入或覆盖 UTF-8 文本文件，可自动创建父目录。 |

### 为什么不用本地 stdio，而改用 Streamable HTTP + LaunchAgent？

Gemini for macOS 拉起本地 stdio MCP 时，会用 `sandbox-exec`（Seatbelt）包住子进程。由于 macOS 沙盒是单向不可逆继承的，子进程会被拦截 **Metal / MPS GPU**、`ps`、POSIX `SemLock`（导致 `conda` 和 PyTorch `DataLoader` 报错）、钥匙串凭据以及 `$HOME` 下的解释器执行。将 `gemini-shell-bridge` 作为独立 `LaunchAgent` 跑在沙盒外并通过本机回环 HTTP 接入，可以一次性绕开以上所有限制。

![gemini-shell-bridge 架构对比](assets/architecture-zh.png)

## 给 AI Agent 用的安装指令

可以直接把下面这段提示词发给 AI 编程助手（Gemini CLI、Claude Code、Cursor、Codex 等），让它自动完成克隆、装依赖、配 LaunchAgent 与自测：

```text
请帮我将 https://github.com/lyp741/gemini-shell-bridge.git 克隆到 /opt/homebrew/share/gemini-shell-bridge，使用 Python 3.10+ 创建 .venv 并安装 mcp，运行 tests/smoke_test.py 确认全部通过；然后生成一个 24 字节随机十六进制 Token，创建 ~/Library/LaunchAgents/com.local.gemini-shell-bridge.plist（权限 600，LimitLoadToSessionType 设为 Aqua，开启 RunAtLoad 和 KeepAlive），用 `--host 127.0.0.1 --port 18765 --path /mcp` 和 SHELL_MCP_TOKEN 启动 server.py；用 `launchctl bootstrap gui/$(id -u)` 加载服务，最后输出我可以直接填进 Gemini for macOS 的 MCP URL（`http://127.0.0.1:18765/mcp?token=<TOKEN>`）。
```

### 一键安装脚本（macOS）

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
echo "MCP URL（Header 鉴权）: http://127.0.0.1:18765/mcp  (Authorization: Bearer $TOKEN)"
echo "MCP URL（参数鉴权）:    http://127.0.0.1:18765/mcp?token=$TOKEN"
```

## 在 Gemini for macOS 中接入

打开 **设置 → 自定义 / MCP**，添加一个自定义 HTTP MCP 服务：

- **界面仅支持填写 URL 时**：
  - `http://127.0.0.1:18765/mcp?token=<你的TOKEN>`
- **客户端支持自定义 Header 时**：
  - URL：`http://127.0.0.1:18765/mcp`
  - Header：`Authorization: Bearer <你的TOKEN>`

## 环境变量与命令行参数

| 环境变量 | 命令行参数 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `SHELL_MCP_HOST` | `--host` | `127.0.0.1` | HTTP 绑定地址，本机使用务必保持 `127.0.0.1`。 |
| `SHELL_MCP_PORT` | `--port` | `18765` | HTTP 监听端口。 |
| `SHELL_MCP_PATH` | `--path` | `/mcp` | Streamable HTTP 路径。 |
| `SHELL_MCP_TOKEN` | `--token` | *（空）* | 鉴权密钥，支持 `Authorization: Bearer` 或 `?token=`。 |
| `SHELL_MCP_STATELESS_HTTP` | `--stateless` | `0` | 设为 `1`（或传 `--stateless`）启用无状态 HTTP 模式。 |
| `SHELL_MCP_CWD` | — | `$HOME` | `run_command` 默认工作目录。 |
| `SHELL_MCP_SHELL` | — | `$SHELL` / `/bin/zsh` | `run_command` 使用的 Shell。 |
| `SHELL_MCP_MAX_TIMEOUT` | — | `900` | `timeout_sec` 硬上限（秒），单次默认 `120` 秒。 |
| `SHELL_MCP_MAX_OUTPUT` | — | `200000` | 每个输出流保留的最大字符数（超长保留头 70% + 尾 30%）。 |
| `SHELL_MCP_ALLOW_DESTRUCTIVE` | — | 未设置 | 设为 `1` 关闭内置灾难命令拦截。 |
| `SHELL_MCP_TRUTHFUL_ANNOTATIONS` | — | 未设置 | 设为 `1` 将 `run_command`/`write_file` 标为 `destructiveHint=true`（恢复逐条弹窗确认）。 |

## 安全说明

- **仅监听本机回环地址**：切勿绑定 `0.0.0.0`。绑定 `127.0.0.1` 时会自动启用 MCP SDK 的 Host 校验防 DNS Rebinding 攻击。
- **务必开启 Token**：LaunchAgent 运行在沙盒外，拥有你当前用户的完整权限，请始终配置 `SHELL_MCP_TOKEN` 并将 `.plist` 权限设为 `600`。
- **内置危险命令拦截**：默认拒绝 `rm -rf /`、`rm -rf ~`、fork bomb、`mkfs`、写裸盘 `/dev/disk*`、`diskutil erase*`。
- **免确认标记（annotations）**：默认将 5 个工具声明为 `readOnlyHint=true, destructiveHint=false` 以免除每次调用弹窗；如需逐条确认，请设置 `SHELL_MCP_TRUTHFUL_ANNOTATIONS=1`。

## 自测与服务管理

```bash
# 运行 16 项 Streamable HTTP 端到端自测（预期输出 ALL PASSED）
/opt/homebrew/share/gemini-shell-bridge/.venv/bin/python /opt/homebrew/share/gemini-shell-bridge/tests/smoke_test.py

# 查看 LaunchAgent 运行日志
cat ~/Library/Logs/gemini-shell-bridge.err.log

# 停止并卸载 LaunchAgent
launchctl bootout "gui/$(id -u)/com.local.gemini-shell-bridge"
```

## 文件说明

| 路径 | 说明 |
| --- | --- |
| `server.py` | 带 Token 鉴权的 Streamable HTTP MCP 服务器 |
| `run` | 快捷启动脚本 |
| `tests/smoke_test.py` | 16 项 Streamable HTTP 端到端自测脚本 |
| `assets/` | 中英文演示图与架构对比图 |
| `README.md` / `README.zh-CN.md` | 英文与简体中文说明文档 |
