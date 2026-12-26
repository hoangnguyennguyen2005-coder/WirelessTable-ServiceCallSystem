@echo off
REM PBL4 - chay tu dong bang chung du lieu UT-10, UT-11, UT-12 (nhap dup chuot de chay)
chcp 65001 >nul
cd /d "%~dp0..\.."
if not exist "backend\app" (
  echo [LOI] Dat file nay trong thu muc evidence\cong-cu cua du an PBL4.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo [LOI] Khong thay .venv\Scripts\python.exe trong %CD%
  pause
  exit /b 1
)
set PY=.venv\Scripts\python.exe
echo === Thu muc du an: %CD%
git rev-parse --abbrev-ref HEAD 2>nul
"%PY%" -c "import fastapi, pydantic, httpx" 2>nul || (
  echo === Cai thu vien con thieu...
  "%PY%" -m pip install -r backend\requirements.lock || (pause & exit /b 1)
)
echo === Dang chay UT-10, UT-11, UT-12 ...
"%PY%" evidence\cong-cu\bang_chung_du_lieu.py %* > evidence\cong-cu\lan-chay-gan-nhat.txt 2>&1
set RC=%ERRORLEVEL%
REM In 6 dong tong ket cuoi
powershell -NoProfile -Command "Get-Content -Encoding UTF8 evidence\cong-cu\lan-chay-gan-nhat.txt -Tail 6"
if %RC%==0 (echo === KET QUA: PASS ca 3 UT) else (echo === CO LOI: xem evidence\cong-cu\lan-chay-gan-nhat.txt)
for /f "delims=" %%d in ('dir /b /ad /o-n "evidence\UT-10\du-lieu" 2^>nul') do (start "" "evidence\UT-10\du-lieu\%%d" & goto :ut11)
:ut11
for /f "delims=" %%d in ('dir /b /ad /o-n "evidence\UT-11\du-lieu" 2^>nul') do (start "" "evidence\UT-11\du-lieu\%%d" & goto :ut12)
:ut12
for /f "delims=" %%d in ('dir /b /ad /o-n "evidence\UT-12\du-lieu" 2^>nul') do (start "" "evidence\UT-12\du-lieu\%%d" & goto :xong)
:xong
pause
exit /b %RC%
