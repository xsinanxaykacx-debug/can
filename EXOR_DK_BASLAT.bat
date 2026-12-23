@echo off
title EXOR DK - Canli Oran ve Dakika Arsivi
cd /d "%~dp0"

echo ==========================================
echo       EXOR DK CANLI VERI SISTEMI
echo ==========================================
echo.

if not exist "%~dp0exor_dk_server.py" (
    echo HATA: exor_dk_server.py bulunamadi.
    pause
    exit /b 1
)

if not exist "C:\Python314\python.exe" (
    echo HATA: Python 3.14 bulunamadi.
    pause
    exit /b 1
)

echo Sunucu baslatiliyor...
start "EXOR DK SERVER" cmd /k ""C:\Python314\python.exe" "%~dp0exor_dk_server.py""

echo Sunucunun acilmasi bekleniyor...
timeout /t 5 /nobreak >nul

echo Tarayici aciliyor...
start "" "http://127.0.0.1:8766"

echo.
echo EXOR DK baslatildi.
echo Veri toplamayi baslatmak icin arayuzde BASLAT'a tikla.
exit /b 0