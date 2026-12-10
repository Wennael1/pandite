@echo off
rem PANDITE : double-cliquez sur ce fichier pour lancer l'outil.
rem 1er lancement : installe l'environnement Python (quelques minutes), puis ouvre le navigateur.
chcp 65001 >nul
cd /d "%~dp0"
set PORT=8765

if exist ".venv\Scripts\python.exe" goto lancer

echo === Premier lancement : installation (quelques minutes) ===
py -V:3.14 -m venv .venv 2>nul || py -3 -m venv .venv
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Python est introuvable. Installez Python 3.14 depuis https://www.python.org/downloads/
  echo puis relancez ce fichier.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo L'installation des dependances a echoue : voir le message ci-dessus.
  rmdir /s /q .venv
  pause
  exit /b 1
)
rem navigateur invisible utilise pour lire les avis Google Maps publics (facultatif)
".venv\Scripts\python.exe" -m playwright install chromium

:lancer
".venv\Scripts\python.exe" -c "from cryptography.fernet import Fernet" >nul 2>nul
if errorlevel 1 (
  echo === Mise a jour des dependances ===
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo La mise a jour des dependances a echoue.
    pause
    exit /b 1
  )
)
echo.
echo === PANDITE : http://127.0.0.1:%PORT% ===
echo Le navigateur va s'ouvrir. Laissez cette fenetre ouverte ; fermez-la (ou Ctrl+C) pour arreter.
echo.
rem ouvre le navigateur 3 s plus tard, le temps que le serveur demarre
start "" cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:%PORT%"
".venv\Scripts\python.exe" -m app.server --host 127.0.0.1 --port %PORT%
echo.
echo Le serveur s'est arrete.
pause
