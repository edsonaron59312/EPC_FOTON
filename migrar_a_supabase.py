"""
migrar_a_supabase.py — Clona toda tu base de datos EPC FOTON desde Neon hacia Supabase.

Uso:
  1. En Supabase (Dashboard -> Connect -> Session Pooler) copia tu cadena PostgreSQL:
     postgresql://postgres.<project_ref>:<TU_PASSWORD>@aws-0-<region>.pooler.supabase.com:5432/postgres
  2. Agrégala en tu archivo .env como:
     SUPABASE_DATABASE_URL=postgresql://...
  3. Ejecuta:
     python migrar_a_supabase.py

Al terminar, app.py detectará automáticamente SUPABASE_DATABASE_URL y usará Supabase.
"""
import csv
import io
import os
import sys
import time
from dotenv import load_dotenv
import psycopg2

load_dotenv()

NEON_URL = (os.environ.get("NEON_DATABASE_URL") or "").strip().strip('"').replace("&channel_binding=require", "")
SUPA_URL = (os.environ.get("SUPABASE_DATABASE_URL") or "").strip().strip('"').replace("&channel_binding=require", "")

if not NEON_URL:
    NEON_URL = input("Pega tu NEON_DATABASE_URL (origen): ").strip().strip('"').replace("&channel_binding=require", "")

if not SUPA_URL:
    SUPA_URL = input("Pega tu SUPABASE_DATABASE_URL (destino, Session Pooler): ").strip().strip('"').replace("&channel_binding=require", "")

if not NEON_URL or not SUPA_URL:
    print("[ERROR] Se requieren ambas URLs (Neon origen y Supabase destino).")
    sys.exit(1)

def conectar_dst(reintentos=5):
    for i in range(1, reintentos + 1):
        try:
            c = psycopg2.connect(SUPA_URL, keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5)
            with c.cursor() as cur_i:
                cur_i.execute("SET statement_timeout = 0;")
            c.commit()
            return c
        except Exception as e:
            if i == reintentos:
                raise
            espera = 3 * i
            print(f"     [Conexión Supabase falló ({i}/{reintentos}), esperando {espera}s...]: {e}", flush=True)
            time.sleep(espera)


def conectar_src():
    return psycopg2.connect(NEON_URL, keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5)


print("[1/4] Conectando a Neon (origen) y Supabase (destino)...", flush=True)
conn_src = conectar_src()
conn_dst = conectar_dst()

print("[2/4] Creando extensión pg_trgm y tablas en Supabase...")
with conn_dst.cursor() as cur:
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
conn_dst.commit()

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

print("[3/4] Copiando datos desde Neon hacia Supabase (modo COPY con reconexión automática)...", flush=True)
cur_src = conn_src.cursor()
cur_dst = conn_dst.cursor()

TABLAS_SIN_PK_NATURAL = {"c3d_bom", "vehiculos_maestro"}

