@echo off
py -3.12 "%~dp0sakust.py" %*
exit /b %errorlevel%
