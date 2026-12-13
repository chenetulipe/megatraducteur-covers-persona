@echo off
chcp 65001 > nul
cd /d "%~dp0"
title MegaTraducteur Covers Lab

echo.
echo   MegaTraducteur Covers Lab - covers FR pour P5R, P4G, P3R, P3P et P5T
echo   ---------------------------------------------------------------------
echo.

rem 1. Python : celui fourni avec l'outil (dossier python\), sinon celui de l'ordinateur
set "PYEXE="
set "PYARG="
set "BUNDLED="
if exist "%~dp0python\python.exe" goto bundled
py -3 --version > nul 2> nul && (set "PYEXE=py" & set "PYARG=-3")
if not defined PYEXE python --version > nul 2> nul && set "PYEXE=python"
if not defined PYEXE goto nopython
goto launch

:bundled
set "PYEXE=%~dp0python\python.exe"
set "BUNDLED=1"
goto launch

:nopython
echo   Python est introuvable.
echo   Telecharge la version "Covers-Lab-...-windows.zip" sur la page Releases du projet
echo   (Python est deja inclus), ou installe Python 3.12 depuis https://www.python.org/downloads/
echo   puis relance ce fichier.
echo.
pause
exit /b 1

:launch
rem 2. Dependances Python (deja incluses dans la version "windows" des Releases)
if defined BUNDLED goto tools
echo   Verification des dependances...
if not exist data mkdir data
"%PYEXE%" %PYARG% -m pip install -q --disable-pip-version-check --no-warn-script-location -r requirements.txt > data\pip.log 2>&1
if errorlevel 1 (
    type data\pip.log
    echo   L'installation des dependances a echoue. Verifie ta connexion internet puis relance.
    pause
    exit /b 1
)

:tools
rem 3. Petits outils (VGAudio, vgmstream) : deja inclus dans les Releases, sinon telecharges ici.
rem    Le SDK .NET (~280 Mo) n'est telecharge que si tu ajoutes ou modifies une cover.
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
