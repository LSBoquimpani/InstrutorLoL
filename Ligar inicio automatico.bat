@echo off
cd /d "%~dp0"
set "ALVO=%~dp0Iniciar.bat"
set "PASTA=%~dp0."
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Instrutor de LoL.lnk');$s.TargetPath=$env:ALVO;$s.WorkingDirectory=$env:PASTA;$s.WindowStyle=7;$s.Save()"
if errorlevel 1 (echo Nao deu certo.) else (echo Pronto. O instrutor vai abrir minimizado quando o Windows iniciar.)
pause
