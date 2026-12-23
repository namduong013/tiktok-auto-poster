@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === 1. Dong bo cac thu muc ngay (23dec, 24dec...) tu thu muc OnVisa Marketing vao media/ ===
python scripts\sync_media.py
if errorlevel 1 (
    echo [LOI] Dong bo anh that bai.
    pause
    exit /b 1
)

echo.
echo === 2. Kiem tra va day anh moi len GitHub ===
git rev-parse --is-inside-work-tree >nul 2>&1
if errorlevel 1 (
    echo Repo chua ket noi remote GitHub. Hay chay cac lenh git remote add trong README.md lan dau tien!
    pause
    exit /b 0
)

git pull --rebase --autostash
git add media/
git diff --cached --quiet
if errorlevel 1 (
    git commit -m "content: sync new daily photo folders"
    git push
    echo [OK] Da cap nhat va day cac thu muc anh moi len GitHub thanh cong!
) else (
    echo [OK] Khong co thu muc anh moi nao can day len GitHub.
)
pause
