# 法智合规 LegalGuard — Windows 一键本地启动脚本（无需 Docker）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  法智合规 LegalGuard (Phase 1 MVP)" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "后端地址: http://127.0.0.1:8000 (API 文档: http://127.0.0.1:8000/docs)" -ForegroundColor Green
Write-Host "前端地址: http://localhost:5173" -ForegroundColor Green
Write-Host ""

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\backend'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\frontend'; npm.cmd run dev"
