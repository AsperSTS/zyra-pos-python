# Prepara el entorno de desarrollo de Zyra (Windows).
$ErrorActionPreference = "Stop"

$ENV_NAME = "zyra_312_dev"
$PYTHON_VERSION = "3.12"

if (-not (Get-Command conda -ErrorAction SilentlyContinue)) {
    Write-Error "conda no está en el PATH. Instala miniforge/miniconda primero."
}

$envExists = conda info --envs | Select-String -Pattern "^\s*$ENV_NAME\s+"

if ($envExists) {
    Write-Host "El entorno '$ENV_NAME' ya existe. Omitiendo la creación..." -ForegroundColor Yellow
} else {
    Write-Host "Creando entorno '$ENV_NAME' con Python $PYTHON_VERSION..." -ForegroundColor Green
    conda create -n $ENV_NAME python=$PYTHON_VERSION -y
}

Write-Host "Instalando Zyra en modo editable con todos los extras..." -ForegroundColor Green
# -e deja el código enlazado: editas src\zyra y el cambio se ve sin reinstalar.
conda run -n $ENV_NAME python -m pip install --upgrade pip
conda run -n $ENV_NAME python -m pip install -e ".[migration,build,dev]"

Write-Host ""
Write-Host "Listo. Para usarlo:" -ForegroundColor Cyan
Write-Host "  conda activate $ENV_NAME"
Write-Host "  zyra --demo                        # abre la app con datos de ejemplo"
Write-Host "  pytest                             # corre las pruebas"
Write-Host "  python build\build_windows.py      # compila el .exe (sólo Windows)"
