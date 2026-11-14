from __future__ import annotations
"""
FOTON EPC - Construcción de la Data Maestra (SQLite)
VERSIÓN FINAL - Unión por Código Vehículo (no por VIN)
"""

import argparse
import glob
import sqlite3
from pathlib import Path
from datetime import datetime

import pandas as pd

RESULTADOS_DIR = Path("resultados_epc")
EXCEL_PATRON = "epc_maestro_*.xlsx"
DATA_MAESTRA_FILE = "DATA_MAESTRA.xlsx"
DB_PATH = RESULTADOS_DIR / "foton_epc_maestro.db"
CONSULTAS_DIR = RESULTADOS_DIR / "consultas"


def encontrar_ultimo_excel(directorio: Path = RESULTADOS_DIR, patron: str = EXCEL_PATRON) -> Path:
    coincidencias = glob.glob(str(directorio / patron))
    if not coincidencias:
        print(f"[ERROR] No se encontró ningún archivo que matchee '{patron}' en {directorio}.")
        raise SystemExit(1)
    return Path(max(coincidencias, key=lambda p: Path(p).stat().st_mtime))


def encontrar_data_maestra() -> Path | None:
    raiz = Path(__file__).parent
    ruta_raiz = raiz / DATA_MAESTRA_FILE
    if ruta_raiz.exists():
        return ruta_raiz
    ruta_resultados = RESULTADOS_DIR / DATA_MAESTRA_FILE
    if ruta_resultados.exists():
        return ruta_resultados
    return None


def leer_data_maestra(ruta: Path) -> pd.DataFrame:
    if not ruta.exists():
        print(f"[WARNING] No se encontró el archivo: {ruta}")
        return None

    print(f"   📄 DATA_MAESTRA encontrado en: {ruta}")

    try:
        df = pd.read_excel(ruta, sheet_name="DATA_MAESTRA", dtype=str)
        print(f"✅ Hoja 'DATA_MAESTRA' cargada: {len(df)} filas")
    except Exception as e:
        print(f"[WARNING] No se pudo leer la hoja 'DATA_MAESTRA': {e}")
        try:
            df = pd.read_excel(ruta, dtype=str)
            print(f"✅ Primera hoja cargada: {len(df)} filas")
        except Exception as e2:
            print(f"[ERROR] No se pudo leer el archivo: {e2}")
            return None

    df.columns = df.columns.str.strip()

    col_mapping = {
        "vin": "VIN",
        "código vehículo": "Código Vehículo",
        "codigo_vehiculo": "Código Vehículo",
        "placa_vehicular": "PLACA_VEHICULAR",
        "placa": "PLACA_VEHICULAR",
        "modelo": "MODELO",
        "modelo_comercial": "MODELO_COMERCIAL",
        "catalogo_epc": "CATALOGO_EPC",
        "marca": "MARCA",
    }

    for old_col, new_col in col_mapping.items():
        if old_col in df.columns and new_col not in df.columns:
            df.rename(columns={old_col: new_col}, inplace=True)

    columnas_requeridas = ["VIN", "Código Vehículo", "PLACA_VEHICULAR"]
    faltantes = [c for c in columnas_requeridas if c not in df.columns]
    if faltantes:
        print(f"[ERROR] Columnas faltantes en DATA_MAESTRA: {faltantes}")
        print(f"   Columnas encontradas: {list(df.columns)}")
        return None

    if "MODELO_COMERCIAL" not in df.columns and "MARCA" not in df.columns:
        df["MODELO_COMERCIAL"] = ""
    elif "MARCA" in df.columns and "MODELO_COMERCIAL" not in df.columns:
        df.rename(columns={"MARCA": "MODELO_COMERCIAL"}, inplace=True)

    df = df.fillna("")
    df["Código Vehículo"] = df["Código Vehículo"].str.strip().str.upper()

    vins_con_placa = df[df["PLACA_VEHICULAR"].str.strip() != ""]
    print(f"\n📊 Estadísticas de DATA_MAESTRA:")
    print(f"   Total filas: {len(df)}")
    print(f"   VINs únicos: {df['VIN'].nunique()}")
    print(f"   VINs con placa: {len(vins_con_placa)}")
    print(f"   Códigos Vehículo únicos: {df['Código Vehículo'].nunique()}")

    if not vins_con_placa.empty:
        print("\n   Ejemplos de placas encontradas:")
        ejemplos = vins_con_placa[["VIN", "PLACA_VEHICULAR", "Código Vehículo"]].drop_duplicates("VIN").head(5)
        for _, row in ejemplos.iterrows():
            print(f"     - VIN: {row['VIN']} -> Placa: {row['PLACA_VEHICULAR']} (Código: {row['Código Vehículo']})")

    return df


