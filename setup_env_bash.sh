#!/bin/bash
# Prepara el entorno de desarrollo de Zyra (macOS / Linux).
set -euo pipefail

ENV_NAME="zyra_312_dev"
PYTHON_VERSION="3.12"

if ! command -v conda >/dev/null 2>&1; then
    echo "conda no está en el PATH. Instala miniforge/miniconda primero." >&2
    exit 1
fi

if conda info --envs | grep -qE "^${ENV_NAME}[[:space:]]"; then
    echo "El entorno '$ENV_NAME' ya existe. Omitiendo la creación..."
else
    echo "Creando entorno '$ENV_NAME' con Python $PYTHON_VERSION..."
    conda create -n "$ENV_NAME" python="$PYTHON_VERSION" -y
fi

echo "Instalando Zyra en modo editable con todos los extras..."
# -e deja el código enlazado: editas src/zyra y el cambio se ve sin reinstalar.
conda run -n "$ENV_NAME" python -m pip install --upgrade pip
conda run -n "$ENV_NAME" python -m pip install -e ".[migration,build,dev]"

echo
echo "Listo. Para usarlo:"
echo "  conda activate $ENV_NAME"
echo "  zyra --demo            # abre la app con datos de ejemplo"
echo "  pytest                 # corre las pruebas"
echo "  zyra-migrate inspect \"migration db/PDVDATA.FDB\""
