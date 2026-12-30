@echo off
title Vendor Evaluation and Procurement
cd /d "%~dp0"
if not exist requirements.txt goto notextracted
set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(sys.version_info < (3,10))"
if errorlevel 1 goto nopython
if exist venv\ready.txt goto run
echo First start: installing the needed packages. This needs internet and can take 3 to 10 minutes.
if not exist venv\Scripts\python.exe %PY% -m venv venv
if errorlevel 1 goto failed
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo ok> venv\ready.txt
:run
venv\Scripts\python.exe run.py
pause
exit /b
:notextracted
echo Please extract the ZIP file first: right-click it, choose Extract All, then open the extracted folder.
pause
exit /b
:nopython
echo Python 3.10 or newer was not found.
echo 1. Open https://www.python.org/downloads/ and install Python.
echo 2. In the installer, tick "Add python.exe to PATH".
echo 3. Double-click START_WINDOWS.bat again.
pause
exit /b
:failed
echo Installation did not finish. Check your internet connection and double-click START_WINDOWS.bat again.
pause
