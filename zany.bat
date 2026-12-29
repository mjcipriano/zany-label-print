@echo off
rem Runs Zany Label Print with any arguments, e.g.  zany.bat app   or   zany.bat mcp
rem On first use it downloads the "uv" tool, which then fetches Python and the libraries.
rem Everything it downloads lives in %USERPROFILE%\.zany-label-print (not AppData, which
rem Windows redirects for apps such as Claude Desktop). Nothing is printed
rem to standard output here, because the MCP connector uses that channel.
setlocal
cd /d "%~dp0"
set "ZLP_HOME=%USERPROFILE%\.zany-label-print"
set "UV_PYTHON_INSTALL_DIR=%ZLP_HOME%\python"
set "UV_PYTHON_BIN_DIR=%ZLP_HOME%\bin"
set "UV_PROJECT_ENVIRONMENT=%ZLP_HOME%\venv"
set "UV_CACHE_DIR=%ZLP_HOME%\cache"
set "UV=uv"
where uv >nul 2>&1
if errorlevel 1 (
  set "UV=%ZLP_HOME%\uv\uv.exe"
  if not exist "%ZLP_HOME%\uv\uv.exe" (
    echo First run: downloading the uv tool... 1>&2
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; $d=Join-Path $env:USERPROFILE '.zany-label-print\uv'; New-Item -ItemType Directory -Force $d | Out-Null; $z=Join-Path $d 'uv.zip'; Invoke-WebRequest 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $z; Expand-Archive -Force $z $d; Remove-Item $z" 1>&2
    if errorlevel 1 (
      echo Could not download uv. Check your internet connection and try again. 1>&2
      exit /b 1
    )
  )
)
"%UV%" run --quiet --no-dev zany-label-print %*
