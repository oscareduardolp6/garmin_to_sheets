<#
.SYNOPSIS
    Descarga los entrenamientos de fuerza de Garmin Connect y los registra en Google Sheets.

.DESCRIPTION
    Envoltorio de garmin_a_sheets.py para no tener que abrir una terminal ni moverse
    a la carpeta del proyecto. Se puede ejecutar directamente o desde Raycast
    (ver raycast-scripts/sincronizar-ejercicios-garmin.ps1).

.PARAMETER FechaInicio
    Fecha opcional en formato YYYY-MM-DD desde la cual importar actividades.
    Si se omite, continua desde la ultima fecha registrada en la hoja.

.EXAMPLE
    .\Registrar-Ejercicios.ps1
    Importa desde la ultima fecha que ya esta en Google Sheets.

.EXAMPLE
    .\Registrar-Ejercicios.ps1 -FechaInicio 2026-01-01
    Importa todas las actividades desde el 1 de enero de 2026.
#>
param(
    [string]$FechaInicio
)

$ErrorActionPreference = "Stop"

# La carpeta de este script es la raiz del proyecto: ahi viven .env y google_creds.json,
# que garmin_a_sheets.py lee con rutas relativas al directorio actual.
$projectDir = $PSScriptRoot
Set-Location -LiteralPath $projectDir

# Que Python emita UTF-8 para que Raycast muestre bien acentos y emojis del log.
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

# Usar el entorno virtual del proyecto si existe; si no, el Python del PATH.
$venvPython = Join-Path $projectDir ".venv\Scripts\python.exe"
$python = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { "python" }

$pyArgs = @(Join-Path $projectDir "garmin_a_sheets.py")
if (-not [string]::IsNullOrWhiteSpace($FechaInicio)) {
    $pyArgs += $FechaInicio.Trim()
}

& $python @pyArgs
exit $LASTEXITCODE
