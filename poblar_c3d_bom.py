import os
import re
import sys
import psycopg2
from psycopg2.extras import execute_batch, RealDictCursor
import xml.etree.ElementTree as ET
from pathlib import Path

# ==========================================
# CONFIGURACIÓN POSTGRESQL
# ==========================================
PG_CONFIG = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "database": os.environ.get("PG_DATABASE", "DB_MINIMARKET"),
    "user": os.environ.get("PG_USER", "postgres"),
    "password": os.environ.get("PG_PASSWORD", "1234"),
    "port": int(os.environ.get("PG_PORT", 5432)),
}

BASE_DIR = Path(__file__).resolve().parent

def resolver_directorio_c3d():
    candidatos = [
        BASE_DIR / "resultados_epc" / "c3d",
        Path.home() / "OneDrive - CIBERTEC" / "Escritorio" / "EPC_FOTON" / "resultados_epc" / "c3d",
        Path.home() / "OneDrive" / "Escritorio" / "EPC_FOTON" / "resultados_epc" / "c3d",
        Path(r"C:\Users\EDSON\OneDrive - CIBERTEC\Escritorio\EPC_FOTON\resultados_epc\c3d")
    ]
    for c in candidatos:
        if c.exists() and c.is_dir():
            return c
    return None

def conectar_pg():
    return psycopg2.connect(**PG_CONFIG)

def solo_idioma_latino(txt: str) -> str:
    txt = (txt or "").strip()
    if "/" in txt and re.search(r"[\u3400-\u9fff]", txt):
        ultimo = txt.rsplit("/", 1)[-1].strip()
        if ultimo and not re.search(r"[\u3400-\u9fff]", ultimo):
            return ultimo
    return txt

def parsear_ipc_foton(xml_path):
    """
    Parser nativo para Cortona3D IPC de FOTON:
    1. Mapea qué refItem pertenece a qué lámina (<view id="view_X">).
    2. Identifica dinámicamente las columnas de la tabla (ITEM, PARTNUMBER, NAME, QTY).
    3. Extrae las piezas y las vincula con su lámina correspondiente.
    """
    items_extraidos = []
    try:
        tree = ET.parse(str(xml_path))
        root = tree.getroot()

        # 1. Mapear vistas a refItems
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

        # 2. Localizar la fila de encabezado y mapear índices de columnas
        col_map = {'globo': 1, 'part_no': 3, 'name': 4, 'qty': 7}
        rows = list(root.iter('row'))
        
        for r in rows:
            entries = r.findall('entry')
            has_header = False
            for i, e in enumerate(entries):
                cid = (e.attrib.get('column-id') or '').upper()
                txt = ''.join(e.itertext()).strip().upper()
                if any(k in cid or k in txt for k in ('PARTNUMBER', 'PARTS NO', 'PARTS_NO', '图号', 'PART_NO')):
                    col_map['part_no'] = i
                    has_header = True
                elif any(k in cid or k in txt for k in ('ITEM', 'NO.', '序号')) and 'EPC' not in txt and 'EPC' not in cid:
                    col_map['globo'] = i
                    has_header = True
                elif any(k in cid or k in txt for k in ('QTY', '数量')):
                    col_map['qty'] = i
                    has_header = True
                elif any(k in txt for k in ('NAME', '名称', 'DESCRIPTION', 'DESC')):
                    col_map['name'] = i
                    has_header = True
            if has_header:
                break

        # 3. Extraer cada fila de despiece
        idx_emergencia = 1
        for r in rows:
            entries = r.findall('entry')
            if not entries or len(entries) <= max(col_map.values()):
                continue

            part_no = ''.join(entries[col_map['part_no']].itertext()).strip()
            # Omitir filas vacías o de encabezado
            if not part_no or any(h in part_no.upper() for h in ('PARTS NO', '图号', 'PART NUMBER', 'PARTNUMBER')):
                continue

            globo = ''.join(entries[col_map['globo']].itertext()).strip()
            raw_name = ''.join(entries[col_map['name']].itertext()).strip()
            qty = ''.join(entries[col_map['qty']].itertext()).strip() or '1'

            ref_id = r.attrib.get('refItem') or r.attrib.get('refitem') or r.attrib.get('id')
            views = ref_to_views.get(ref_id, [])

            # Si la fila no tiene vista específica asociada
            if not views:
                if globo:
                    views = ['view_0']
                else:
                    # Es el título del ensamble general (no va en la tabla de globos del plano)
                    continue

            # Separar nombres chino / latino si vienen combinados
            nombre_zh = raw_name
            nombre_en = solo_idioma_latino(raw_name) or part_no
            if '/' in raw_name:
                partes_nom = raw_name.split('/', 1)
                nombre_zh = partes_nom[0].strip()
                nombre_en = partes_nom[1].strip()

            globo_final = re.sub(r'[^0-9A-Za-z]', '', globo)
            if not globo_final:
                globo_final = str(idx_emergencia)
                idx_emergencia += 1

            for v in views:
                items_extraidos.append({
                    'vistas': v,
                    'globo': globo_final,
                    'codigo_parte': part_no,
                    'nombre_zh': nombre_zh,
                    'nombre_en': nombre_en,
                    'cantidad': qty
                })

    except Exception as e:
        pass

    return items_extraidos

