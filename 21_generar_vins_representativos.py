from __future__ import annotations
"""
FOTON EPC - Generar lista de VINs representativos (uno por modelo)
====================================================================
Los downloaders de árbol/diagramas/fotos trabajan por MODELO
(codigo_vehiculo), no por VIN individual - procesar los 7714 VINs de
DATA_MAESTRA sería redundante (la mayoría comparte modelo). Esto genera
un archivo con un solo VIN por cada codigo_vehiculo único, listo para
pasarle a 06_epc_scraper.py / 18_bajar_diagramas_modelo.py /
20_bajar_fotos_modelo.py con la sintaxis @archivo.

USO:
  python 21_generar_vins_representativos.py
"""

import sqlite3
from pathlib import Path

DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
SALIDA = Path("resultados_epc/vins_representativos_todos.txt")


def main():
    if not DB_PATH.exists():
        print(f"[ERROR] No existe {DB_PATH}. Corre 08_construir_data_maestra.py primero.")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")

    filas = conn.execute("""
        SELECT codigo_vehiculo, MIN(vin) AS vin_representativo, COUNT(*) AS n_vins
        FROM vehiculos_vin
        WHERE codigo_vehiculo != ''
        GROUP BY codigo_vehiculo
        ORDER BY codigo_vehiculo
    """).fetchall()

    conn.close()

    if not filas:
        print("[ERROR] No hay modelos en vehiculos_vin.")
        return

    vins = [f[1] for f in filas]
    SALIDA.write_text(",".join(vins), encoding="utf-8")

    print(f"[OK] {len(filas)} modelo(s) único(s) -> {len(vins)} VIN(s) representativo(s)")
    print(f"     Guardado en: {SALIDA}")
    print(f"\n  Ejemplos:")
    for codigo, vin, n in filas[:5]:
        print(f"    {codigo}  ({n} VIN registrados)  -> representativo: {vin}")

    print(f"\n  Úsalo así:")
    print(f"    python 06_epc_scraper.py @{SALIDA}")
    print(f"    python 18_bajar_diagramas_modelo.py @{SALIDA}")
    print(f"    python 20_bajar_fotos_modelo.py @{SALIDA}")


if __name__ == "__main__":
    main()