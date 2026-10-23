"""Abre el año ficticio en una carpeta independiente del negocio."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from zyra.app import main

if __name__ == "__main__":
    raise SystemExit(main(["--demo-anio", *sys.argv[1:]]))
