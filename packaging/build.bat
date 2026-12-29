@echo off
rem Builds dist\ZanyLabelPrint.exe (the app) and dist\zany-label-print-cli.exe (MCP + command line).
setlocal
cd /d "%~dp0.."
call "%~dp0..\zany.bat" --version >nul || exit /b 1
set "ZLP_HOME=%USERPROFILE%\.zany-label-print"
set "UV_PYTHON_INSTALL_DIR=%ZLP_HOME%\python"
set "UV_PYTHON_BIN_DIR=%ZLP_HOME%\bin"
set "UV_PROJECT_ENVIRONMENT=%ZLP_HOME%\venv-build"
set "UV_CACHE_DIR=%ZLP_HOME%\cache"
set "UV=uv"
where uv >nul 2>&1 || set "UV=%ZLP_HOME%\uv\uv.exe"
set COMMON=--noconfirm --clean --onefile --paths src --collect-data zany_label_print --collect-data barcode --collect-submodules winrt --collect-submodules bleak --collect-submodules uvicorn --copy-metadata mcp --collect-submodules mcp.server --collect-submodules mcp.shared --distpath dist --workpath build\work --specpath build
"%UV%" run --no-dev --group build pyinstaller %COMMON% --windowed --name ZanyLabelPrint --collect-all webview packaging\gui_entry.py || exit /b 1
"%UV%" run --no-dev --group build pyinstaller %COMMON% --console --name zany-label-print-cli packaging\cli_entry.py || exit /b 1
echo Built:
dir /b dist\*.exe