for tabla, select_cols, insert_cols in TABLAS_MIGRAR:
    # Revisar primero si ya está cargada en Supabase para evitar leerla de nuevo
    try:
        cur_dst.execute(f"SELECT COUNT(*) FROM {tabla};")
        ya_en_supa = cur_dst.fetchone()[0]
    except Exception:
        conn_dst = conectar_dst()
        cur_dst = conn_dst.cursor()
        cur_dst.execute(f"SELECT COUNT(*) FROM {tabla};")
        ya_en_supa = cur_dst.fetchone()[0]

    print(f"  -> Leyendo {tabla} desde Neon...", flush=True)
    try:
        cur_src.execute(f"SELECT {select_cols} FROM {tabla}")
        filas = cur_src.fetchall()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        print(f"     [Neon inactivo] Reconectando a Neon para leer {tabla}...", flush=True)
        try:
            conn_src.close()
        except Exception:
            pass
        conn_src = conectar_src()
        cur_src = conn_src.cursor()
        cur_src.execute(f"SELECT {select_cols} FROM {tabla}")
        filas = cur_src.fetchall()

    total = len(filas)
    if not total:
        print(f"     {tabla}: 0 filas (omitida)", flush=True)
        continue

    if ya_en_supa >= total or (tabla not in TABLAS_SIN_PK_NATURAL and ya_en_supa >= int(total * 0.99)):
        print(f"     {tabla}: ya tiene {ya_en_supa:,}/{total:,} filas en Supabase (omitida).", flush=True)
        continue

    if tabla in TABLAS_SIN_PK_NATURAL and ya_en_supa > 0:
        print(f"     {tabla}: limpiando carga parcial ({ya_en_supa:,} filas)...", flush=True)
        cur_dst.execute(f"DELETE FROM {tabla};")
        conn_dst.commit()

    print(f"     {tabla}: {total:,} filas (ya en destino: {ya_en_supa:,}). Subiendo con COPY...", flush=True)

    CHUNK = 10000
    for inicio in range(0, total, CHUNK):
        lote = filas[inicio:inicio + CHUNK]
        buf_data = io.StringIO()
        writer = csv.writer(buf_data)
        for row in lote:
            writer.writerow(["\\N" if v is None else v for v in row])
        csv_text = buf_data.getvalue()

        for intento in range(1, 4):
            try:
                cur_dst.execute("SET statement_timeout = 0;")
                cur_dst.execute(f"CREATE TEMP TABLE IF NOT EXISTS _mig_tmp AS SELECT {insert_cols} FROM {tabla} WITH NO DATA;")
                cur_dst.execute("TRUNCATE _mig_tmp;")
                cur_dst.copy_expert(
                    f"COPY _mig_tmp ({insert_cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')",
                    io.StringIO(csv_text),
                )
                cur_dst.execute(f"INSERT INTO {tabla} ({insert_cols}) SELECT {insert_cols} FROM _mig_tmp ON CONFLICT DO NOTHING;")
                cur_dst.execute("DROP TABLE IF EXISTS _mig_tmp;")
                conn_dst.commit()
                break
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as err:
                print(f"     [Reintento {intento}/3 en {tabla} bloque {inicio}] reconectando: {err}", flush=True)
                try:
                    conn_dst.close()
                except Exception:
                    pass
                conn_dst = conectar_dst()
                cur_dst = conn_dst.cursor()
                if intento == 3:
                    raise
        if (inicio + CHUNK) % 30000 == 0 or (inicio + CHUNK) >= total:
            print(f"     {tabla}: {min(inicio + CHUNK, total):,}/{total:,} filas procesadas...", flush=True)

print("[4/4] Construyendo buscador e índices de alta velocidad en Supabase...", flush=True)
from app import construir_buscador
with conn_dst.cursor() as cur_b:
    construir_buscador(cur_b)
    cur_b.execute("""
        CREATE INDEX IF NOT EXISTS idx_c3d_bom_query ON c3d_bom (codigo_vehiculo, carpeta, vistas);
        CREATE INDEX IF NOT EXISTS idx_c3d_bom_parte ON c3d_bom (codigo_parte);
        CREATE INDEX IF NOT EXISTS idx_c3d_paq_part ON c3d_paquetes (part_id);
        CREATE INDEX IF NOT EXISTS idx_c3d_hojas_cv_carp ON c3d_hojas (codigo_vehiculo, carpeta);
        CREATE INDEX IF NOT EXISTS idx_fotos_parte ON fotos_partes_galeria (codigo_parte);
        CREATE INDEX IF NOT EXISTS idx_vv_cv ON vehiculos_vin (codigo_vehiculo);
        CREATE INDEX IF NOT EXISTS idx_vv_vin_norm ON vehiculos_vin (UPPER(TRIM(vin)));
        CREATE INDEX IF NOT EXISTS idx_cp_cv ON catalogo_partes (codigo_vehiculo);
        CREATE INDEX IF NOT EXISTS idx_cp_parte ON catalogo_partes (codigo_parte);
        CREATE INDEX IF NOT EXISTS idx_cp_sub ON catalogo_partes (codigo_subgrupo);
        CREATE INDEX IF NOT EXISTS idx_vm_vin ON vehiculos_maestro (vin);
        CREATE INDEX IF NOT EXISTS idx_vm_vin_norm ON vehiculos_maestro (UPPER(TRIM(vin)));
    """)
conn_dst.commit()

conn_src.close()
conn_dst.close()
print("\n¡Listo! Tu base de datos ya está migrada e indexada en Supabase.")
print("Asegúrate de tener SUPABASE_DATABASE_URL en tu .env y reinicia: python app.py")
