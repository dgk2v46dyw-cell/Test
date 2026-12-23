@echo off
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto run
py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist .venv\Scripts\python.exe goto nopython
:run
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto fail
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check --only-binary :all: cryptg 2>nul
.venv\Scripts\python.exe app.py %*
pause
exit /b
:nopython
echo Python is not installed. Get it from https://www.python.org/downloads/ and check "Add python.exe to PATH".
pause
exit /b 1
:fail
echo Install failed. Check your internet connection and run this again.
pause
exit /b 1
