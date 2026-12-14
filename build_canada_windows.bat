@echo off
setlocal
cd /d "%~dp0"

py -m pip install -r requirements.canada-desktop.txt
if errorlevel 1 goto :error

py tools\build_canada_windows.py
if errorlevel 1 goto :error

echo Installer ready: release\Canada_Visa_Generator_Setup.exe
echo Portable archive ready: release\Canada_Visa_Generator_Portable.zip
pause
exit /b 0

:error
echo Build failed. Check the error above; Inno Setup 6 is required.
pause
exit /b 1
