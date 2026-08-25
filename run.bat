@echo off
rem Arranca la compañera de accesibilidad de Loopcloud.
cd /d "%~dp0"
python -m loopcompanion %*