def leer_catalogo_epc(ruta: Path) -> pd.DataFrame:
    if not ruta.exists():
        print(f"[ERROR] No se encontró el archivo: {ruta}")
        raise SystemExit(1)

    try:
        df = pd.read_excel(ruta, sheet_name="EPC Maestro", dtype=str)
        print(f"✅ Hoja 'EPC Maestro' cargada: {len(df)} filas")
    except Exception as e:
        print(f"[ERROR] No se pudo leer la hoja 'EPC Maestro': {e}")
        raise SystemExit(1)

    columnas_requeridas = ["VIN", "Código Vehículo", "Rama", "Subgrupo", "Código Parte", "Nombre Parte"]
    faltantes = [c for c in columnas_requeridas if c not in df.columns]
    if faltantes:
        print(f"[ERROR] Columnas faltantes en EPC Maestro: {faltantes}")
        print(f"   Columnas encontradas: {list(df.columns)}")
        raise SystemExit(1)

    columnas_opcionales = ["Marca", "Estado", "Modelo Comercial", "Modelo Comercial General", "Sub-subgrupo"]
    for col in columnas_opcionales:
        if col not in df.columns:
            df[col] = ""

    df = df.fillna("")
    df["Código Vehículo"] = df["Código Vehículo"].str.strip().str.upper()
    return df


