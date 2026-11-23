@echo off
chcp 65001 >nul
echo ==========================================
echo   정시 클릭 도우미 설치를 시작합니다
echo   (5~10분 걸릴 수 있어요. 창을 닫지 마세요)
echo ==========================================
cd /d "%~dp0"
py --version >nul 2>&1
if errorlevel 1 (
  echo.
  echo [오류] 파이썬이 설치되어 있지 않습니다.
  echo python.org 에서 파이썬을 먼저 설치한 뒤 다시 실행해 주세요.
  pause
  exit /b
)
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
py -m playwright install chromium
echo.
echo ==========================================
echo   설치 완료! 이제 "실행하기.bat" 을 더블클릭하세요.
echo ==========================================
pause
