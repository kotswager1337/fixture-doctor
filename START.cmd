@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PYTHONPATH=%~dp0src"
if /i "%~1"=="--check" (
  py -3.12 -m "fixture_doctor.cli" --version
  exit /b
)
if not "%~1"=="" (
  py -3.12 -m "fixture_doctor.cli" %*
  exit /b
)
py -3.12 -m "fixture_doctor.cli" --guide
if errorlevel 1 goto failed
echo.
echo Enter one of the commands above. Type exit to close this terminal.
set "PATH=%~dp0launcher-bin;%PATH%"
cmd.exe /d /k
exit /b
:failed
echo Could not start fixture-doctor. See README.md for requirements.
pause
exit /b 1
