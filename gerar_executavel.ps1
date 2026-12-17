# Gera dist\TuduDisparador.exe. Rodar dentro da pasta do projeto.
if (-not (Test-Path .venv)) { py -3 -m venv .venv }
.venv\Scripts\python -m pip install -q -r requirements.txt
.venv\Scripts\python testes.py
if ($LASTEXITCODE -ne 0) { exit 1 }
.venv\Scripts\python -m PyInstaller --noconfirm --clean --onefile --windowed --name TuduDisparador `
  --add-data "$PSScriptRoot/assets/logo.png;assets" --collect-all customtkinter --collect-all selenium `
  --specpath build app.py
