"""
09_recuperar_desde_por_vin.py
=============================
Reconstruye TODO desde resultados_epc/por_vin/*.xlsx:
  - checkpoint_filas.jsonl            (para que el scraper pueda seguir)
  - checkpoint_vins_completados.txt   (para que el scraper no reprocese)
  - foton_epc_maestro.db:
        · vehiculos_vin       (tabla que se vació)
        · catalogo_partes     (por si también se vació)
        · modelos
No borra nada existente: hace upsert.
"""
from __future__ import annotations
import json, sqlite3, glob
from pathlib import Path
from datetime import datetime
import pandas as pd

RAIZ = Path(__file__).parent
RESULTADOS = RAIZ / "resultados_epc"
POR_VIN = RESULTADOS / "por_vin"
DB = RESULTADOS / "foton_epc_maestro.db"
CK_FILAS = RESULTADOS / "checkpoint_filas.jsonl"
CK_OK = RESULTADOS / "checkpoint_vins_completados.txt"

# Opcional: para placa y modelo comercial
DM_CANDIDATOS = [RAIZ / "DATA_MAESTRA.xlsx", RESULTADOS / "DATA_MAESTRA.xlsx"]

COLUMNAS_EPC = [
    "VIN", "Marca", "Código Vehículo", "Modelo Comercial", "Modelo Comercial General",
    "Rama", "Subgrupo", "Sub-subgrupo", "Código Subgrupo", "Código Parte",
    "Nombre Parte", "Estado",
]


def leer_por_vin() -> pd.DataFrame:
    archivos = sorted(glob.glob(str(POR_VIN / "epc_*.xlsx")))
    if not archivos:
        print(f"❌ No hay archivos en {POR_VIN}")
        raise SystemExit(1)

    print(f"📂 Leyendo {len(archivos)} Excel individuales…")
    dfs = []
    for ruta in archivos:
        try:
            df = pd.read_excel(ruta, dtype=str)
        except Exception as e:
            print(f"   [skip] {Path(ruta).name}: {e}")
            continue
        # Normaliza: agrega las columnas que falten
        for c in COLUMNAS_EPC:
            if c not in df.columns:
                df[c] = ""
        df = df[COLUMNAS_EPC].fillna("")
        dfs.append(df)

    if not dfs:
        print("❌ Ningún Excel se pudo leer.")
        raise SystemExit(1)

    total = pd.concat(dfs, ignore_index=True)
    total["VIN"] = total["VIN"].str.strip().str.upper()
    total["Código Vehículo"] = total["Código Vehículo"].str.strip().str.upper()
    vins_unicos = total["VIN"].nunique()
    print(f"✅ Consolidado: {len(total)} filas, {vins_unicos} VINs únicos, "
          f"{total['Código Vehículo'].nunique()} códigos de vehículo.")
    return total


def leer_data_maestra_placa() -> dict:
    for p in DM_CANDIDATOS:
        if not p.exists():
            continue
        try:
            df = pd.read_excel(p, dtype=str).fillna("")
            df.columns = df.columns.str.strip()
            col_vin = next((c for c in ["VIN", "vin", "SERIE CHASIS"] if c in df.columns), None)
            col_placa = next((c for c in ["PLACA_VEHICULAR", "placa", "PLACA"] if c in df.columns), None)
            if col_vin and col_placa:
                print(f"   Placas cargadas desde {p.name}")
                return {str(v).strip().upper(): str(pl).strip()
                        for v, pl in zip(df[col_vin], df[col_placa]) if str(v).strip()}
        except Exception as e:
            print(f"   [aviso] No se pudo leer {p.name}: {e}")
    print("   (sin DATA_MAESTRA — las placas quedarán en blanco)")
    return {}


