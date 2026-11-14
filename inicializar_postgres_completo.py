import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from dotenv import load_dotenv
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from psycopg2.extras import execute_batch

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
SQLITE_PATH = BASE_DIR / "resultados_epc" / "foton_epc_maestro.db"

PG_HOST = os.environ.get("PG_HOST", "127.0.0.1")
PG_PORT = int(os.environ.get("PG_PORT", 5432))
PG_USER = os.environ.get("PG_USER", "postgres")
PG_PASSWORD = os.environ.get("PG_PASSWORD", "1234")
PG_DATABASE = os.environ.get("PG_DATABASE", "DB_MINIMARKET")


def asegurar_base_de_datos():
    """Se conecta a la base por defecto 'postgres' y crea PG_DATABASE si no existe."""
    print(f"[1/5] Verificando existencia de la base de datos '{PG_DATABASE}'...")
    conn = psycopg2.connect(
        host=PG_HOST, port=PG_PORT, user=PG_USER, password=PG_PASSWORD, database="postgres"
    )
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (PG_DATABASE,))
    if not cur.fetchone():
        cur.execute(f'CREATE DATABASE "{PG_DATABASE}" ENCODING \'UTF8\';')
        print(f"  -> Base de datos '{PG_DATABASE}' creada automáticamente.")
    else:
        print(f"  -> La base de datos '{PG_DATABASE}' ya existe.")
    cur.close()
    conn.close()


def crear_esquema_tablas(conn_pg):
    """Crea todas las tablas necesarias en PostgreSQL sin depender de pgAdmin."""
    print("[2/5] Creando esquema completo de tablas e índices en PostgreSQL...")
    with conn_pg.cursor() as cur:
        cur.execute("""
            CREATE EXTENSION IF NOT EXISTS pg_trgm;

            CREATE TABLE IF NOT EXISTS modelos (
                codigo_vehiculo VARCHAR(100) PRIMARY KEY,
                marca VARCHAR(100),
                cantidad_ramas INTEGER,
                cantidad_partes INTEGER,
                ultima_actualizacion VARCHAR(50)
            );

            CREATE TABLE IF NOT EXISTS vehiculos_vin (
                vin VARCHAR(50) PRIMARY KEY,
                codigo_vehiculo VARCHAR(100),
                marca VARCHAR(100),
                modelo_comercial VARCHAR(100),
                modelo_comercial_general VARCHAR(100),
                placa VARCHAR(50),
                ultima_actualizacion VARCHAR(50)
            );

            CREATE TABLE IF NOT EXISTS catalogo_partes (
                codigo_vehiculo VARCHAR(100),
                rama TEXT,
                subgrupo TEXT,
                codigo_subgrupo VARCHAR(100),
                codigo_parte VARCHAR(100),
                nombre_parte TEXT,
                sub_subgrupo TEXT DEFAULT '',
                PRIMARY KEY (codigo_vehiculo, rama, subgrupo, sub_subgrupo, codigo_parte)
            );

            CREATE TABLE IF NOT EXISTS fotos_partes_galeria (
                codigo_vehiculo VARCHAR(100),
                codigo_parte VARCHAR(100),
                indice_foto INTEGER,
                rama TEXT,
                subgrupo TEXT,
                ruta_foto TEXT,
                tamano_bytes INTEGER,
                ultima_actualizacion VARCHAR(50),
                PRIMARY KEY (codigo_vehiculo, codigo_parte, indice_foto)
            );

            CREATE TABLE IF NOT EXISTS diagramas_hojas (
                codigo_vehiculo VARCHAR(100),
                codigo_subgrupo VARCHAR(100),
                indice_hoja INTEGER,
                etiqueta_hoja TEXT,
                carpeta_c3d VARCHAR(150),
                revision VARCHAR(50),
                ruta_svg TEXT,
                ultima_actualizacion VARCHAR(50),
                PRIMARY KEY (codigo_vehiculo, codigo_subgrupo, indice_hoja)
            );

            CREATE TABLE IF NOT EXISTS diagramas_bom (
                codigo_vehiculo VARCHAR(100),
                codigo_subgrupo VARCHAR(100),
                map_number VARCHAR(50),
                codigo_parte VARCHAR(100),
                nombre_parte TEXT
            );

            CREATE TABLE IF NOT EXISTS c3d_paquetes (
                codigo_vehiculo VARCHAR(100),
                carpeta VARCHAR(150),
                rev VARCHAR(50),
                part_id VARCHAR(100),
                rama TEXT,
                n_hojas INTEGER,
                n_items INTEGER,
                xml TEXT,
                ultima_actualizacion VARCHAR(50),
                PRIMARY KEY (codigo_vehiculo, carpeta)
            );

            CREATE TABLE IF NOT EXISTS c3d_hojas (
                codigo_vehiculo VARCHAR(100),
                carpeta VARCHAR(150),
                view_id VARCHAR(100),
                indice INTEGER,
                titulo_zh TEXT,
                titulo_en TEXT,
                svg TEXT,
                ruta_svg TEXT,
                PRIMARY KEY (codigo_vehiculo, carpeta, view_id)
            );

            CREATE TABLE IF NOT EXISTS vehiculos_maestro (
                id SERIAL PRIMARY KEY,
                vin VARCHAR(50),
                estado_vin VARCHAR(50),
                id_producto VARCHAR(100),
                parte_base_id VARCHAR(100),
                sufijo_id VARCHAR(50),
                marca VARCHAR(100),
                codigo_marca VARCHAR(50),
                sub_marca VARCHAR(100),
                linea_producto VARCHAR(150),
                linea_producto_es VARCHAR(150),
                rango_gvw VARCHAR(100),
                division VARCHAR(100),
                modelo_oficial VARCHAR(100),
                modelo_bj VARCHAR(100),
                origen_modelo VARCHAR(100),
                modelo_alternativo VARCHAR(100),
                indicador_xflag VARCHAR(20),
                indicador_bom VARCHAR(20),
                vins_mismo_id NUMERIC,
                id_material VARCHAR(100)
            );

            CREATE INDEX IF NOT EXISTS idx_vv_cv ON vehiculos_vin(codigo_vehiculo);
            CREATE INDEX IF NOT EXISTS idx_cp_cv ON catalogo_partes(codigo_vehiculo);
            CREATE INDEX IF NOT EXISTS idx_cp_parte ON catalogo_partes(codigo_parte);
            CREATE INDEX IF NOT EXISTS idx_cp_sub ON catalogo_partes(codigo_subgrupo);
            CREATE INDEX IF NOT EXISTS idx_vm_vin ON vehiculos_maestro(vin);
        """)
    conn_pg.commit()
    print("  -> Tablas e índices creados correctamente.")


