# One-command reproduction of Stages 1-6 on Windows (PowerShell):
#
#   $env:AIRPORTDB_PASSWORD = "<password of the read-only sql_reader user>"
#   .\reproduce.ps1
#
# Needs: Python 3.12, an NVIDIA GPU with >= 6 GB VRAM, the airportdb sample database on localhost:3306.
# Total time on an RTX 3050 Laptop (6 GB): roughly 2.5-3 hours, most of it training.
# Every step logs to logs/. Re-running overwrites data/processed, eval/ and the adapter in models/.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not $env:AIRPORTDB_PASSWORD) { throw "Set AIRPORTDB_PASSWORD first (read-only sql_reader user)." }
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force logs | Out-Null
$ts = Get-Date -Format "yyyyMMdd_HHmmss"

function Invoke-Step($name, $argsList) {
    Write-Host "==> $name"
    & .\.venv\Scripts\python.exe @argsList *>> "logs\reproduce_$ts.log"
    if ($LASTEXITCODE -ne 0) { throw "$name failed (exit $LASTEXITCODE); see logs\reproduce_$ts.log" }
}

if (-not (Test-Path .venv)) {
    Write-Host "==> creating .venv (Python 3.12) and installing pinned requirements"
    py -3.12 -m venv .venv
    & .\.venv\Scripts\python.exe -m pip install --upgrade pip
    & .\.venv\Scripts\python.exe -m pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cu128
}

Invoke-Step "download base model"         @("scripts\00_download_model.py")
Invoke-Step "stage 1: extract schema"     @("scripts\01_extract_schema.py")
Invoke-Step "stage 2: generate pairs"     @("scripts\02_generate_pairs.py")
Invoke-Step "stage 3: split by family"    @("scripts\03_split.py")
$env:HF_HUB_OFFLINE = "1"
Invoke-Step "stage 4: train (QLoRA)"      @("scripts\04_train.py", "--config", "configs\train_1b.json")
Invoke-Step "stage 5: evaluate base"      @("scripts\05_evaluate.py", "--name", "base")
Invoke-Step "stage 5: evaluate finetuned" @("scripts\05_evaluate.py", "--name", "finetuned", "--adapter", "models/llama32-1b-airportdb-lora")
Invoke-Step "stage 6: build eval report"  @("scripts\06_make_report.py")
Write-Host "Done. See reports\EVAL_REPORT.md; browse runs with: .\.venv\Scripts\mlflow ui --backend-store-uri .\mlruns"
