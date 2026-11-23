@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================
echo   대성마이맥 소노라마 광클 이벤트 (매일 오후 6시)
echo ==========================================
set /p DAY=신청할 날짜의 "일"만 숫자로 입력 후 Enter (예: 24) : 
echo.
echo 11월 %DAY%일 오후 6시 정각에 자동 클릭합니다.
echo 잠시 후 열리는 브라우저에서 로그인하고, 이 검은 창으로 돌아와 Enter를 누르세요.
echo.
py clicker.py --mobile --reload --ready eventCheck --url "https://m.mimacstudy.com/mobile/ex/t1063/2026/1119/182315_indexfull.ds" --selector "li:has-text('11월 %DAY%일') button.btn_enter" --time "2026-11-%DAY% 18:00:00"
pause
