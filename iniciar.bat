@echo off
setlocal EnableExtensions
title Emissor em Planilha

rem Instala o que faltar e inicia o Emissor em Planilha.
rem Na primeira vez (e sempre que o codigo for atualizado) gera a pagina e instala as
rem dependencias; nas demais vezes, so inicia. Deixe esta janela aberta enquanto usar.
rem O que acontece na preparacao fica em data\logs\iniciar.log (que tambem vai no arquivo
rem de diagnostico): quando o sistema abre sozinho, numa tarefa agendada sem janela, e la
rem que aparece o motivo de uma falha.
rem
rem Opcoes (descomente e ajuste):
rem   set EMISSOR_PORT=8000
rem   set EMISSOR_IPS_PERMITIDOS=192.168.0.0/24

if not defined EMISSOR_PORT set EMISSOR_PORT=8000
rem Liga o botao "Atualizar agora" e a atualizacao automatica na tela do sistema.
set EMISSOR_INSTALACAO=iniciar

rem pushd funciona tambem em unidade de rede (caminho UNC): ele cria uma letra de unidade
rem temporaria, que o popd desfaz. Por isso cada recomeco faz popd antes (sem ele, cada
rem atualizacao deixaria uma letra presa e o sistema abriria em Z:, depois Y:, X:...).
pushd "%~dp0" || (
    echo ERRO: nao foi possivel acessar a pasta "%~dp0"
    pause
    exit /b 1
)

set "REGISTRO=%CD%\data\logs\iniciar.log"
if defined EMISSOR_DATA_DIR set "REGISTRO=%EMISSOR_DATA_DIR%\logs\iniciar.log"
set TAMANHO=0
for %%A in ("%REGISTRO%") do (
    if not exist "%%~dpA" mkdir "%%~dpA" >nul 2>nul
    set "TAMANHO=%%~zA"
)
rem Comeca um registro novo quando passa de 1 MB.
if "%TAMANHO%"=="" set TAMANHO=0
if %TAMANHO% gtr 1048576 del "%REGISTRO%" >nul 2>nul
call :registrar "Iniciando em %CD%"

where uv >nul 2>nul || goto :sem_uv

rem Atualiza o sistema se o administrador pediu pela tela ou se a atualizacao automatica esta ligada
rem (a pasta data nao e alterada; antes, uma copia do banco vai para data\backups). Quando atualiza, este
rem arquivo pode ter mudado: por isso o teste e o recomeco ficam na mesma linha do comando.
pushd backend
uv run --locked --no-dev emissor-atualizar & if errorlevel 3 if not errorlevel 4 (popd & popd & "%~f0" & exit /b)
popd

rem Prepara a pagina e as dependencias. Uma falha (internet que ainda nao voltou, arquivo preso pelo
rem antivirus...) nao deixa o sistema parado esperando alguem ver a janela: tenta de novo sozinho.
set TENTATIVA=0
:preparar
set /a TENTATIVA+=1
set PAGINA=ok
call :preparar_pagina || set PAGINA=falhou
set DEPENDENCIAS=ok
call :preparar_dependencias || set DEPENDENCIAS=falhou
if "%PAGINA% %DEPENDENCIAS%"=="ok ok" goto :abrir

rem A pagina nova nao saiu, mas a anterior continua inteira: depois da segunda tentativa, abre com ela
rem (a pagina volta a ser gerada na proxima abertura). Melhor no ar com a tela de antes do que fora do ar.
if "%DEPENDENCIAS%"=="ok" if %TENTATIVA% geq 2 if exist "frontend\dist\index.html" (
    echo.
    echo AVISO: a pagina nova nao foi gerada; o sistema abre com a pagina anterior.
    echo Ela sera gerada de novo na proxima vez que o sistema for iniciado.
    call :registrar "Abrindo com a pagina anterior"
    goto :abrir
)

if %TENTATIVA% lss 3 (set ESPERA=30) else (set ESPERA=300)
echo.
echo Tentando de novo em %ESPERA% segundos. Para desistir, feche esta janela.
call :registrar "Tentativa %TENTATIVA% falhou (pagina: %PAGINA%, dependencias: %DEPENDENCIAS%); nova tentativa em %ESPERA% s"
powershell -NoProfile -Command "Start-Sleep -Seconds %ESPERA%"
goto :preparar