def construir(conn: sqlite3.Connection, df_data_maestra: pd.DataFrame, df_catalogo: pd.DataFrame):
    """
    Construye la base de datos:
    1. Inserta TODOS los VINs de DATA_MAESTRA en vehiculos_vin.
    2. Inserta el catálogo de partes (deduplicado por Código Vehículo) desde EPC Maestro.
    3. Actualiza la tabla modelos con la marca de DATA_MAESTRA.
    """
    ts = datetime.now().isoformat(timespec="seconds")
    cur = conn.cursor()

    # ── 1) Insertar TODOS los VINs de DATA_MAESTRA en vehiculos_vin ──
    if df_data_maestra is not None and not df_data_maestra.empty:
        df_vin = df_data_maestra.drop_duplicates("VIN")[["VIN", "Código Vehículo", "MODELO_COMERCIAL", "PLACA_VEHICULAR"]].copy()
        df_vin.rename(columns={"MODELO_COMERCIAL": "Marca"}, inplace=True)
        df_vin["Marca"] = df_vin["Marca"].fillna("Desconocido")
        df_vin["Modelo Comercial"] = df_vin["Marca"]
        df_vin["Modelo Comercial General"] = ""

        vins = df_vin[["VIN", "Código Vehículo", "Marca", "Modelo Comercial", "Modelo Comercial General", "PLACA_VEHICULAR"]]

        print(f"\n📊 Insertando TODOS los VINs de DATA_MAESTRA en vehiculos_vin:")
        print(f"   Total VINs a insertar: {len(vins)}")
        vins_con_placa = vins[vins["PLACA_VEHICULAR"].str.strip() != ""]
        print(f"   VINs con placa: {len(vins_con_placa)}")

        if not vins_con_placa.empty:
            print("   Ejemplos de VINs con placa:")
            for _, row in vins_con_placa.head(3).iterrows():
                print(f"     - {row['VIN']} -> {row['PLACA_VEHICULAR']}")

        cur.executemany("""
            INSERT INTO vehiculos_vin (vin, codigo_vehiculo, marca, modelo_comercial, modelo_comercial_general, placa, ultima_actualizacion)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(vin) DO UPDATE SET
                codigo_vehiculo=excluded.codigo_vehiculo,
                marca=excluded.marca,
                modelo_comercial=excluded.modelo_comercial,
                modelo_comercial_general=excluded.modelo_comercial_general,
                placa=excluded.placa,
                ultima_actualizacion=excluded.ultima_actualizacion
        """, [
            (vin, cod, marca, mc, mcg, placa, ts)
            for vin, cod, marca, mc, mcg, placa in vins.itertuples(index=False, name=None)
        ])
        conn.commit()
    else:
        print("⚠️ No hay datos de DATA_MAESTRA, no se insertarán VINs.")

    # ── 2) Insertar catálogo de partes (deduplicado por Código Vehículo) ──
    if df_catalogo is not None and not df_catalogo.empty:
        df_catalogo_ok = df_catalogo[df_catalogo["Estado"] != "ERROR_TIMEOUT"].copy()
        partes = df_catalogo_ok.drop_duplicates(
            subset=["Código Vehículo", "Rama", "Subgrupo", "Código Parte"]
        )[["Código Vehículo", "Rama", "Subgrupo", "Código Subgrupo", "Código Parte", "Nombre Parte", "Sub-subgrupo"]]

        print(f"\n📊 Insertando catálogo de partes (desde EPC Maestro):")
        print(f"   Total filas de catálogo: {len(partes)}")
        print(f"   Códigos Vehículo con catálogo: {partes['Código Vehículo'].nunique()}")

        cur.executemany("""
            INSERT INTO catalogo_partes
            (codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(codigo_vehiculo, rama, subgrupo, codigo_parte) DO UPDATE SET
                codigo_subgrupo=excluded.codigo_subgrupo,
                nombre_parte=excluded.nombre_parte,
                sub_subgrupo=excluded.sub_subgrupo
        """, list(partes.itertuples(index=False, name=None)))
        conn.commit()

    # ── 3) Actualizar la tabla modelos ──────────────────────────────────
    marca_por_codigo = {}
    if df_data_maestra is not None and not df_data_maestra.empty:
        df_temp = df_data_maestra.drop_duplicates("Código Vehículo")[["Código Vehículo", "MODELO_COMERCIAL"]]
        df_temp = df_temp[df_temp["MODELO_COMERCIAL"].str.strip() != ""]
        marca_por_codigo = dict(zip(df_temp["Código Vehículo"], df_temp["MODELO_COMERCIAL"]))

    if df_catalogo is not None and not df_catalogo.empty:
        marcas_cat = df_catalogo.drop_duplicates("Código Vehículo").set_index("Código Vehículo")["Marca"].to_dict()
        for codigo, marca in marcas_cat.items():
            if codigo not in marca_por_codigo or not marca_por_codigo[codigo]:
                if marca and marca.strip():
                    marca_por_codigo[codigo] = marca

    resumen = cur.execute("""
        SELECT codigo_vehiculo, COUNT(DISTINCT rama) AS ramas, COUNT(*) AS partes
        FROM catalogo_partes GROUP BY codigo_vehiculo
    """).fetchall()

    cur.executemany("""
        INSERT INTO modelos (codigo_vehiculo, marca, cantidad_ramas, cantidad_partes, ultima_actualizacion)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(codigo_vehiculo) DO UPDATE SET
            marca=excluded.marca,
            cantidad_ramas=excluded.cantidad_ramas,
            cantidad_partes=excluded.cantidad_partes,
            ultima_actualizacion=excluded.ultima_actualizacion
    """, [(codigo, marca_por_codigo.get(codigo, "Desconocido"), ramas, n_partes, ts)
          for codigo, ramas, n_partes in resumen])
    conn.commit()


def buscar_por_vin(conn: sqlite3.Connection, vin: str) -> pd.DataFrame:
    # --- CORRECCIÓN: Se añadió v.codigo_vehiculo AS "Código Vehículo" ---
    return pd.read_sql_query("""
        SELECT v.vin AS "VIN", 
               v.codigo_vehiculo AS "Código Vehículo",
               v.marca AS "Marca",
               v.modelo_comercial AS "Modelo Comercial",
               v.placa AS "Placa",
               c.rama AS "Rama", 
               c.subgrupo AS "Subgrupo",
               c.sub_subgrupo AS "Sub-subgrupo",
               c.codigo_subgrupo AS "Código Subgrupo",
               c.codigo_parte AS "Código Parte", 
               c.nombre_parte AS "Nombre Parte"
        FROM vehiculos_vin v
        LEFT JOIN catalogo_partes c ON c.codigo_vehiculo = v.codigo_vehiculo
        WHERE v.vin = ?
        ORDER BY c.rama, c.subgrupo
    """, conn, params=(vin,))


