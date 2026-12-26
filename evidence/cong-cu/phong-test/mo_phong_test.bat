@echo off
REM PBL4 - Phong test co minh hoa UT-10, UT-11, UT-12 (nhap dup chuot de mo)
chcp 65001 >nul
cd /d "%~dp0..\..\.."
if not exist ".venv\Scripts\python.exe" (
  echo [LOI] Khong thay .venv\Scripts\python.exe trong %CD%
  pause
  exit /b 1
)
if not exist "frontend\dist\index.html" (
  echo [LOI] Chua build dashboard: khong thay frontend\dist\index.html
  pause
  exit /b 1
)
".venv\Scripts\python.exe" evidence\cong-cu\phong-test\phong_test.py %*
if errorlevel 1 echo [LOI] Phong test dung vi loi. Xem dong bao loi phia tren.
pause
