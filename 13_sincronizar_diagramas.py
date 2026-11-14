from __future__ import annotations
import sqlite3
from pathlib import Path

DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
DIAGRAMAS_DIR = Path("resultados_epc/diagramas")

def conectar():
    if not DB_PATH.exists():
        print(f"[ERROR] No existe {DB_PATH}")
        return None
    return sqlite3.connect(DB_PATH)

def obtener_existentes(conn):
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT codigo_vehiculo, codigo_subgrupo FROM catalogo_partes")
    return {(row[0], row[1]) for row in cur.fetchall()}

def extraer_codigo_subgrupo(nombre_archivo):
    """Extrae el código de subgrupo del nombre del archivo.
       Ejemplo: '1SB2208710101.svg' -> '1SB2208710101'
    """
    base = Path(nombre_archivo).stem
    # Si tiene guión bajo, tomar la primera parte
    if '_' in base:
        return base.split('_')[0]
    return base

def sincronizar():
    conn = conectar()
    if conn is None:
        return
    existentes = obtener_existentes(conn)
    nuevos = []
    total_archivos = 0

    if not DIAGRAMAS_DIR.exists():
        print(f"[WARNING] No existe la carpeta: {DIAGRAMAS_DIR}")
        return

    for carpeta_modelo in DIAGRAMAS_DIR.iterdir():
        if not carpeta_modelo.is_dir():
            continue
        codigo_vehiculo = carpeta_modelo.name
        for archivo in carpeta_modelo.glob("*.svg"):
            total_archivos += 1
            nombre = archivo.name
            codigo_subgrupo = extraer_codigo_subgrupo(nombre)
            if not codigo_subgrupo:
                continue
            if (codigo_vehiculo, codigo_subgrupo) in existentes:
                continue

            # Registro genérico para que el visor encuentre el diagrama
            nuevos.append((
                codigo_vehiculo,          # codigo_vehiculo
                "Diagramas",              # rama
                f"Diagrama {codigo_subgrupo}",  # subgrupo
                codigo_subgrupo,          # codigo_subgrupo
                codigo_subgrupo,          # codigo_parte (usamos el mismo para simplificar)
                nombre.replace('.svg', '')  # nombre_parte
            ))

    if nuevos:
        cur = conn.cursor()
        cur.executemany("""
            INSERT OR IGNORE INTO catalogo_partes
            (codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte)
            VALUES (?, ?, ?, ?, ?, ?)
        """, nuevos)
        conn.commit()
        print(f"✅ Se insertaron {len(nuevos)} registros en catalogo_partes.")
    else:
        print("✅ No se encontraron diagramas faltantes. Todo sincronizado.")

    print(f"Total archivos SVG procesados: {total_archivos}")
    conn.close()

if __name__ == "__main__":
    sincronizar()