@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Run python install.py in this folder first.
    popd
    pause
    exit /b 1
)
echo Open http://127.0.0.1:8080 in your browser. Press Ctrl+C to stop.
".venv\Scripts\python.exe" main.py --demo
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
