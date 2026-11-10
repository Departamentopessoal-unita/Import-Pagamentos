@echo off
chcp 65001 > nul
title Importacao de Pagamentos ERP UAU - v2

echo ========================================================
echo        IMPORTACAO DE PAGAMENTOS - ERP UAU  (v2)
echo                 UNITA ENGENHARIA LTDA
echo ========================================================
echo.

cd /d "%~dp0"

python --version > nul 2>&1
if errorlevel 1 (
    echo Python nao encontrado. Instale o Python 3.10 ou superior, marcando "Add Python to PATH".
    pause
    exit /b 1
)

python -c "import socket,sys; s=socket.socket(); sys.exit(0 if s.connect_ex(('127.0.0.1', 8050))==0 else 1)"
if not errorlevel 1 (
    echo A porta 8050 ja esta em uso por outro programa.
    echo Feche a outra janela do sistema de importacao e execute este arquivo novamente.
    pause
    exit /b 1
)

echo Verificando dependencias Python...
python -c "import fastapi, uvicorn, openpyxl, multipart, pypdf, xlrd" > nul 2>&1
if errorlevel 1 (
    echo Instalando dependencias...
    python -m pip install -r requirements.txt
)

echo.
echo Sistema disponivel em: http://127.0.0.1:8050
echo Para encerrar, feche esta janela.
echo.

start "" cmd /c "ping -n 5 127.0.0.1 > nul & start http://127.0.0.1:8050"
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8050

pause