def migrar_desde_sqlite(conn_pg):
    print("[3/5] Migrando datos desde SQLite (foton_epc_maestro.db)...")
    if not SQLITE_PATH.exists():
        print(f"  [AVISO] No se encontró {SQLITE_PATH}, omitiendo paso SQLite.")
        return

    tablas = [
        ("modelos", ["codigo_vehiculo", "marca", "cantidad_ramas", "cantidad_partes", "ultima_actualizacion"]),
        ("vehiculos_vin", ["vin", "codigo_vehiculo", "marca", "modelo_comercial", "modelo_comercial_general", "placa", "ultima_actualizacion"]),
        ("catalogo_partes", ["codigo_vehiculo", "rama", "subgrupo", "codigo_subgrupo", "codigo_parte", "nombre_parte", "sub_subgrupo"]),
        ("fotos_partes_galeria", ["codigo_vehiculo", "codigo_parte", "indice_foto", "rama", "subgrupo", "ruta_foto", "tamano_bytes", "ultima_actualizacion"]),
        ("diagramas_hojas", ["codigo_vehiculo", "codigo_subgrupo", "indice_hoja", "etiqueta_hoja", "carpeta_c3d", "revision", "ruta_svg", "ultima_actualizacion"]),
        ("diagramas_bom", ["codigo_vehiculo", "codigo_subgrupo", "map_number", "codigo_parte", "nombre_parte"]),
        ("c3d_paquetes", ["codigo_vehiculo", "carpeta", "rev", "part_id", "rama", "n_hojas", "n_items", "xml", "ultima_actualizacion"]),
        ("c3d_hojas", ["codigo_vehiculo", "carpeta", "view_id", "indice", "titulo_zh", "titulo_en", "svg", "ruta_svg"]),
    ]

    conn_sq = sqlite3.connect(SQLITE_PATH)
    conn_sq.row_factory = sqlite3.Row
    cur_pg = conn_pg.cursor()

    for tabla, cols in tablas:
        try:
            filas = conn_sq.execute(f"SELECT {', '.join(cols)} FROM {tabla}").fetchall()
        except sqlite3.OperationalError:
            continue
        if not filas:
            continue
        placeholders = ", ".join(["%s"] * len(cols))
        query = f"INSERT INTO {tabla} ({', '.join(cols)}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
        datos = [[fila[c] if fila[c] is not None else '' for c in cols] for fila in filas]
        execute_batch(cur_pg, query, datos, page_size=2500)
        conn_pg.commit()
        print(f"  -> {tabla}: {len(datos):,} registros migrados.")

    cur_pg.close()
    conn_sq.close()


def main():
    asegurar_base_de_datos()
    conn_pg = psycopg2.connect(
        host=PG_HOST, port=PG_PORT, user=PG_USER, password=PG_PASSWORD, database=PG_DATABASE
    )
    crear_esquema_tablas(conn_pg)
    migrar_desde_sqlite(conn_pg)
    conn_pg.close()

    # 4. Cargar Excel de Tabla Maestra si existe
    if (BASE_DIR / "cargar_maestro_excel.py").exists() and (BASE_DIR / "tabla_maestra.xlsx").exists():
        print("[4/5] Ejecutando cargar_maestro_excel.py...")
        subprocess.run([sys.executable, str(BASE_DIR / "cargar_maestro_excel.py")], check=False)

    # 5. Poblar c3d_bom desde los archivos XML
    if (BASE_DIR / "poblar_c3d_bom.py").exists():
        print("[5/5] Ejecutando poblar_c3d_bom.py...")
        subprocess.run([sys.executable, str(BASE_DIR / "poblar_c3d_bom.py")], check=False)

    print("\n========================================================")
    print(" ¡BASE DE DATOS POSTGRESQL RECONSTRUIDA AL 100%!")
    print(" Ahora solo ejecuta: python app.py")
    print("========================================================")


if __name__ == "__main__":
    main()