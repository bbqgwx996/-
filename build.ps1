$ErrorActionPreference = "Stop"
python -m pip install --disable-pip-version-check pyinstaller
python -m unittest discover -s tests -v
python -m PyInstaller --noconfirm --clean --onefile --windowed --hidden-import sync_service --name "桌面待办便签" src\sticky_todo.py
Write-Host "Build complete: dist\桌面待办便签.exe"