def reconstruir_checkpoints(df: pd.DataFrame) -> None:
    """Regenera los checkpoint_*.jsonl / .txt a partir del consolidado."""
    print("\n📝 Regenerando checkpoints…")
    RESULTADOS.mkdir(exist_ok=True)

    # checkpoint_filas.jsonl (dedup por VIN+Subgrupo+Código Parte)
    vistos = set()
    n_filas = 0
    with open(CK_FILAS, "w", encoding="utf-8") as f:
        for _, r in df.iterrows():
            clave = (r["VIN"], r["Rama"], r["Subgrupo"], r["Código Parte"])
            if clave in vistos:
                continue
            vistos.add(clave)
            f.write(json.dumps(r.to_dict(), ensure_ascii=False) + "\n")
            n_filas += 1
    print(f"   checkpoint_filas.jsonl → {n_filas} filas")

    # checkpoint_vins_completados.txt
    vins = sorted(df["VIN"].dropna().unique())
    with open(CK_OK, "w", encoding="utf-8") as f:
        for v in vins:
            f.write(v + "\n")
    print(f"   checkpoint_vins_completados.txt → {len(vins)} VINs")

    # checkpoint_vins_fallidos.txt vacío (para que exista)
    (RESULTADOS / "checkpoint_vins_fallidos.txt").write_text("", encoding="utf-8")


