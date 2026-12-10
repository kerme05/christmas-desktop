@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" -m src.main %*
    exit /b 0
)

for /f "delims=" %%P in ('where pythonw 2^>nul') do (
    set "PY_CONSOLE=%%~dpPpython.exe"
    if exist "!PY_CONSOLE!" (
        "!PY_CONSOLE!" -c "import PyQt6, win32gui" >nul 2>&1
        if !ERRORLEVEL!==0 (
            start "" "%%P" -m src.main %*
            exit /b 0
        )
    )
)

where pyw >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" pyw -m src.main %*
    exit /b 0
)

start "" python -m src.main %*
