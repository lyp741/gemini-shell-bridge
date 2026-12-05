#Requires -Version 5.1
# Sets up a local venv for local-shell-mcp on Windows.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path -Parent $MyInvocation.MyCommand.Path)

py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip mcp
& .\.venv\Scripts\python.exe -c "from mcp.server.mcpserver import MCPServer; print('local-shell-mcp deps OK')"

Write-Host ""
Write-Host "Done. Launch command:"
Write-Host "  $PWD\.venv\Scripts\python.exe $PWD\server.py"
Write-Host "or simply:"
Write-Host "  $PWD\run.cmd"