def main():
    try:
        conn = conectar_pg()
    except Exception as e:
        print(f"[ERROR CONEXION POSTGRESQL]: {e}")
        sys.exit(1)

    c3d_dir = resolver_directorio_c3d()
    if not c3d_dir:
        print("[ERROR] No se pudo localizar la carpeta resultados_epc/c3d/")
        sys.exit(1)

    print(f"[*] Directorio de planos C3D: {c3d_dir}")

    with conn.cursor() as cur:
        print("[1/3] Creando tabla relacional c3d_bom...")
        cur.execute("""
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
            CREATE INDEX IF NOT EXISTS idx_c3d_bom_query ON c3d_bom (codigo_vehiculo, carpeta, vistas);
            CREATE INDEX IF NOT EXISTS idx_c3d_bom_parte ON c3d_bom (codigo_parte);
            CREATE INDEX IF NOT EXISTS idx_c3d_bom_carpeta ON c3d_bom (carpeta);
            TRUNCATE TABLE c3d_bom RESTART IDENTITY;
        """)
    conn.commit()

    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT codigo_vehiculo, carpeta FROM c3d_paquetes")
    paquetes = cur.fetchall()
    print(f"[2/3] Procesando {len(paquetes):,} paquetes IPC...")

    insert_sql = """
        INSERT INTO c3d_bom (
            codigo_vehiculo, carpeta, seq, vistas, globo, 
            codigo_parte, nombre_zh, nombre_en, nivel, cantidad, rev
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    cur_ins = conn.cursor()
    filas_lote = []
    total_insertados = 0
    seq_global = 0

    for p in paquetes:
        cv = p['codigo_vehiculo']
        carpeta = p['carpeta']
        carpeta_path = c3d_dir / carpeta

        if not carpeta_path.exists():
            continue

        xmls = list(carpeta_path.glob("*.interactivity.xml")) or list(carpeta_path.glob("*.xml"))
        for xf in xmls:
            items = parsear_ipc_foton(xf)
            for it in items:
                seq_global += 1
                filas_lote.append((
                    cv, carpeta, seq_global, it['vistas'], it['globo'],
                    it['codigo_parte'], it['nombre_zh'], it['nombre_en'],
                    '2', it['cantidad'], 'A'
                ))

                if len(filas_lote) >= 5000:
                    execute_batch(cur_ins, insert_sql, filas_lote, page_size=5000)
                    conn.commit()
                    total_insertados += len(filas_lote)
                    print(f"    -> {total_insertados:,} piezas OEM vinculadas a láminas...")
                    filas_lote = []

    if filas_lote:
        execute_batch(cur_ins, insert_sql, filas_lote, page_size=5000)
        conn.commit()
        total_insertados += len(filas_lote)

    # 3. Enriquecer con descripciones oficiales en español de catalogo_partes
    print("[3/3] Sincronizando descripciones oficiales en español...")
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE c3d_bom b
            SET nombre_en = cp.nombre_parte
            FROM catalogo_partes cp
            WHERE b.codigo_parte = cp.codigo_parte
              AND cp.nombre_parte IS NOT NULL 
              AND cp.nombre_parte <> ''
              AND (b.nombre_en = b.codigo_parte OR b.nombre_en ~ '[\u3400-\u9fff]');
        """)
        conn.commit()

        cur.execute("SELECT COUNT(*) FROM c3d_bom")
        total = cur.fetchone()[0]
        cur.execute("SELECT COUNT(DISTINCT vistas) FROM c3d_bom")
        vistas = cur.fetchone()[0]
        cur.execute("SELECT COUNT(DISTINCT codigo_parte) FROM c3d_bom")
        partes_unicas = cur.fetchone()[0]

        print("\n" + "="*50)
        print("BASE RELACIONAL DE DESPIECE LISTA:")
        print(f"Total registros cargados en c3d_bom: {total:,}")
        print(f"Piezas OEM únicas vinculadas: {partes_unicas:,}")
        print(f"Láminas técnicas (vistas) activas: {vistas:,}")
        print("="*50)

    conn.close()

if __name__ == '__main__':
    main()