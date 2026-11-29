@echo off
rem Rebuilds Replay360.exe and the installer. Run from this folder after changing the app.
rem Needs: Python 3.12 + pyinstaller, FFmpeg (winget install Gyan.FFmpeg), Inno Setup 6.
setlocal
cd /d "%~dp0"

python make_icon.py || goto :fail
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Replay360 ^
  --icon replay360.ico --add-data "replay360.ico;." --paths .. ^
  --distpath dist --workpath work --specpath . ..\Replay360.pyw || goto :fail

rem copy ffmpeg.exe + its license next to the installer script
if not exist ffmpeg mkdir ffmpeg
rem prefer the real WinGet package folder (it has the LICENSE); PATH may only hold a link
for /f "delims=" %%F in ('dir /s /b "%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg.exe" 2^>nul') do set "FF=%%F"
if not defined FF for /f "delims=" %%F in ('where ffmpeg 2^>nul') do set "FF=%%F"
if not defined FF (echo FFmpeg not found & goto :fail)
copy /y "%FF%" ffmpeg\ffmpeg.exe >nul || goto :fail
for %%D in ("%FF%\..\..") do copy /y "%%~fD\LICENSE" ffmpeg\LICENSE >nul

set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
"%ISCC%" /Q Replay360.iss || goto :fail
echo.
echo Done: %~dp0installer
exit /b 0

:fail
echo BUILD FAILED
exit /b 1
