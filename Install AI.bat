@echo off
cd /d "%~dp0"
title Movie Light Sync - Install AI
echo ============================================================
echo  Installing the AI brain for Movie Light Sync (one time)
echo  Download: about 3 GB in total. This can take 5-15 minutes.
echo ============================================================
echo.
python --version
if errorlevel 1 goto nopython
echo.
echo [1/2] Installing the AI libraries: PyTorch and Transformers...
python -m pip install --upgrade torch transformers pillow
if errorlevel 1 goto failed
echo.
echo [2/2] Downloading the AI models...
python movie_lights.py --download-models
if errorlevel 1 goto failed
echo.
echo All done! Start the lights with "Start Movie Lights.bat".
echo.
pause
exit /b 0

:nopython
echo Python was not found. Install it from python.org first.
:failed
echo.
echo Something went wrong. Take a screenshot of this window and send it to Claude.
pause
exit /b 1