def reconstruir_db(df: pd.DataFrame, placas: dict) -> None:
    print("\n🗄️  Reconstruyendo SQLite…")
    DB.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB)

    conn.executescript("""
    CREATE TABLE IF NOT EXISTS modelos (
        codigo_vehiculo TEXT PRIMARY KEY,
        marca TEXT, cantidad_ramas INTEGER, cantidad_partes INTEGER,
        ultima_actualizacion TEXT
    );
    CREATE TABLE IF NOT EXISTS vehiculos_vin (
        vin TEXT PRIMARY KEY, codigo_vehiculo TEXT, marca TEXT,
        modelo_comercial TEXT, modelo_comercial_general TEXT, placa TEXT,
        ultima_actualizacion TEXT
    );
    CREATE TABLE IF NOT EXISTS catalogo_partes (
        codigo_vehiculo TEXT, rama TEXT, subgrupo TEXT, codigo_subgrupo TEXT,
        codigo_parte TEXT, nombre_parte TEXT, sub_subgrupo TEXT DEFAULT '',
        PRIMARY KEY (codigo_vehiculo, rama, subgrupo, codigo_parte)
    );
    CREATE INDEX IF NOT EXISTS idx_catalogo_modelo ON catalogo_partes(codigo_vehiculo);
    CREATE INDEX IF NOT EXISTS idx_catalogo_parte  ON catalogo_partes(codigo_parte);
    CREATE INDEX IF NOT EXISTS idx_vin_modelo      ON vehiculos_vin(codigo_vehiculo);
    CREATE INDEX IF NOT EXISTS idx_vin_placa       ON vehiculos_vin(placa);
    """)

    # Migración suave por si la tabla ya existía sin sub_subgrupo
    cols = [r[1] for r in conn.execute("PRAGMA table_info(catalogo_partes)").fetchall()]
    if "sub_subgrupo" not in cols:
        conn.execute("ALTER TABLE catalogo_partes ADD COLUMN sub_subgrupo TEXT DEFAULT ''")

    ts = datetime.now().isoformat(timespec="seconds")

    # --- vehiculos_vin (1 fila por VIN) ---
    vins_df = df.drop_duplicates("VIN")[[
        "VIN", "Código Vehículo", "Marca", "Modelo Comercial", "Modelo Comercial General"
    ]].copy()
    vins_df["Placa"] = vins_df["VIN"].map(lambda v: placas.get(v, ""))

    conn.executemany("""
        INSERT INTO vehiculos_vin
            (vin, codigo_vehiculo, marca, modelo_comercial, modelo_comercial_general, placa, ultima_actualizacion)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(vin) DO UPDATE SET
            codigo_vehiculo=excluded.codigo_vehiculo,
            marca=excluded.marca,
            modelo_comercial=excluded.modelo_comercial,
            modelo_comercial_general=excluded.modelo_comercial_general,
            placa=CASE WHEN excluded.placa != '' THEN excluded.placa ELSE vehiculos_vin.placa END,
            ultima_actualizacion=excluded.ultima_actualizacion
    """, [(r["VIN"], r["Código Vehículo"], r["Marca"], r["Modelo Comercial"],
           r["Modelo Comercial General"], r["Placa"], ts)
          for _, r in vins_df.iterrows()])

    # --- catalogo_partes (dedup por código vehículo + rama + subgrupo + parte) ---
    partes = df[df["Estado"] != "ERROR_TIMEOUT"].drop_duplicates(
        subset=["Código Vehículo", "Rama", "Subgrupo", "Código Parte"]
    )[["Código Vehículo", "Rama", "Subgrupo", "Código Subgrupo",
       "Código Parte", "Nombre Parte", "Sub-subgrupo"]]

    conn.executemany("""
        INSERT INTO catalogo_partes
            (codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(codigo_vehiculo, rama, subgrupo, codigo_parte) DO UPDATE SET
            codigo_subgrupo=excluded.codigo_subgrupo,
            nombre_parte=excluded.nombre_parte,
            sub_subgrupo=excluded.sub_subgrupo
    """, list(partes.itertuples(index=False, name=None)))

    # --- modelos ---
    marca_por_cod = vins_df.drop_duplicates("Código Vehículo").set_index("Código Vehículo")["Marca"].to_dict()
    resumen = conn.execute("""
        SELECT codigo_vehiculo, COUNT(DISTINCT rama), COUNT(*)
        FROM catalogo_partes GROUP BY codigo_vehiculo
    """).fetchall()
    conn.executemany("""
        INSERT INTO modelos (codigo_vehiculo, marca, cantidad_ramas, cantidad_partes, ultima_actualizacion)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(codigo_vehiculo) DO UPDATE SET
            marca=excluded.marca,
            cantidad_ramas=excluded.cantidad_ramas,
            cantidad_partes=excluded.cantidad_partes,
            ultima_actualizacion=excluded.ultima_actualizacion
    """, [(c, marca_por_cod.get(c, "Desconocido"), r, n, ts) for c, r, n in resumen])

    conn.commit()

    n_vins = conn.execute("SELECT COUNT(*) FROM vehiculos_vin").fetchone()[0]
    n_placas = conn.execute("SELECT COUNT(*) FROM vehiculos_vin WHERE placa != ''").fetchone()[0]
    n_partes = conn.execute("SELECT COUNT(*) FROM catalogo_partes").fetchone()[0]
    n_modelos = conn.execute("SELECT COUNT(*) FROM modelos").fetchone()[0]
    con_cat = conn.execute("""
        SELECT COUNT(DISTINCT v.vin) FROM vehiculos_vin v
        JOIN catalogo_partes c ON c.codigo_vehiculo = v.codigo_vehiculo
    """).fetchone()[0]

    print(f"   vehiculos_vin    → {n_vins} VINs ({n_placas} con placa)")
    print(f"   catalogo_partes  → {n_partes} partes")
    print(f"   modelos          → {n_modelos} códigos de vehículo")
    print(f"   VINs con catálogo asociado → {con_cat}")
    conn.close()


def main():
    df = leer_por_vin()
    placas = leer_data_maestra_placa()
    reconstruir_checkpoints(df)
    reconstruir_db(df, placas)
    print("\n✅ Recuperación completa.")
    print("   Ya puedes correr:")
    print("     python 08_construir_data_maestra.py --buscar <VIN>")
    print("     python 08_construir_data_maestra.py --parte <CODIGO_PARTE>")
    print("   Y el scraper 06 volverá a saltar los VINs ya completados.")


if __name__ == "__main__":
    main()