@echo off
title Instrutor de LoL
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python instrutor.py) else (py -3 instrutor.py)
pause
