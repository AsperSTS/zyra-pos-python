"""Migración de datos desde otros sistemas hacia Zyra.

Diseño en dos fases, a propósito:

1. **Extraer** (`zyra-migrate extract`): lee la base de origen y la vuelca a un
   archivo *staging* neutral (SQLite). Requiere el motor de la base original.
2. **Cargar** (`zyra-migrate load`): lee el staging y escribe en Zyra. No
   necesita nada del sistema original.

Separarlas importa porque la base de Eleventa es Firebird ODS 11 y sólo la
puede abrir un motor Firebird 2.5. Esa parte corre una vez, donde se pueda
(la PC del cliente, o Docker); el resto del trabajo se hace sin esa
dependencia y se puede repetir hasta que el mapeo quede bien.
"""

from zyra.migration.staging import StagingDB

__all__ = ["StagingDB"]
