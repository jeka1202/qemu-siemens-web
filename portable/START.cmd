@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0runtime\node;%~dp0runtime\python;%PATH%"
set "SIEMENS_QEMU_TRANSPARENT=1"
set "PYTHONUTF8=1"
if not exist "%~dp0runtime\python\python.exe" goto missing
if not exist "%~dp0runtime\node\node.exe" goto missing
if not exist "%~dp0work\pmb887x-emu-bin-http-proxy\pmb887x-emu.exe" goto missing
"%~dp0runtime\python\python.exe" -B "%~dp0webui\server.py" --host 127.0.0.1 --port 8876 --demo %*
if errorlevel 1 pause
exit /b
:missing
echo Please extract the complete portable release first.
pause
exit /b 1
