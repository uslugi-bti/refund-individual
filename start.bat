@echo off
chcp 65001 >nul
title Telegram Bot

cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo [*] Создаю виртуальное окружение...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [*] Устанавливаю зависимости...
pip install -r requirements.txt --quiet

echo [*] Устанавливаю Playwright Chromium...
playwright install chromium --with-deps

echo.
echo ========================================
echo   Бот запущен. Не закрывайте это окно.
echo   Для остановки нажмите Ctrl+C
echo ========================================
echo.

python main.py

pause
