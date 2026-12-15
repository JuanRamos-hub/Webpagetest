@echo off
setlocal
cd /d "%~dp0"
set "motor=.venv\Scripts\python.exe"
if not exist "%motor%" (
 echo Falta el entorno Python. Consulta la guia de uso.
 pause
 exit /b 1
)
"%motor%" servidor.py
if errorlevel 1 pause