def buscar_por_codigo_parte(conn: sqlite3.Connection, codigo_parte: str) -> pd.DataFrame:
    return pd.read_sql_query("""
        SELECT c.codigo_vehiculo AS "Código Vehículo", m.marca AS "Marca",
               c.rama AS "Rama", c.subgrupo AS "Subgrupo", c.nombre_parte AS "Nombre Parte",
               (SELECT COUNT(*) FROM vehiculos_vin vv WHERE vv.codigo_vehiculo = c.codigo_vehiculo) AS "VIN registrados",
               (SELECT GROUP_CONCAT(DISTINCT placa) FROM vehiculos_vin vv WHERE vv.codigo_vehiculo = c.codigo_vehiculo AND placa != '') AS "Placas"
        FROM catalogo_partes c
        JOIN modelos m ON m.codigo_vehiculo = c.codigo_vehiculo
        WHERE c.codigo_parte = ?
        GROUP BY c.codigo_vehiculo, c.rama, c.subgrupo, c.nombre_parte
    """, conn, params=(codigo_parte,))


def exportar_consulta(df: pd.DataFrame, nombre: str) -> str:
    CONSULTAS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta = CONSULTAS_DIR / f"{nombre}_{ts}.xlsx"
    df.to_excel(ruta, index=False)
    return str(ruta)


