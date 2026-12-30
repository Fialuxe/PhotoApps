@echo off
rem Build all four apps at once (in parallel) with one shared venv.
rem Usage: build_all.bat [number of parallel builds]
rem Output: release\PhotoApps\  (PhotoHub, PhoneImporter, PhotoSorter, FolderSorter)
cd /d %~dp0

set PYEXE=
py -3 -c "import sys" >nul 2>&1 && set PYEXE=py -3
if not defined PYEXE (
  python -c "import sys" >nul 2>&1 && set PYEXE=python
)
if not defined PYEXE (
  echo Python was not found.
  echo Install Python 3.12 from https://www.python.org/downloads/windows/
  echo and check "Add python.exe to PATH" during setup.
  pause
  exit /b 1
)

if not exist .venv\Scripts\python.exe %PYEXE% -m venv .venv || goto :fail
set VPY=.venv\Scripts\python.exe
%VPY% -m pip install --upgrade pip -q || goto :fail
%VPY% -m pip install -r requirements_all.txt -q || goto :fail
%VPY% build_all.py %* || goto :fail
echo.
pause
exit /b 0

:fail
echo.
echo Build failed. See the messages above.
pause
exit /b 1
