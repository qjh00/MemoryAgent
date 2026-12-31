param(
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "未找到虚拟环境 Python：$python。请先在项目根目录创建 .venv 并安装依赖。"
}

# 本地开发：Web 与 Worker 轮询同进程启动；真实模型是否启用由 .env 中的
# MEMORY_AGENT_MODEL_RUNTIME_MODE=real、MODEL_CALLS_ENABLED=true、
# MEMORY_AGENT_EXPLICIT_REAL_CALLS=true 与 DASHSCOPE_API_KEY 共同决定。
$env:APP_ENV = 'dev'
$env:MEMORY_AGENT_COOKIE_SECURE = 'false'
$env:MEMORY_AGENT_WORKER_AUTOSTART = 'true'

Write-Host "启动拾忆本地服务（Web + 进程内 Worker 轮询）：http://127.0.0.1:$Port/login"
& $python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port $Port
