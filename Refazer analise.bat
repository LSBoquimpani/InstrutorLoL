@echo off
title Instrutor de LoL - refazer analise
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python instrutor.py --reanalisar) else (py -3 instrutor.py --reanalisar)
pause
