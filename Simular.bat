@echo off
title Instrutor de LoL - simulacao
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python instrutor.py --simular) else (py -3 instrutor.py --simular)
pause
