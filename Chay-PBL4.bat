@echo off
rem Bam dup de chay he thong PBL4 (Goi phuc vu tai ban).
rem Dong cua so nay, hoac bam Ctrl+C, de dung he thong.
setlocal
title PBL4 - Goi phuc vu
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
set "URL=http://127.0.0.1:8000"

rem --- Da chay san thi hoi: mo lai, chon lai che do, hay tat -------------
set "RUNMODE="
for /f "delims=" %%M in ('powershell -NoProfile -Command "try { (Invoke-RestMethod '%URL%/api/health' -TimeoutSec 2).mode } catch { }" 2^>nul') do set "RUNMODE=%%M"
if not defined RUNMODE goto :check_port
set "RUNNAME=Mo phong"
if /i "%RUNMODE%"=="hardware" set "RUNNAME=Phan cung"
echo.
echo   PBL4 dang chay san o che do: %RUNNAME%
echo   ------------------------------------------
echo   1. Mo trinh duyet, giu nguyen che do     [Enter = 1]
echo   2. Tat roi chon lai Mo phong / Phan cung
echo   3. Tat han
echo.
set "ACTION=1"
set /p "ACTION=Chon 1, 2 hoac 3: "
if "%ACTION%"=="2" goto :stop_old
if "%ACTION%"=="3" goto :stop_old
start "" "%URL%"
exit /b 0

:stop_old
echo Dang tat PBL4...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }; for ($i = 0; $i -lt 10; $i++) { if (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) { exit 0 }; Start-Sleep -Milliseconds 500 }; exit 1" >nul 2>&1
if not %errorlevel%==0 (
  echo [LOI] Chua tat duoc PBL4. Hay dong cua so PBL4 cu roi chay lai file nay.
  pause
  exit /b 1
)
echo Da tat. Du lieu da luu van con.
if "%ACTION%"=="3" (
  pause
  exit /b 0
)

:check_port
rem --- Cong 8000 bi chuong trinh khac chiem --------------------------------
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }" >nul 2>&1
if not %errorlevel%==0 (
  echo [LOI] Cong 8000 dang bi mot chuong trinh khac dung.
  echo       Tat chuong trinh do ^(hoac cua so PBL4 cu^) roi chay lai.
  pause
  exit /b 1
)

rem --- Cai dat lan dau (chi khi chua co) -----------------------------------
if not exist "%PY%" (
  echo Lan dau chay: dang tao moi truong Python ^(can Internet^)...
  py -3 -m venv .venv || python -m venv .venv
  if not exist "%PY%" (
    echo [LOI] Khong tao duoc .venv. Hay cai Python 3.12 tro len tu python.org
    echo       ^(nho tick "Add Python to PATH"^) roi chay lai file nay.
    pause
    exit /b 1
  )
  "%PY%" -m pip install -r backend\requirements.lock || goto :fail
)
if not exist "frontend\node_modules" (
  echo Dang cai thu vien giao dien ^(can Internet^)...
  call npm --prefix frontend ci || goto :fail
)
if not exist "frontend\dist\index.html" (
  echo Dang dung giao dien web...
  call npm --prefix frontend run build || goto :fail
)

rem --- Chon che do ----------------------------------------------------------
echo.
echo   PBL4 - Goi phuc vu tai ban
echo   --------------------------
echo   1. Mo phong  ^(khong can phan cung^)      [Enter = 1]
echo   2. Phan cung ^(gateway that qua cong COM^)
echo.
set "CHOICE=1"
set /p "CHOICE=Chon 1 hoac 2: "
set "MODE=simulation"
if not "%CHOICE%"=="2" goto :start_server
set "MODE=hardware"
set "PBL_SERIAL_PORT=COM8"
set /p "PBL_SERIAL_PORT=Cong COM cua gateway, vi du COM8 hoac 8 [Enter = COM8]: "
set "PBL_SERIAL_PORT=%PBL_SERIAL_PORT: =%"
rem Chi go so (vd 12) thi tu them chu COM
echo(%PBL_SERIAL_PORT%|findstr /r "^[0-9][0-9]*$" >nul
if %errorlevel%==0 set "PBL_SERIAL_PORT=COM%PBL_SERIAL_PORT%"

:start_server
rem --- Mo trinh duyet khi server san sang, roi chay server -------------------
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for ($i = 0; $i -lt 60; $i++) { try { Invoke-RestMethod '%URL%/api/health' -TimeoutSec 1 | Out-Null; Start-Process '%URL%'; break } catch { Start-Sleep -Seconds 1 } }"
echo.
echo   Quan ly:     %URL%
echo   Nhan vien:   %URL%/staff
if "%MODE%"=="hardware" echo   Gateway:     %PBL_SERIAL_PORT%
echo   Dung:        dong cua so nay hoac bam Ctrl+C
echo.
"%PY%" tools\demo.py --mode %MODE%
echo.
echo He thong da dung.
pause
exit /b 0

:fail
echo.
echo [LOI] Cai dat that bai. Kiem tra ket noi Internet roi chay lai.
pause
exit /b 1
