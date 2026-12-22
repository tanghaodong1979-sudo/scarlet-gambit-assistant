@echo off
setlocal
chcp 65001 >nul
set "HERE=%~dp0"
set "PYW=C:\Users\A\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\pythonw.exe"
if exist "%PYW%" (
  start "" "%PYW%" "%HERE%overlay.py"
  exit /b 0
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw "%HERE%overlay.py"
  exit /b 0
)
echo Python not found. Run overlay.py with the Python that has Pillow and tkinter.
pause