:abrir
echo.
echo  Emissor em Planilha
echo  -------------------
echo  Neste computador:        http://localhost:%EMISSOR_PORT%
echo  Nos outros computadores: http://%COMPUTERNAME%:%EMISSOR_PORT%
echo  Para encerrar, feche esta janela ou aperte Ctrl+C.
echo.
call :registrar "Abrindo o sistema na porta %EMISSOR_PORT%"

rem Saida 75 = o administrador pediu "Atualizar agora": recomeca para atualizar e abrir a versao nova.
pushd backend
uv run --locked --no-dev emissor & if errorlevel 75 if not errorlevel 76 (popd & popd & "%~f0" & exit /b)
call :registrar "Sistema encerrado (codigo %ERRORLEVEL%)"
popd

echo.
echo Emissor em Planilha foi encerrado.
popd
pause
exit /b 0

:preparar_pagina
rem A pagina precisa ser gerada se frontend\dist nao existe ou se algum arquivo do frontend
rem e mais novo que ela (codigo atualizado).
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$f='frontend'; $dist=Join-Path $f 'dist\index.html'; if (-not (Test-Path $dist)) { exit 1 };" ^
  "$t=(Get-Item $dist).LastWriteTimeUtc;" ^
  "$itens=@(Get-ChildItem -Recurse -File (Join-Path $f 'src'),(Join-Path $f 'public')) + @(Get-Item (Join-Path $f 'package-lock.json'),(Join-Path $f 'index.html'),(Join-Path $f 'vite.config.ts'));" ^
  "if ($itens | Where-Object { $_.LastWriteTimeUtc -gt $t }) { exit 1 }; exit 0"
if not errorlevel 1 exit /b 0

where npm >nul 2>nul || (
    echo O Node.js nao esta instalado. Ele e necessario para gerar a pagina do sistema.
    echo Instale a versao LTS de https://nodejs.org/ ^(ou: winget install OpenJS.NodeJS.LTS^)
    echo e abra esta janela de novo.
    call :registrar "Node.js nao encontrado"
    exit /b 1
)
setlocal
rem A saida do npm e do Vite vai para o registro, sem cores.
set NO_COLOR=1
echo Gerando a pagina (primeira execucao ou codigo atualizado; leva alguns minutos)...
call :registrar "Gerando a pagina"
pushd frontend
call npm ci --no-audit --no-fund >>"%REGISTRO%" 2>&1 || goto :pagina_falhou
rem A pagina nova e gerada a parte (dist-nova) e so toma o lugar da anterior quando fica pronta:
rem se a geracao falhar no meio, a anterior continua inteira.
if exist dist-nova rmdir /s /q dist-nova >nul 2>nul
call npm run build -- --outDir dist-nova >>"%REGISTRO%" 2>&1 || goto :pagina_falhou
if not exist dist-nova\index.html goto :pagina_falhou
if exist dist-anterior rmdir /s /q dist-anterior >nul 2>nul
if exist dist ren dist dist-anterior || goto :pagina_falhou
ren dist-nova dist || (ren dist-anterior dist >nul 2>nul & goto :pagina_falhou)
if exist dist-anterior rmdir /s /q dist-anterior >nul 2>nul
popd
call :registrar "Pagina gerada"
exit /b 0

:pagina_falhou
popd
call :mostrar_falha "a pagina do sistema nao foi gerada"
exit /b 1

:preparar_dependencias
echo Conferindo as dependencias do servidor...
pushd backend
uv sync --locked --no-dev >>"%REGISTRO%" 2>&1 || (
    popd
    call :mostrar_falha "as dependencias do servidor nao foram instaladas"
    exit /b 1
)
popd
exit /b 0

:mostrar_falha
echo.
echo FALHA: %~1. Ultimas linhas do registro (%REGISTRO%):
powershell -NoProfile -Command "Get-Content -LiteralPath $env:REGISTRO -Tail 20 -Encoding UTF8"
call :registrar "FALHA: %~1"
exit /b 0

:registrar
rem Uma linha com data e hora no registro; se nao der para gravar, segue sem ele.
2>nul >>"%REGISTRO%" echo %date% %time% %~1
exit /b 0

:sem_uv
echo O "uv" nao esta instalado. Ele instala o Python e as dependencias do servidor.
echo Instale com o comando abaixo (PowerShell) e abra esta janela de novo:
echo.
echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
echo.
echo Mais informacoes: https://docs.astral.sh/uv/getting-started/installation/
call :registrar "uv nao encontrado"
popd
pause
exit /b 1
