@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "$p=[Environment]::GetFolderPath('Startup')+'\Instrutor de LoL.lnk';if(Test-Path $p){Remove-Item $p}"
echo Pronto. O instrutor nao abre mais sozinho.
pause
