$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venv = Join-Path $PSScriptRoot ".venv"
$python = Join-Path $venv "Scripts\python.exe"

# Se o ambiente existir, verifica se o pip está íntegro. Se estiver quebrado,
# recria apenas o ambiente virtual; os arquivos de leads em output não são tocados.
$recriar = $false
if (-not (Test-Path $python)) {
    $recriar = $true
} else {
    & $python -c "import pip" 2>$null
    if ($LASTEXITCODE -ne 0) { $recriar = $true }
}

if ($recriar) {
    Write-Host "Preparando ambiente Python limpo..." -ForegroundColor Cyan
    if (Test-Path $venv) {
        Remove-Item -Recurse -Force $venv
    }
    py -3 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível criar o ambiente Python. Verifique se o Python 3 está instalado." }
    $python = Join-Path $venv "Scripts\python.exe"
}

# Não atualiza o pip automaticamente: isso evita travar arquivos do pip no Windows.
Write-Host "Instalando dependências do projeto..." -ForegroundColor Cyan
& $python -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "A instalação falhou. Tentando reparar o pip..." -ForegroundColor Yellow
    & $python -m ensurepip --upgrade
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível reparar o pip do ambiente virtual." }
    & $python -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar dependências. Confira a conexão e tente novamente." }
}

Write-Host "Verificando navegador do Playwright..." -ForegroundColor Cyan
& $python -m playwright install chromium
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar Chromium do Playwright." }

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Arquivo .env criado. Para usar Places API, configure sua chave nele." -ForegroundColor Yellow
}

Write-Host "Abrindo painel ABMSOL..." -ForegroundColor Green
& $python -m streamlit run app.py
