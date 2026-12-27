@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0runtime\node;%~dp0runtime\python;%PATH%"
"%~dp0runtime\python\python.exe" -B "%~dp0webui\install_ballet.py"
pause
