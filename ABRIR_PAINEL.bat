@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0abrir_painel.ps1"
if errorlevel 1 (
  echo.
  echo Ocorreu um erro ao iniciar. Confira a mensagem acima.
  pause
)
