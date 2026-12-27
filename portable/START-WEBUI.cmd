@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0runtime\node;%~dp0runtime\python;%PATH%"
set "SIEMENS_QEMU_TRANSPARENT=1"
set "PYTHONUTF8=1"
"%~dp0runtime\python\python.exe" -B "%~dp0webui\server.py" --host 127.0.0.1 --port 8876 %*
if errorlevel 1 pause
