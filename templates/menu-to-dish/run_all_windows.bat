@echo off
cd /d "%~dp0"
python make_videos.py
if errorlevel 1 echo Render failed. Check Python and FFmpeg on PATH.
pause
