@echo off
chcp 65001 > nul
cd /d "%~dp0"
title MegaTraducteur Covers Lab

echo.
echo   MegaTraducteur Covers Lab - covers FR pour P5R, P4G, P3R, P3P et P5T
echo   ---------------------------------------------------------------------
echo.

rem 1. Trouver Python (sinon l'installer automatiquement)
set "PYEXE="
set "PYARG="
py -3 --version > nul 2> nul && (set "PYEXE=py" & set "PYARG=-3")
if not defined PYEXE python --version > nul 2> nul && set "PYEXE=python"
if not defined PYEXE (
    echo   Python n'est pas installe : installation automatique, patiente un peu...
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PYEXE (
    echo.
    echo   Impossible d'installer Python automatiquement.
    echo   Installe-le depuis https://www.python.org/downloads/ puis relance ce fichier.
    pause
    exit /b 1
)

:launch
rem 2. Dependances Python (rapide si deja installees)
echo   Verification des dependances...
if not exist data mkdir data
"%PYEXE%" %PYARG% -m pip install -q --disable-pip-version-check --no-warn-script-location -r requirements.txt > data\pip.log 2>&1
if errorlevel 1 (
    type data\pip.log
    echo   L'installation des dependances a echoue. Verifie ta connexion internet puis relance.
    pause
    exit /b 1
)

rem 3. Outils (VGAudio, vgmstream, SDK .NET) : telecharges au premier lancement
"%PYEXE%" %PYARG% server\install_tools.py
if errorlevel 1 (
    echo   Le telechargement des outils a echoue. Verifie ta connexion internet puis relance.
    pause
    exit /b 1
)

rem 4. Lancement (le navigateur s'ouvre tout seul)
echo   Laisse cette fenetre ouverte, ferme-la pour arreter l'outil.
"%PYEXE%" %PYARG% server\app.py
rem Code 42 = mise a jour installee : on relance sans rouvrir le navigateur
if errorlevel 42 if not errorlevel 43 (
    echo.
    echo   Mise a jour installee, redemarrage...
    set "COVERS_NO_BROWSER=1"
    goto launch
)
pause
