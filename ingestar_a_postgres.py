from __future__ import annotations

import os
import re
import sys
import glob
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime
from typing import Optional

import pandas as pd
import psycopg2
from psycopg2.extras import execute_batch, RealDictCursor

# ============================================================================
# CONFIGURACIÓN POSTGRESQL Y RUTAS
# ============================================================================
PG_CONFIG = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "database": os.environ.get("PG_DATABASE", "DB_MINIMARKET"),
    "user": os.environ.get("PG_USER", "postgres"),
    "password": os.environ.get("PG_PASSWORD", "1234"),
    "port": int(os.environ.get("PG_PORT", 5432)),
}

BASE_DIR = Path(__file__).resolve().parent
RESULTADOS_DIR = BASE_DIR / "resultados_epc"
SQLITE_DB = RESULTADOS_DIR / "foton_epc_maestro.db"
C3D_DIR = RESULTADOS_DIR / "c3d"
FOTOS_DIR = RESULTADOS_DIR / "fotos_partes"
DIAGRAMAS_DIR = RESULTADOS_DIR / "diagramas"
DATA_MAESTRA_FILE = "DATA_MAESTRA.xlsx"


def conectar_pg():
    return psycopg2.connect(**PG_CONFIG)


def conectar_sqlite():
    if not SQLITE_DB.exists():
        return None
    return sqlite3.connect(f"file:{SQLITE_DB}?mode=ro", uri=True)


def solo_idioma_latino(txt: str) -> str:
    txt = (txt or "").strip()
    if "/" in txt and re.search(r"[\u3400-\u9fff]", txt):
        ultimo = txt.rsplit("/", 1)[-1].strip()
        if ultimo and not re.search(r"[\u3400-\u9fff]", ultimo):
            return ultimo
    return txt


def encontrar_ultimo_excel_epc() -> Optional[Path]:
    coincidencias = glob.glob(str(RESULTADOS_DIR / "epc_maestro_*.xlsx"))
    if not coincidencias:
        return None
    return Path(max(coincidencias, key=lambda p: Path(p).stat().st_mtime))


