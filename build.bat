@echo off
echo ============================================================
echo  ExeCon - Gerando executavel...
echo ============================================================

REM Verifica se o PyInstaller esta instalado
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [ERRO] PyInstaller nao encontrado. Execute: pip install pyinstaller
    pause
    exit /b 1
)

REM Remove builds anteriores
if exist dist\ExeCon.exe (
    echo Removendo build anterior...
    del /f dist\ExeCon.exe
)
if exist build (
    rmdir /s /q build
)
if exist ExeCon.spec (
    del /f ExeCon.spec
)

echo Compilando...
python -m PyInstaller ^
    --onefile ^
    --windowed ^
    --name="ExeCon" ^
    --collect-data="customtkinter" ^
    --hidden-import="psycopg2" ^
    --hidden-import="pyodbc" ^
    --hidden-import="connectors" ^
    --hidden-import="connectors.postgres" ^
    --hidden-import="connectors.sqlserver" ^
    --hidden-import="keyring.backends.Windows" ^
    --hidden-import="keyring.backends.SecretService" ^
    --hidden-import="keyring.util.escape" ^
    --hidden-import="cryptography" ^
    --hidden-import="platformdirs" ^
    src/main.py

if errorlevel 1 (
    echo.
    echo [ERRO] Build falhou. Verifique os erros acima.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Build concluido com sucesso!
echo  Executavel: dist\ExeCon.exe
echo.
echo  O executavel e autonomo - nenhum arquivo adicional necessario.
echo  Configuracoes e perfis sao gerenciados dentro do proprio app
echo  e salvos em: %LOCALAPPDATA%\ExeCon\ExeCon\
echo ============================================================
pause
