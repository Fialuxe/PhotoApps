@echo off
rem Build PhotoHub. Output: dist\PhotoHub\PhotoHub.exe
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
echo Using: %PYEXE%
%PYEXE% --version

if not exist .venv\Scripts\python.exe %PYEXE% -m venv .venv || goto :fail
set VPY=.venv\Scripts\python.exe
%VPY% -m pip install --upgrade pip || goto :fail
%VPY% -m pip install -r requirements.txt || goto :fail
%VPY% -m PyInstaller --noconfirm --clean --windowed --name PhotoHub ^
  --hidden-import pythoncom --hidden-import win32com.client ^
  --exclude-module tkinter --exclude-module numpy --exclude-module PIL ^
  --exclude-module unittest --exclude-module pydoc ^
  photo_hub.py || goto :fail
for %%F in (README.md README.ja.md LICENSE THIRD_PARTY_NOTICES.md) do copy /Y %%F dist\PhotoHub\ >nul
echo.
echo Done: dist\PhotoHub
pause
exit /b 0

:fail
echo.
echo Build failed. See the messages above.
pause
exit /b 1