# ============================================================================
# PASO 1: ASEGURAR ESQUEMAS EN POSTGRESQL
# ============================================================================
def asegurar_esquemas(conn_pg):
    with conn_pg.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS catalogo_partes (
                codigo_vehiculo VARCHAR(100),
                rama TEXT,
                subgrupo TEXT,
                codigo_subgrupo VARCHAR(100),
                codigo_parte VARCHAR(100),
                nombre_parte TEXT,
                sub_subgrupo TEXT DEFAULT '',
                PRIMARY KEY (codigo_vehiculo, rama, subgrupo, codigo_parte)
            );
            CREATE TABLE IF NOT EXISTS vehiculos_vin (
                vin VARCHAR(50) PRIMARY KEY,
                codigo_vehiculo VARCHAR(100),
                marca VARCHAR(100),
                modelo_comercial VARCHAR(100),
                modelo_comercial_general VARCHAR(100),
                placa VARCHAR(50),
                ultima_actualizacion TEXT
            );
            CREATE TABLE IF NOT EXISTS diagramas_hojas (
                codigo_vehiculo VARCHAR(100),
                codigo_subgrupo VARCHAR(100),
                indice_hoja INTEGER,
                etiqueta_hoja TEXT,
                carpeta_c3d VARCHAR(150),
                revision VARCHAR(50),
                ruta_svg TEXT,
                ultima_actualizacion TEXT,
                PRIMARY KEY (codigo_vehiculo, codigo_subgrupo, indice_hoja)
            );
            CREATE TABLE IF NOT EXISTS diagramas_bom (
                codigo_vehiculo VARCHAR(100),
                codigo_subgrupo VARCHAR(100),
                map_number INTEGER,
                codigo_parte VARCHAR(100),
                nombre_parte TEXT,
                PRIMARY KEY (codigo_vehiculo, codigo_subgrupo, map_number)
            );
            CREATE TABLE IF NOT EXISTS fotos_partes_galeria (
                codigo_vehiculo VARCHAR(100),
                codigo_parte VARCHAR(100),
                indice_foto INTEGER,
                rama TEXT,
                subgrupo TEXT,
                ruta_foto TEXT,
                tamano_bytes BIGINT,
                ultima_actualizacion TEXT,
                PRIMARY KEY (codigo_vehiculo, codigo_parte, indice_foto)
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
            CREATE INDEX IF NOT EXISTS idx_cat_cod_veh ON catalogo_partes(codigo_vehiculo);
            CREATE INDEX IF NOT EXISTS idx_cat_cod_parte ON catalogo_partes(codigo_parte);
            CREATE INDEX IF NOT EXISTS idx_c3d_bom_query ON c3d_bom(codigo_vehiculo, carpeta, vistas);
            CREATE INDEX IF NOT EXISTS idx_c3d_bom_parte ON c3d_bom(codigo_parte);
            CREATE INDEX IF NOT EXISTS idx_c3d_bom_carpeta ON c3d_bom(carpeta);
        """)
    conn_pg.commit()


# ============================================================================
# PASO 2: INGESTA DE CATÁLOGO Y VINS DESDE EXCEL
# ============================================================================
def subir_catalogo_y_vins(conn_pg, ruta_excel_epc: Path, ruta_data_maestra: Optional[Path]):
    print(f"\n[1/6] Sincronizando catálogo desde: {ruta_excel_epc.name}...")
    df_cat = pd.read_excel(ruta_excel_epc, sheet_name="EPC Maestro", dtype=str).fillna("")
    df_cat["Código Vehículo"] = df_cat["Código Vehículo"].str.strip().str.upper()

    cur = conn_pg.cursor()
    df_partes = df_cat[df_cat["Estado"] != "ERROR_TIMEOUT"].copy()
    if "Sub-subgrupo" not in df_partes.columns:
        df_partes["Sub-subgrupo"] = ""

    partes_dedup = df_partes.drop_duplicates(
        subset=["Código Vehículo", "Rama", "Subgrupo", "Código Parte"]
    )[["Código Vehículo", "Rama", "Subgrupo", "Código Subgrupo", "Código Parte", "Nombre Parte", "Sub-subgrupo"]]

    filas_partes = list(partes_dedup.itertuples(index=False, name=None))
    execute_batch(cur, """
        INSERT INTO catalogo_partes (codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (codigo_vehiculo, rama, subgrupo, codigo_parte) DO UPDATE SET
            codigo_subgrupo = EXCLUDED.codigo_subgrupo,
            nombre_parte = EXCLUDED.nombre_parte,
            sub_subgrupo = EXCLUDED.sub_subgrupo;
    """, filas_partes, page_size=5000)
    conn_pg.commit()
    print(f"  [+] {len(filas_partes):,} repuestos insertados/actualizados en 'catalogo_partes'.")

    # Inserción de VINs extraídos del propio archivo de catálogo
    ts = datetime.now().isoformat(timespec="seconds")
    if "VIN" in df_cat.columns:
        df_vins_epc = df_cat[df_cat["VIN"].str.strip() != ""].drop_duplicates("VIN")
        vins_epc_list = []
        for _, r in df_vins_epc.iterrows():
            v_val = str(r["VIN"]).strip().upper()
            cv_val = str(r.get("Código Vehículo", "")).strip().upper()
            mc_val = str(r.get("Modelo Comercial", r.get("Marca", "FOTON"))).strip()
            vins_epc_list.append((v_val, cv_val, mc_val, mc_val, "", ts))

        if vins_epc_list:
            execute_batch(cur, """
                INSERT INTO vehiculos_vin (vin, codigo_vehiculo, marca, modelo_comercial, placa, ultima_actualizacion)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (vin) DO UPDATE SET
                    codigo_vehiculo = EXCLUDED.codigo_vehiculo,
                    marca = EXCLUDED.marca,
                    modelo_comercial = EXCLUDED.modelo_comercial,
                    ultima_actualizacion = EXCLUDED.ultima_actualizacion;
            """, vins_epc_list, page_size=5000)
            conn_pg.commit()
            print(f"  [+] {len(vins_epc_list):,} VINs cargados desde {ruta_excel_epc.name}.")

    # Inserción complementaria desde DATA_MAESTRA.xlsx si existe
    if ruta_data_maestra and ruta_data_maestra.exists():
        try:
            try:
                df_dm = pd.read_excel(ruta_data_maestra, sheet_name="DATA_MAESTRA", dtype=str)
            except Exception:
                df_dm = pd.read_excel(ruta_data_maestra, dtype=str)

            df_dm = df_dm.fillna("")
            df_dm.columns = [str(c).strip() for c in df_dm.columns]
            cols_lower = {c.lower(): c for c in df_dm.columns}

            col_vin = None
            for cand in ["vin", "serie chasis", "chasis", "nro_chasis", "numero chasis", "serie_chasis", "nro chasis"]:
                if cand in cols_lower:
                    col_vin = cols_lower[cand]
                    break

            if col_vin:
                col_cv = None
                for cand in ["código vehículo", "codigo vehiculo", "codigo_vehiculo", "código_vehículo", "wholevehiclecode"]:
                    if cand in cols_lower:
                        col_cv = cols_lower[cand]
                        break

                col_placa = None
                for cand in ["placa_vehicular", "placa vehicular", "placa", "placas"]:
                    if cand in cols_lower:
                        col_placa = cols_lower[cand]
                        break

                col_com = None
                for cand in ["modelo_comercial", "modelo comercial", "marca", "modelo"]:
                    if cand in cols_lower:
                        col_com = cols_lower[cand]
                        break

                vins_lista = []
                for _, r in df_dm.drop_duplicates(col_vin).iterrows():
                    vin_val = str(r[col_vin]).strip().upper()
                    if vin_val:
                        cv_val = str(r[col_cv]).strip().upper() if col_cv else ""
                        com_val = str(r[col_com]).strip() if col_com else "FOTON"
                        placa_val = str(r[col_placa]).strip().upper() if col_placa else ""
                        vins_lista.append((vin_val, cv_val, com_val, com_val, placa_val, ts))

                if vins_lista:
                    execute_batch(cur, """
                        INSERT INTO vehiculos_vin (vin, codigo_vehiculo, marca, modelo_comercial, placa, ultima_actualizacion)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (vin) DO UPDATE SET
                            codigo_vehiculo = CASE WHEN EXCLUDED.codigo_vehiculo <> '' THEN EXCLUDED.codigo_vehiculo ELSE vehiculos_vin.codigo_vehiculo END,
                            marca = EXCLUDED.marca,
                            modelo_comercial = EXCLUDED.modelo_comercial,
                            placa = EXCLUDED.placa,
                            ultima_actualizacion = EXCLUDED.ultima_actualizacion;
                    """, vins_lista, page_size=5000)
                    conn_pg.commit()
                    print(f"  [+] {len(vins_lista):,} VINs actualizados con placas desde {ruta_data_maestra.name}.")
            else:
                print(f"  [AVISO] No se detectó columna de VIN en {ruta_data_maestra.name}. Se mantuvieron los VINs del catálogo.")
        except Exception as e_dm:
            print(f"  [AVISO] Se omitió lectura de DATA_MAESTRA.xlsx: {e_dm}")


# ============================================================================
# PASO 3: TRASLADAR DIAGRAMAS Y HOJAS DESDE SQLITE
# ============================================================================
def migrar_desde_sqlite(conn_sq, conn_pg):
    if not conn_sq:
        print("\n[2/6] No hay foton_epc_maestro.db; omitiendo migración desde SQLite.")
        return

    print("\n[2/6] Sincronizando tablas generadas por scripts 15 y 19 (SQLite -> PostgreSQL)...")
    cur_sq = conn_sq.cursor()
    cur_pg = conn_pg.cursor()

    # 1. diagramas_hojas
    try:
        cur_sq.execute("SELECT codigo_vehiculo, codigo_subgrupo, indice_hoja, etiqueta_hoja, carpeta_c3d, revision, ruta_svg, ultima_actualizacion FROM diagramas_hojas")
        filas = cur_sq.fetchall()
        if filas:
            execute_batch(cur_pg, """
                INSERT INTO diagramas_hojas (codigo_vehiculo, codigo_subgrupo, indice_hoja, etiqueta_hoja, carpeta_c3d, revision, ruta_svg, ultima_actualizacion)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (codigo_vehiculo, codigo_subgrupo, indice_hoja) DO UPDATE SET
                    etiqueta_hoja = EXCLUDED.etiqueta_hoja,
                    ruta_svg = EXCLUDED.ruta_svg,
                    ultima_actualizacion = EXCLUDED.ultima_actualizacion;
            """, filas, page_size=5000)
            conn_pg.commit()
            print(f"  [+] {len(filas):,} registros transferidos a 'diagramas_hojas'.")
    except Exception:
        pass

    # 2. diagramas_bom
    try:
        cur_sq.execute("SELECT codigo_vehiculo, codigo_subgrupo, map_number, codigo_parte, nombre_parte FROM diagramas_bom")
        filas = cur_sq.fetchall()
        if filas:
            execute_batch(cur_pg, """
                INSERT INTO diagramas_bom (codigo_vehiculo, codigo_subgrupo, map_number, codigo_parte, nombre_parte)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (codigo_vehiculo, codigo_subgrupo, map_number) DO UPDATE SET
                    codigo_parte = EXCLUDED.codigo_parte,
                    nombre_parte = EXCLUDED.nombre_parte;
            """, filas, page_size=5000)
            conn_pg.commit()
            print(f"  [+] {len(filas):,} despieces transferidos a 'diagramas_bom'.")
    except Exception:
        pass

    # 3. fotos_partes_galeria
    try:
        cur_sq.execute("SELECT codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion FROM fotos_partes_galeria")
        filas = cur_sq.fetchall()
        if filas:
            execute_batch(cur_pg, """
                INSERT INTO fotos_partes_galeria (codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (codigo_vehiculo, codigo_parte, indice_foto) DO UPDATE SET
                    ruta_foto = EXCLUDED.ruta_foto,
                    tamano_bytes = EXCLUDED.tamano_bytes,
                    ultima_actualizacion = EXCLUDED.ultima_actualizacion;
            """, filas, page_size=5000)
            conn_pg.commit()
            print(f"  [+] {len(filas):,} fotos registradas desde SQLite a 'fotos_partes_galeria'.")
    except Exception:
        pass


# ============================================================================
# PASO 4: REGISTRAR CARPETAS C3D FÍSICAS (c3d_paquetes y c3d_hojas)
# ============================================================================
def registrar_carpetas_c3d(conn_pg):
    print("\n[3/6] Escaneando paquetes C3D en disco...")
    if not C3D_DIR.exists():
        return

    cur = conn_pg.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT carpeta FROM c3d_paquetes")
    existentes = {r['carpeta'] for r in cur.fetchall()}

    cur.execute("SELECT DISTINCT codigo_subgrupo, codigo_vehiculo, rama FROM catalogo_partes")
    mapa_sub = {r['codigo_subgrupo']: (r['codigo_vehiculo'], r['rama']) for r in cur.fetchall() if r['codigo_subgrupo']}

    nuevos_paquetes = []
    nuevas_hojas = []

    for c_dir in [d for d in C3D_DIR.iterdir() if d.is_dir() and d.name.startswith("C3D_")]:
        nombre = c_dir.name
        m = re.match(r"C3D_([A-Za-z0-9]+)", nombre)
        part_id = m.group(1) if m else nombre

        cod_veh, rama = mapa_sub.get(part_id, ("", "General"))
        xmls = list(c_dir.glob("*.interactivity.xml")) or list(c_dir.glob("*.xml"))
        ruta_xml = str(xmls[0].relative_to(RESULTADOS_DIR)) if xmls else ""

        if nombre not in existentes:
            nuevos_paquetes.append((cod_veh, nombre, part_id, rama, ruta_xml))

        titulos_hojas = {}
        if xmls:
            try:
                tree = ET.parse(str(xmls[0]))
                for v in tree.iter('view'):
                    vid = v.attrib.get('id') or v.attrib.get('stepid')
                    desc = v.find('description')
                    if vid and desc is not None and desc.text:
                        titulos_hojas[vid] = desc.text.strip()
            except Exception:
                pass

        for idx, svg_path in enumerate(sorted(list(c_dir.glob("*.svg")))):
            view_id = f"view_{idx}"
            raw_t = titulos_hojas.get(view_id, f"Sheet {idx + 1}")
            t_zh, t_en = raw_t, solo_idioma_latino(raw_t) or f"Sheet {idx + 1}"
            if '/' in raw_t:
                p = raw_t.split('/', 1)
                t_zh, t_en = p[0].strip(), p[1].strip()

            rel_svg = str(svg_path.relative_to(RESULTADOS_DIR)).replace("\\", "/")
            nuevas_hojas.append((cod_veh, nombre, view_id, idx, t_en, t_zh, rel_svg))

    cur_ins = conn_pg.cursor()
    if nuevos_paquetes:
        execute_batch(cur_ins, """
            INSERT INTO c3d_paquetes (codigo_vehiculo, carpeta, part_id, rama, xml)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING;
        """, nuevos_paquetes)
        print(f"  [+] {len(nuevos_paquetes):,} paquetes agregados a 'c3d_paquetes'.")

    if nuevas_hojas:
        execute_batch(cur_ins, """
            INSERT INTO c3d_hojas (codigo_vehiculo, carpeta, view_id, indice, titulo_en, titulo_zh, ruta_svg)
            VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING;
        """, nuevas_hojas)
        print(f"  [+] {len(nuevas_hojas):,} láminas técnicas agregadas a 'c3d_hojas'.")
    conn_pg.commit()


# ============================================================================
# PASO 5: EXTRAER LÁMINAS Y GLOBOS C3D (c3d_bom)
# ============================================================================
def sincronizar_c3d_bom(conn_pg):
    print("\n[4/6] Verificando despiece de láminas en 'c3d_bom'...")
    cur = conn_pg.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT DISTINCT carpeta FROM c3d_bom")
    procesadas = {r['carpeta'] for r in cur.fetchall()}

    cur.execute("SELECT codigo_vehiculo, carpeta FROM c3d_paquetes")
    pendientes = [p for p in cur.fetchall() if p['carpeta'] not in procesadas]

    if not pendientes:
        print("  [*] 'c3d_bom' se encuentra al día con todas las carpetas.")
        return

    print(f"  -> Extrayendo piezas de {len(pendientes):,} paquetes nuevos...")
    cur_ins = conn_pg.cursor()
    filas_lote = []
    total = 0

    for p in pendientes:
        c_dir = C3D_DIR / p['carpeta']
        if not c_dir.exists():
            continue
        xmls = list(c_dir.glob("*.interactivity.xml")) or list(c_dir.glob("*.xml"))
        if not xmls:
            continue

        try:
            tree = ET.parse(str(xmls[0]))
            root = tree.getroot()

            ref_to_views = {}
            for view in root.iter():
                vtag = view.tag.split('}')[-1].lower()
                if vtag in ('view', 'sheet'):
                    vid = view.attrib.get('id') or view.attrib.get('stepid') or 'view_0'
                    for ref_item in view.iter():
                        rtag = ref_item.tag.split('}')[-1].lower()
                        if rtag in ('refitem', 'callout', 'hotspot'):
                            rid = ref_item.attrib.get('ref') or ref_item.attrib.get('item') or ref_item.attrib.get('id')
                            if rid:
                                ref_to_views.setdefault(rid, []).append(vid)

            col_map = {'globo': 1, 'part_no': 3, 'name': 4, 'qty': 7}
            rows = list(root.iter('row'))
            for r in rows:
                entries = r.findall('entry')
                for i, e in enumerate(entries):
                    cid = (e.attrib.get('column-id') or '').upper()
                    txt = ''.join(e.itertext()).strip().upper()
                    if any(k in cid or k in txt for k in ('PARTNUMBER', 'PARTS NO', '图号')):
                        col_map['part_no'] = i
                    elif any(k in cid or k in txt for k in ('ITEM', 'NO.', '序号')) and 'EPC' not in txt:
                        col_map['globo'] = i
                    elif any(k in cid or k in txt for k in ('QTY', '数量')):
                        col_map['qty'] = i
                    elif any(k in txt for k in ('NAME', '名称', 'DESC')):
                        col_map['name'] = i
                if len(entries) > 3:
                    break

            idx_emergencia = 1
            for r in rows:
                entries = r.findall('entry')
                if not entries or len(entries) <= max(col_map.values()):
                    continue

                part_no = ''.join(entries[col_map['part_no']].itertext()).strip()
                if not part_no or any(h in part_no.upper() for h in ('PARTS NO', '图号', 'PART NUMBER')):
                    continue

                globo = re.sub(r'[^0-9A-Za-z]', '', ''.join(entries[col_map['globo']].itertext()).strip())
                raw_name = ''.join(entries[col_map['name']].itertext()).strip()
                qty = ''.join(entries[col_map['qty']].itertext()).strip() or '1'
                ref_id = r.attrib.get('refItem') or r.attrib.get('id')

                views = ref_to_views.get(ref_id, [])
                if not views:
                    if globo:
                        views = ['view_0']
                    else:
                        continue

                nombre_zh, nombre_en = raw_name, solo_idioma_latino(raw_name) or part_no
                if '/' in raw_name:
                    partes = raw_name.split('/', 1)
                    nombre_zh, nombre_en = partes[0].strip(), partes[1].strip()

                if not globo:
                    globo = str(idx_emergencia)
                    idx_emergencia += 1

                for v in views:
                    total += 1
                    filas_lote.append((
                        p['codigo_vehiculo'], p['carpeta'], total, v, globo,
                        part_no, nombre_zh, nombre_en, '2', qty, 'A'
                    ))

            if len(filas_lote) >= 5000:
                execute_batch(cur_ins, """
                    INSERT INTO c3d_bom (codigo_vehiculo, carpeta, seq, vistas, globo, codigo_parte, nombre_zh, nombre_en, nivel, cantidad, rev)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                """, filas_lote, page_size=5000)
                conn_pg.commit()
                filas_lote = []
        except Exception:
            continue

    if filas_lote:
        execute_batch(cur_ins, """
            INSERT INTO c3d_bom (codigo_vehiculo, carpeta, seq, vistas, globo, codigo_parte, nombre_zh, nombre_en, nivel, cantidad, rev)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
        """, filas_lote, page_size=5000)
        conn_pg.commit()

    cur_ins.execute("""
        UPDATE c3d_bom b
        SET nombre_en = cp.nombre_parte
        FROM catalogo_partes cp
        WHERE b.codigo_parte = cp.codigo_parte
          AND cp.nombre_parte IS NOT NULL AND cp.nombre_parte <> ''
          AND (b.nombre_en = b.codigo_parte OR b.nombre_en ~ '[\u3400-\u9fff]');
    """)
    conn_pg.commit()
    print(f"  [+] {total:,} registros indexados en 'c3d_bom'.")


# ============================================================================
# PASO 6: CONCILIAR FOTOS FÍSICAS Y RECONSTRUIR BUSCADOR
# ============================================================================
def conciliar_fotos_y_buscador(conn_pg):
    print("\n[5/6] Conciliando fotos físicas adicionales en disco...")
    if FOTOS_DIR.exists():
        cur = conn_pg.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT ruta_foto FROM fotos_partes_galeria")
        registradas = {r['ruta_foto'].replace('\\', '/') for r in cur.fetchall()}

        cur.execute("SELECT DISTINCT codigo_parte, rama, codigo_vehiculo FROM catalogo_partes WHERE codigo_parte <> ''")
        mapa_partes = {r['codigo_parte']: (r['rama'], r['codigo_vehiculo']) for r in cur.fetchall()}

        nuevas_fotos = []
        patron = re.compile(r"^([A-Za-z0-9._\-]+?)(?:_(\d+))?\.(?:jpg|jpeg|png|webp)$", re.I)
        ts = datetime.now().isoformat(timespec="seconds")

        for f_path in FOTOS_DIR.rglob("*"):
            if f_path.is_file() and f_path.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp'):
                rel_path = str(f_path.relative_to(RESULTADOS_DIR)).replace('\\', '/')
                if rel_path in registradas:
                    continue

                m = patron.match(f_path.name)
                if not m:
                    continue

                codigo_parte = m.group(1).strip()
                indice = int(m.group(2)) if m.group(2) else 1
                info = mapa_partes.get(codigo_parte, ("General", f_path.parent.name))
                nuevas_fotos.append((info[1], codigo_parte, indice, info[0], "(disco)", rel_path, f_path.stat().st_size, ts))

        if nuevas_fotos:
            execute_batch(conn_pg.cursor(), """
                INSERT INTO fotos_partes_galeria (codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING;
            """, nuevas_fotos, page_size=2000)
            conn_pg.commit()
            print(f"  [+] {len(nuevas_fotos):,} fotos físicas nuevas vinculadas.")

    print("\n[6/6] Reconstruyendo motor de búsqueda...")
    try:
        from app import construir_buscador
        with conn_pg.cursor() as cur:
            construir_buscador(cur)
            conn_pg.commit()
        print("  [+] Índices de texto y modelos actualizados.")
    except Exception as e:
        print(f"  [-] Error actualizando buscador: {e}")


# ============================================================================
# EJECUCIÓN PRINCIPAL
# ============================================================================
def main():
    print("=" * 70)
    print("INGESTA INTEGRAL DEFINITIVA -> POSTGRESQL (EPC FOTON)")
    print("=" * 70)

    excel_epc = encontrar_ultimo_excel_epc()
    if not excel_epc:
        print("[ERROR] No se encontró ningún archivo epc_maestro_*.xlsx en resultados_epc/.")
        sys.exit(1)

    ruta_dm = BASE_DIR / DATA_MAESTRA_FILE
    if not ruta_dm.exists():
        ruta_dm = RESULTADOS_DIR / DATA_MAESTRA_FILE

    conn_pg = conectar_pg()
    conn_sq = conectar_sqlite()

    try:
        asegurar_esquemas(conn_pg)
        subir_catalogo_y_vins(conn_pg, excel_epc, ruta_dm if ruta_dm.exists() else None)
        migrar_desde_sqlite(conn_sq, conn_pg)
        registrar_carpetas_c3d(conn_pg)
        sincronizar_c3d_bom(conn_pg)
        conciliar_fotos_y_buscador(conn_pg)
        print("\n" + "=" * 70)
        print("✅ REPOSITORIO ACTUALIZADO Y LISTO EN POSTGRESQL")
        print("=" * 70)
    finally:
        if conn_sq:
            conn_sq.close()
        conn_pg.close()


if __name__ == "__main__":
    main()