def main():
    ap = argparse.ArgumentParser(description="Data maestra EPC Foton (SQLite)")
    ap.add_argument("--archivo", help="Ruta exacta al Excel del catálogo a usar.")
    ap.add_argument("--buscar", help="VIN a buscar (catálogo completo de su modelo)")
    ap.add_argument("--parte", help="Código de parte a buscar (qué modelos lo usan)")
    ap.add_argument("--exportar", action="store_true", help="Exportar el resultado de --buscar/--parte a Excel")
    args = ap.parse_args()

    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)

    conn.executescript("""
    CREATE TABLE IF NOT EXISTS modelos (
        codigo_vehiculo TEXT PRIMARY KEY,
        marca TEXT,
        cantidad_ramas INTEGER,
        cantidad_partes INTEGER,
        ultima_actualizacion TEXT
    );

    CREATE TABLE IF NOT EXISTS vehiculos_vin (
        vin TEXT PRIMARY KEY,
        codigo_vehiculo TEXT,
        marca TEXT,
        modelo_comercial TEXT,
        modelo_comercial_general TEXT,
        placa TEXT,
        ultima_actualizacion TEXT
    );

    CREATE TABLE IF NOT EXISTS catalogo_partes (
        codigo_vehiculo TEXT,
        rama TEXT,
        subgrupo TEXT,
        codigo_subgrupo TEXT,
        codigo_parte TEXT,
        nombre_parte TEXT,
        sub_subgrupo TEXT DEFAULT '',
        PRIMARY KEY (codigo_vehiculo, rama, subgrupo, codigo_parte)
    );

    CREATE INDEX IF NOT EXISTS idx_catalogo_modelo ON catalogo_partes(codigo_vehiculo);
    CREATE INDEX IF NOT EXISTS idx_catalogo_parte   ON catalogo_partes(codigo_parte);
    CREATE INDEX IF NOT EXISTS idx_vin_modelo       ON vehiculos_vin(codigo_vehiculo);
    CREATE INDEX IF NOT EXISTS idx_vin_placa        ON vehiculos_vin(placa);
    """)
    conn.commit()

    # Migración suave: si la DB ya existía de antes de la columna sub_subgrupo,
    # agregarla sin perder los datos existentes.
    columnas_existentes = [r[1] for r in conn.execute("PRAGMA table_info(catalogo_partes)").fetchall()]
    if "sub_subgrupo" not in columnas_existentes:
        print("   🔧 Migrando esquema: agregando columna 'sub_subgrupo' a catalogo_partes...")
        conn.execute("ALTER TABLE catalogo_partes ADD COLUMN sub_subgrupo TEXT DEFAULT ''")
        conn.commit()

    if args.buscar:
        vin = args.buscar.strip().upper()
        df = buscar_por_vin(conn, vin)
        if df.empty:
            print(f"No se encontró el VIN {vin} en la data maestra.")
            ejemplos = conn.execute("SELECT vin FROM vehiculos_vin LIMIT 5").fetchall()
            if ejemplos:
                print("\n   💡 Algunos VINs disponibles en la base de datos:")
                for row in ejemplos:
                    print(f"       - {row[0]}")
            else:
                print("\n   💡 La base de datos no tiene VINs. Ejecuta el script sin argumentos para importarlos.")
        else:
            if df.iloc[0]['Rama'] is None:
                print(f"✅ El VIN {vin} está registrado y su modelo tiene catálogo:")
                print("   Mostrando información del vehículo y su modelo:")
                print(df[['VIN', 'Marca', 'Modelo Comercial', 'Placa']].to_string(index=False))
                # --- La columna Código Vehículo ahora existe, así que esto ya no fallará ---
                print("\n   ℹ️ Este VIN pertenece al modelo con código: " + df.iloc[0]['Código Vehículo'])
                print("   El catálogo de partes está disponible para este modelo.")
                print("   Para ver las partes, usa la búsqueda por modelo en el visor.")
            else:
                print(df.to_string(index=False))
                print(f"\n{len(df)} partes encontradas para {vin}.")
            if args.exportar:
                ruta = exportar_consulta(df, f"consulta_vin_{vin}")
                print(f"[OK] Exportado a: {ruta}")
        conn.close()
        return

    if args.parte:
        codigo = args.parte.strip()
        df = buscar_por_codigo_parte(conn, codigo)
        if df.empty:
            print(f"El código de parte {codigo} no aparece en ningún modelo de la data maestra.")
        else:
            print(df.to_string(index=False))
            print(f"\nLa parte {codigo} aparece en {len(df)} modelo(s) distintos.")
            if args.exportar:
                ruta = exportar_consulta(df, f"consulta_parte_{codigo}")
                print(f"[OK] Exportado a: {ruta}")
        conn.close()
        return

    print("📂 Buscando archivos...")

    if args.archivo:
        ruta_epc = Path(args.archivo)
    else:
        ruta_epc = encontrar_ultimo_excel()
    print(f"   📄 Catálogo EPC: {ruta_epc}")

    ruta_data_maestra = encontrar_data_maestra()
    if ruta_data_maestra:
        print(f"   📄 DATA_MAESTRA: {ruta_data_maestra}")
    else:
        print(f"   ⚠️ No se encontró {DATA_MAESTRA_FILE}")

    df_catalogo = leer_catalogo_epc(ruta_epc)
    df_data_maestra = leer_data_maestra(ruta_data_maestra) if ruta_data_maestra else None

    construir(conn, df_data_maestra, df_catalogo)

    n_modelos = conn.execute("SELECT COUNT(*) FROM modelos").fetchone()[0]
    n_vins = conn.execute("SELECT COUNT(*) FROM vehiculos_vin").fetchone()[0]
    n_vins_con_placa = conn.execute("SELECT COUNT(*) FROM vehiculos_vin WHERE placa != ''").fetchone()[0]
    n_partes = conn.execute("SELECT COUNT(*) FROM catalogo_partes").fetchone()[0]

    print(f"\n✅ Data maestra construida/actualizada en: {DB_PATH}")
    print(f"   {n_modelos} modelos | {n_vins} VINs totales | {n_vins_con_placa} VINs con placa | {n_partes} partes en catálogo")

    if n_vins_con_placa > 0:
        print("\n   Verificación de placas en DB (primeros 5):")
        ejemplos = conn.execute("SELECT vin, placa FROM vehiculos_vin WHERE placa != '' LIMIT 5").fetchall()
        for vin, placa in ejemplos:
            print(f"     - VIN: {vin} -> Placa: {placa}")

    print(f"\n  Prueba una búsqueda:")
    print(f"    python 08_construir_data_maestra.py --buscar <VIN>")
    print(f"    python 08_construir_data_maestra.py --parte <CODIGO_PARTE>")
    conn.close()


if __name__ == "__main__":
    main()