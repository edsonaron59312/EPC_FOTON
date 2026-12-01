import os
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import execute_values

load_dotenv()

NEON_URL = os.environ.get("NEON_DATABASE_URL", "").strip()
if not NEON_URL:
    NEON_URL = input("Pega aqui tu Connection string de Neon (postgresql://...): ").strip()

# Quitar channel_binding si viene en la URL para compatibilidad total con psycopg2
NEON_URL = NEON_URL.replace("&channel_binding=require", "")

PG_LOCAL = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "database": os.environ.get("PG_DATABASE", "DB_MINIMARKET"),
    "user": os.environ.get("PG_USER", "postgres"),
    "password": os.environ.get("PG_PASSWORD", "1234"),
    "port": int(os.environ.get("PG_PORT", 5432)),
}

print("[1/3] Conectando a tu PostgreSQL local y a Neon Cloud (US East 1)...")
conn_loc = psycopg2.connect(**PG_LOCAL)
conn_neon = psycopg2.connect(NEON_URL)

print("[2/3] Creando tablas e índices en Neon Cloud...")
with conn_neon.cursor() as cur:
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
        CREATE TABLE IF NOT EXISTS c3d_bom (
            id SERIAL PRIMARY KEY,
            codigo_vehiculo VARCHAR(100),
            carpeta VARCHAR(150),
            seq INTEGER,
            vistas VARCHAR(100),
            globo VARCHAR(50),
            codigo_parte VARCHAR(100),
            nombre_zh TEXT,
            nombre_en TEXT,
            nivel VARCHAR(20) DEFAULT '2',
            cantidad VARCHAR(50) DEFAULT '1',
            rev VARCHAR(20) DEFAULT 'A'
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
    """)
conn_neon.commit()

TABLAS_MIGRAR = [
    ("modelos", "codigo_vehiculo, marca, cantidad_ramas, cantidad_partes, ultima_actualizacion", "codigo_vehiculo, marca, cantidad_ramas, cantidad_partes, ultima_actualizacion"),
    ("vehiculos_vin", "vin, codigo_vehiculo, marca, modelo_comercial, modelo_comercial_general, placa, ultima_actualizacion", "vin, codigo_vehiculo, marca, modelo_comercial, modelo_comercial_general, placa, ultima_actualizacion"),
    ("catalogo_partes", "codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo", "codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo"),
    ("fotos_partes_galeria", "codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion", "codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion"),
    ("c3d_paquetes", "codigo_vehiculo, carpeta, rev, part_id, rama, n_hojas, n_items, '' AS xml, ultima_actualizacion", "codigo_vehiculo, carpeta, rev, part_id, rama, n_hojas, n_items, xml, ultima_actualizacion"),
    ("c3d_hojas", "codigo_vehiculo, carpeta, view_id, indice, titulo_zh, titulo_en, '' AS svg, ruta_svg", "codigo_vehiculo, carpeta, view_id, indice, titulo_zh, titulo_en, svg, ruta_svg"),
    ("c3d_bom", "codigo_vehiculo, carpeta, seq, vistas, globo, codigo_parte, nombre_zh, nombre_en, nivel, cantidad, rev", "codigo_vehiculo, carpeta, seq, vistas, globo, codigo_parte, nombre_zh, nombre_en, nivel, cantidad, rev"),
    ("vehiculos_maestro", "vin, estado_vin, id_producto, parte_base_id, sufijo_id, marca, codigo_marca, sub_marca, linea_producto, linea_producto_es, rango_gvw, division, modelo_oficial, modelo_bj, origen_modelo, modelo_alternativo, indicador_xflag, indicador_bom, vins_mismo_id, id_material", "vin, estado_vin, id_producto, parte_base_id, sufijo_id, marca, codigo_marca, sub_marca, linea_producto, linea_producto_es, rango_gvw, division, modelo_oficial, modelo_bj, origen_modelo, modelo_alternativo, indicador_xflag, indicador_bom, vins_mismo_id, id_material"),
]

print("[3/3] Subiendo datos a Neon Cloud con execute_values (alta velocidad)...")
cur_loc = conn_loc.cursor()
cur_neon = conn_neon.cursor()

for tabla, select_cols, insert_cols in TABLAS_MIGRAR:
    cur_loc.execute(f"SELECT {select_cols} FROM {tabla}")
    filas = cur_loc.fetchall()
    if not filas:
        continue
    cur_neon.execute(f"TRUNCATE TABLE {tabla} RESTART IDENTITY;")
    sql = f"INSERT INTO {tabla} ({insert_cols}) VALUES %s ON CONFLICT DO NOTHING"
    execute_values(cur_neon, sql, filas, page_size=5000)
    conn_neon.commit()
    print(f"  -> {tabla}: {len(filas):,} filas subidas a Neon Cloud.")

print("Creando índices de búsqueda rápida en Neon Cloud...")
from app import construir_buscador
with conn_neon.cursor() as cur_b:
    construir_buscador(cur_b)
    cur_b.execute("""
        CREATE INDEX IF NOT EXISTS idx_c3d_bom_query ON c3d_bom (codigo_vehiculo, carpeta, vistas);
        CREATE INDEX IF NOT EXISTS idx_c3d_bom_parte ON c3d_bom (codigo_parte);
        CREATE INDEX IF NOT EXISTS idx_vv_cv ON vehiculos_vin(codigo_vehiculo);
        CREATE INDEX IF NOT EXISTS idx_cp_cv ON catalogo_partes(codigo_vehiculo);
        CREATE INDEX IF NOT EXISTS idx_cp_parte ON catalogo_partes(codigo_parte);
        CREATE INDEX IF NOT EXISTS idx_cp_sub ON catalogo_partes(codigo_subgrupo);
        CREATE INDEX IF NOT EXISTS idx_vm_vin ON vehiculos_maestro(vin);
    """)
conn_neon.commit()

conn_loc.close()
conn_neon.close()
print("\n¡TODA TU BASE DE DATOS ESTÁ EN NEON CLOUD LISTA PARA FUNCIONAR 24/7!")