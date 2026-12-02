@echo off
rem PolyStrata for Windows: the first run installs everything and starts the model; later runs just start it.
rem Needs only an NVIDIA or AMD graphics driver. Python is installed for your user account if it is missing (no admin needed).
setlocal
rem Python reads and writes text as UTF-8, not in the Windows code page (cp1251, cp866, ...): a folder or user name with Cyrillic or other letters stays intact (#3202).
set "PYTHONUTF8=1"
title PolyStrata
cd /d "%~dp0"
rem the Terminal's sources and everything setup writes live in terminal\ (0.2.16 layout); an older clone's .venv moves there once
if exist "terminal\setup.py" (
  if not exist "terminal\.venv" if exist ".venv\Scripts\python.exe" move ".venv" "terminal\.venv" >nul
  cd /d "%~dp0terminal"
)
rem A bundled Python runtime (the python\ folder of the terminal archive) is used when it is there: nothing to find,
rem install or download. (START-HERE.bat --setup, --update)
if exist "python\python.exe" goto bundled
if exist ".venv\Scripts\python.exe" goto run

rem uv makes .venv with its own Python: no Python install, no python3-venv package. An offline
rem PC (or STRATA_NO_UV=1) falls back to the interpreter search and Python's own venv below.
set "UV="
if not defined STRATA_NO_UV call :finduv
if defined UV (
  echo Creating the private Python environment in .venv with uv ...
  %UV% venv --managed-python --python 3.12 .venv
  if exist ".venv\Scripts\python.exe" goto run
  echo  uv could not create the Python environment. Falling back to an installed Python ...
)

call :findpy
if defined PY goto venv
echo.
echo  Python 3.10 or newer is not installed. Installing Python 3.12 for your user account ...
where winget >nul 2>nul
if errorlevel 1 goto pyorg
winget install -e --id Python.Python.3.12 --scope user --silent --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity
call :findpy
if defined PY goto venv
:pyorg
echo  Downloading the Python installer from python.org ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe -OutFile \"$env:TEMP\strata-python-setup.exe\""
if exist "%TEMP%\strata-python-setup.exe" "%TEMP%\strata-python-setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0
call :findpy
if defined PY goto venv
echo.
echo  Python could not be installed automatically.
echo  Install 64-bit Python 3.12 from https://www.python.org/downloads/ ("Add python.exe to PATH"),
echo  then double-click START-HERE.bat again.
pause
exit /b 1

:venv
rem a private environment inside this folder, so nothing is installed into the system Python
%PY% -m venv .venv
if exist ".venv\Scripts\python.exe" goto run
echo  Could not create the Python environment in .venv
pause
exit /b 1

:finduv
rem uv on PATH first; then the pinned release downloaded into .uv and checked against its
rem SHA-256 (the uv project's sha256.sum, the pins uv_bootstrap.py keeps too). Nothing is
rem downloaded on ARM64: the pinned archive is an x64 build, like the Python installer below.
set "UV="
where uv >nul 2>nul
if not errorlevel 1 (set "UV=uv") & goto :eof
if exist ".uv\uv.exe" (set "UV=.uv\uv.exe") & goto :eof
mkdir ".uv" 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$b = if ($env:STRATA_UV_BASE) { $env:STRATA_UV_BASE.TrimEnd('/') } else { 'https://github.com/astral-sh/uv/releases/download/0.13.10' }; [Net.ServicePointManager]::SecurityProtocol='Tls12'; $z = \"$env:TEMP\strata-uv.zip\"; Invoke-WebRequest -UseBasicParsing \"$b/uv-x86_64-pc-windows-msvc.zip\" -OutFile $z; if ((Get-FileHash $z -Algorithm SHA256).Hash.ToLower() -ne '297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683') { exit 1 }; Expand-Archive -Force $z \"$env:TEMP\strata-uv\"; Copy-Item \"$env:TEMP\strata-uv\uv.exe\" .uv\uv.exe"
if exist ".uv\uv.exe" set "UV=.uv\uv.exe"
goto :eof

:bundled
set "PYTHONNOUSERSITE=1"
set "PYTHONHOME="
set "PYTHONPATH="
rem one block, read before it runs: setup.py --update pulls the newest code, which can change this very file
(
  "python\python.exe" setup.py %*
  if errorlevel 1 pause
  exit /b
)

:run
rem one block, read before it runs: setup.py --update pulls the newest code, which can change this very file
(
  ".venv\Scripts\python.exe" setup.py %*
  if errorlevel 1 pause
  exit /b
)

:findpy
rem the py launcher first, then python on PATH (not the Microsoft Store stub), then the usual per-user folders
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3" & goto :eof
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if not errorlevel 1 set "PY=python" & goto :eof
for %%V in (313 312 311 310) do if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"" & goto :eof
goto :eof
