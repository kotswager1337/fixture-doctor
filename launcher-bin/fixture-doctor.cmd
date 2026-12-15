@echo off
setlocal
set "PYTHONPATH=%~dp0..\src"
py -3.12 -m "fixture_doctor.cli" %*
