@echo off
rem Double-click me to open the label designer.
title Zany Label Print
echo Starting Zany Label Print (the first start takes a minute or two)...
call "%~dp0zany.bat" app %*
if errorlevel 1 pause
