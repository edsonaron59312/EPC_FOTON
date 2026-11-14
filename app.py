from __future__ import annotations
from dotenv import load_dotenv
load_dotenv()

import os
from pathlib import Path
import re
import sys
import threading
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from flask import Flask, jsonify, render_template, request, send_from_directory
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from google import genai
from google.genai import types

BASE_DIR = Path(__file__).resolve().parent

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)

# ============================================================================
# RESOLUCIÓN INTELIGENTE DE CARPETAS DE IMÁGENES Y DIAGRAMAS
# ============================================================================
def resolver_directorio_epc():
    candidatos = [
        BASE_DIR / "resultados_epc",
        BASE_DIR.parent / "resultados_epc",
        Path.home() / "OneDrive - CIBERTEC" / "Escritorio" / "resultados_epc",
        Path.home() / "OneDrive" / "Escritorio" / "resultados_epc",
        Path.home() / "Desktop" / "resultados_epc",
        Path("C:/Users/EDSON/OneDrive - CIBERTEC/Escritorio/resultados_epc"),
        Path("C:/Users/EDSON/OneDrive - CIBERTEC/Escritorio/EPC_FOTON/resultados_epc"),
    ]
    for c in candidatos:
        if c.exists() and c.is_dir():
            return c
    return BASE_DIR / "resultados_epc"

RESULTADOS_DIR = resolver_directorio_epc()
DIAGRAMAS_DIR = RESULTADOS_DIR / "diagramas"
FOTOS_PARTES_DIR = RESULTADOS_DIR / "fotos_partes"
C3D_DIR = RESULTADOS_DIR / "c3d"

print(f"[STORAGE] Repositorio multimedia activo en: {RESULTADOS_DIR}", flush=True)

# ============================================================================
# CONFIGURACIÓN Y POOL DE CONEXIONES POSTGRESQL MULTIHILO
# ============================================================================
PG_CONFIG = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "database": os.environ.get("PG_DATABASE", "DB_MINIMARKET"),
    "user": os.environ.get("PG_USER", "postgres"),
    "password": os.environ.get("PG_PASSWORD", "1234"),
    "port": int(os.environ.get("PG_PORT", 5432)),
}

_db_url = os.environ.get('NEON_DATABASE_URL') or os.environ.get('DATABASE_URL')
if _db_url:
    _db_url = _db_url.replace('&channel_binding=require', '')
    pg_pool = psycopg2.pool.ThreadedConnectionPool(minconn=1, maxconn=15, dsn=_db_url)
else:
    pg_pool = psycopg2.pool.ThreadedConnectionPool(minconn=2, maxconn=25, **PG_CONFIG)

INCLUIR_PLACAS = False
FILTRO_VIN = "1=1" if INCLUIR_PLACAS else "LENGTH(vin) = 17"
FILTRO_VIN_V = "1=1" if INCLUIR_PLACAS else "LENGTH(v.vin) = 17"

_NIVEL_CON_CODIGO = re.compile(r"^(.*?)\(([A-Za-z0-9][A-Za-z0-9._\-]{4,})\)\s*$")
_CJK = re.compile(r"[\u3400-\u9fff]")


@contextmanager
def get_db():
    conn = pg_pool.getconn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pg_pool.putconn(conn)


# ============================================================================
# UTILITARIOS DE CATÁLOGO Y PARSEO DE BOM
# ============================================================================
def tabla_existe(cur, nombre: str) -> bool:
    cur.execute("""
        SELECT 1 FROM information_schema.tables 
        WHERE table_schema = 'public' AND table_name = %s
    """, (nombre.lower(),))
    return cur.fetchone() is not None


def tiene_columna(cur, tabla: str, columna: str) -> bool:
    cur.execute("""
        SELECT 1 FROM information_schema.columns 
        WHERE table_schema = 'public' AND table_name = %s AND column_name = %s
    """, (tabla.lower(), columna.lower()))
    return cur.fetchone() is not None


def partir_nivel(texto: str):
    base = (texto or "").split("<", 1)[0].strip()
    m = _NIVEL_CON_CODIGO.match(base)
    if m and any(ch.isdigit() for ch in m.group(2)):
        return (m.group(1).strip() or base), m.group(2)
    return base, None


def solo_idioma_latino(txt: str) -> str:
    txt = (txt or "").strip()
    if "/" in txt and _CJK.search(txt):
        ultimo = txt.rsplit("/", 1)[-1].strip()
        if ultimo and not _CJK.search(ultimo):
            return ultimo
    return txt


def normalizar_codigo(texto: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (texto or "").upper())


def extraer_bom_de_xml_foton(xml_source, view_filtro=""):
    """
    Parsea la estructura XML de FOTON C3D filtrando por view_id.
    Soporta XML en string o lectura directa desde archivo físico en disco.
    """
    if not xml_source:
        return []

    items = []
    try:
        if isinstance(xml_source, (str, bytes)) and (str(xml_source).strip().startswith("<")):
            xml_bytes = xml_source.encode('utf-8', errors='ignore') if isinstance(xml_source, str) else xml_source
            root = ET.fromstring(xml_bytes)
        elif Path(str(xml_source)).is_file():
            tree = ET.parse(str(xml_source))
            root = tree.getroot()
        else:
            return []

        vf = (view_filtro or "").strip().lower()
        vf_num = re.sub(r'[^0-9]', '', vf)

        for el in root.iter():
            attrs = {k.lower(): (v or '').strip() for k, v in el.attrib.items()}
            
            part_no = (
                attrs.get('part_no') or attrs.get('partno') or attrs.get('part_number') or 
                attrs.get('partnumber') or attrs.get('code') or attrs.get('part_id')
            )
            
            if part_no and len(part_no) >= 3 and any(c.isalnum() for c in part_no):
                callout = (
                    attrs.get('callout') or attrs.get('map_no') or attrs.get('mapno') or 
                    attrs.get('item_no') or attrs.get('itemno') or attrs.get('pos') or 
                    attrs.get('id') or attrs.get('index') or attrs.get('globo') or ''
                )
                
                vistas = (
                    attrs.get('vistas') or attrs.get('views') or attrs.get('view_id') or 
                    attrs.get('view') or attrs.get('sheet') or ''
                ).lower()
                
                if not vistas:
                    parent_id = el.attrib.get('id') or ''
                    vistas = parent_id.lower()

                part_name = (
                    attrs.get('part_name') or attrs.get('partname') or attrs.get('name') or 
                    attrs.get('name_en') or attrs.get('name_zh') or attrs.get('desc') or ''
                )
                qty = attrs.get('qty') or attrs.get('quantity') or attrs.get('count') or '1'

                c_clean = re.sub(r'[^0-9A-Za-z]', '', str(callout))

                coincide = False
                if not vf:
                    coincide = True
                elif not vistas:
                    coincide = True
                elif vf in vistas or (vf_num and vf_num in re.findall(r'\b\d+\b', vistas)):
                    coincide = True

                if coincide:
                    items.append({
                        'callout': c_clean if c_clean else str(len(items) + 1),
                        'codigo_parte': part_no,
                        'nombre_parte': solo_idioma_latino(part_name) or part_no,
                        'cantidad': qty,
                        'view_id': vistas
                    })
    except Exception as e:
        print(f"[ERROR PARSER XML C3D]: {e}", flush=True)

    def sort_key(x):
        c = x.get('callout', '')
        return int(c) if c.isdigit() else 9999

    items.sort(key=sort_key)
    return items


def _normalizar_lista_bom(rows_dict: list[dict], con_foto: set[str] | None = None) -> list[dict]:
    salida = []
    for r in rows_dict:
        callout = str(r.get('callout') or r.get('globo') or '')
        cod = r.get('codigo_parte') or r.get('codigo') or ''
        nom = r.get('nombre_parte') or r.get('nombre') or cod
        cant = str(r.get('cantidad') or '1')
        v_raw = r.get('view_id') or r.get('vistas') or 'view_0'
        if isinstance(v_raw, list):
            vistas_list = v_raw
            view_str = ",".join(v_raw)
        else:
            view_str = str(v_raw)
            vistas_list = [x.strip() for x in view_str.split(",") if x.strip()] or ['view_0']
        salida.append({
            'callout': callout,
            'globo': callout,
            'codigo_parte': cod,
            'codigo': cod,
            'nombre_parte': nom,
            'nombre': nom,
            'nombre_en': nom,
            'cantidad': cant,
            'nivel': str(r.get('nivel') or '2'),
            'rev': str(r.get('rev') or 'A'),
            'view_id': view_str,
            'vistas': vistas_list,
            'tiene_foto': bool(con_foto and cod in con_foto),
        })
    return salida


def obtener_bom_subgrupo(cur, codigo: str, cv: str = "", view_id: str = "") -> list[dict]:
    """
    Obtiene la lista de piezas filtrada por lámina consultando en orden:
    1. Tabla c3d_bom (si existe en PostgreSQL).
    2. Columna XML de c3d_paquetes.
    3. Archivo .xml físico en el directorio de resultados_epc/c3d/<carpeta>/.
    4. Tabla diagramas_bom.
    5. Fallback: catalogo_partes.
    """
    v_clean = (view_id or "").strip()

    # 1. Intentar consulta si la tabla c3d_bom existe
    if tabla_existe(cur, "c3d_bom") and tabla_existe(cur, "c3d_paquetes"):
        filtro_cv = " AND b.codigo_vehiculo = %s" if cv else ""
        if v_clean:
            cur.execute(f"""
                SELECT COALESCE(NULLIF(b.globo, ''), b.seq::text) AS callout, 
                       b.codigo_parte, 
                       COALESCE(NULLIF(b.nombre_en, ''), b.nombre_zh) AS nombre_parte,
                       COALESCE(NULLIF(b.cantidad, ''), '1') AS cantidad,
                       b.vistas AS view_id
                FROM c3d_bom b
                JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                WHERE (p.part_id = %s OR p.carpeta LIKE '%%' || %s || '%%')
                  {filtro_cv}
                  AND (
                      b.vistas = %s 
                      OR b.vistas LIKE %s 
                      OR b.vistas LIKE %s 
                      OR b.vistas LIKE %s
                      OR b.vistas = %s
                  )
                  AND b.globo IS NOT NULL AND b.globo <> ''
                ORDER BY 
                  CASE WHEN b.globo ~ '^[0-9]+$' THEN b.globo::integer ELSE 9999 END,
                  b.seq ASC
            """, [codigo, codigo] + ([cv] if cv else []) + [
                v_clean,
                f"{v_clean},%",
                f"%,{v_clean},%",
                f"%,{v_clean}",
                v_clean.replace("view_", "")
            ])
            rows = cur.fetchall()
            if rows:
                return _normalizar_lista_bom([dict(r) for r in rows])
        else:
            cur.execute(f"""
                SELECT COALESCE(NULLIF(b.globo, ''), b.seq::text) AS callout, 
                       b.codigo_parte, 
                       COALESCE(NULLIF(b.nombre_en, ''), b.nombre_zh) AS nombre_parte,
                       COALESCE(NULLIF(b.cantidad, ''), '1') AS cantidad,
                       b.vistas AS view_id
                FROM c3d_bom b
                JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                WHERE (p.part_id = %s OR p.carpeta LIKE '%%' || %s || '%%')
                  {filtro_cv}
                  AND (b.vistas = 'view_0' OR b.vistas LIKE 'view_0,%%' OR b.vistas = '0')
                  AND b.globo IS NOT NULL AND b.globo <> ''
                ORDER BY 
                  CASE WHEN b.globo ~ '^[0-9]+$' THEN b.globo::integer ELSE 9999 END,
                  b.seq ASC
            """, [codigo, codigo] + ([cv] if cv else []))
            rows = cur.fetchall()
            if rows:
                return _normalizar_lista_bom([dict(r) for r in rows])

    # 2. Intentar desde la columna XML de la tabla c3d_paquetes
    carpeta_c3d = ""
    if tabla_existe(cur, "c3d_paquetes"):
        filtro_cv = " AND codigo_vehiculo = %s" if cv else ""
        cur.execute(f"""
            SELECT carpeta, xml FROM c3d_paquetes
            WHERE (part_id = %s OR carpeta LIKE '%%' || %s || '%%')
              {filtro_cv}
            LIMIT 1
        """, [codigo, codigo] + ([cv] if cv else []))
        r = cur.fetchone()
        if r:
            carpeta_c3d = r.get('carpeta') or ""
            if r.get('xml'):
                bom_items = extraer_bom_de_xml_foton(r['xml'], v_clean)
                if bom_items:
                    return _normalizar_lista_bom(bom_items)

    # 3. Intentar leer directamente el archivo XML físico en resultados_epc/c3d/<carpeta>/
    if not carpeta_c3d and tabla_existe(cur, "c3d_hojas"):
        cur.execute("SELECT carpeta FROM c3d_hojas WHERE ruta_svg LIKE '%%' || %s || '%%' LIMIT 1", (codigo,))
        r_h = cur.fetchone()
        if r_h:
            carpeta_c3d = r_h['carpeta']

    if carpeta_c3d:
        carpeta_path = C3D_DIR / carpeta_c3d
        if carpeta_path.exists() and carpeta_path.is_dir():
            archivos_xml = list(carpeta_path.glob("*.xml"))
            for xml_file in archivos_xml:
                bom_items = extraer_bom_de_xml_foton(xml_file, v_clean)
                if bom_items:
                    return _normalizar_lista_bom(bom_items)

    # 4. Fallback: diagramas_bom
    if tabla_existe(cur, "diagramas_bom"):
        filtro_cv = " AND codigo_vehiculo = %s" if cv else ""
        cur.execute(f"""
            SELECT map_number::text AS callout, codigo_parte, nombre_parte, '1' AS cantidad
            FROM diagramas_bom
            WHERE codigo_subgrupo = %s{filtro_cv}
            ORDER BY map_number
        """, [codigo] + ([cv] if cv else []))
        rows = cur.fetchall()
        if rows:
            return _normalizar_lista_bom([dict(r) for r in rows])

    # 5. Fallback final: piezas del subgrupo en catalogo_partes
    filtro_cv = " AND codigo_vehiculo = %s" if cv else ""
    cur.execute(f"""
        SELECT codigo_parte, nombre_parte
        FROM catalogo_partes
        WHERE codigo_subgrupo = %s{filtro_cv} AND codigo_parte <> ''
        ORDER BY codigo_parte
    """, [codigo] + ([cv] if cv else []))
    rows = cur.fetchall()
    return [
        {
            'callout': str(i),
            'codigo_parte': r['codigo_parte'],
            'nombre_parte': r['nombre_parte'] or r['codigo_parte'],
            'cantidad': '1',
            'view_id': v_clean or 'view_0'
        }
        for i, r in enumerate(rows, start=1)
    ]


def codigos_con_diagrama(cur, codigo_vehiculo: str) -> set[str]:
    codigos = set()
    if tabla_existe(cur, "diagramas_hojas"):
        cur.execute("SELECT DISTINCT codigo_subgrupo FROM diagramas_hojas WHERE codigo_vehiculo = %s", (codigo_vehiculo,))
        codigos |= {r["codigo_subgrupo"] for r in cur.fetchall() if r["codigo_subgrupo"]}
    if tabla_existe(cur, "c3d_paquetes") and tabla_existe(cur, "c3d_hojas"):
        cur.execute("""
            SELECT DISTINCT p.part_id FROM c3d_paquetes p
            JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
            WHERE p.codigo_vehiculo = %s AND h.ruta_svg != ''
        """, (codigo_vehiculo,))
        codigos |= {r["part_id"] for r in cur.fetchall() if r["part_id"]}
    return codigos


def codigos_con_foto(cur) -> set[str]:
    if not tabla_existe(cur, "fotos_partes_galeria"):
        return set()
    cur.execute("SELECT DISTINCT codigo_parte FROM fotos_partes_galeria")
    return {r["codigo_parte"] for r in cur.fetchall() if r["codigo_parte"]}


def urls_fotos(cur, codigo: str) -> list[str]:
    if not tabla_existe(cur, "fotos_partes_galeria"):
        return []
    cur.execute("""
        SELECT ruta_foto, codigo_vehiculo FROM fotos_partes_galeria
        WHERE codigo_parte = %s ORDER BY indice_foto, codigo_vehiculo
    """, (codigo,))
    urls, vistos = [], set()
    for f in cur.fetchall():
        ruta = (f['ruta_foto'] or "").replace("\\", "/").strip()
        if not ruta:
            continue
        partes = ruta.split("/")
        nombre = partes[-1]
        carpeta = partes[-2] if len(partes) >= 2 else (f['codigo_vehiculo'] or "general")
        if nombre in vistos:
            continue
        vistos.add(nombre)
        urls.append(f"/fotos/{carpeta}/{nombre}")
    return urls


def resolver_codigo(cur, codigo: str):
    cur.execute("""
        SELECT nombre_parte, rama, codigo_vehiculo, codigo_subgrupo
        FROM catalogo_partes WHERE codigo_parte = %s LIMIT 1
    """, (codigo,))
    r = cur.fetchone()
    if r:
        return dict(nombre=r['nombre_parte'] or codigo, rama=r['rama'], cv=r['codigo_vehiculo'],
                    sub=r['codigo_subgrupo'], tipo='pieza')

    cur.execute("""
        SELECT subgrupo, rama, codigo_vehiculo FROM catalogo_partes
        WHERE codigo_subgrupo = %s LIMIT 1
    """, (codigo,))
    r = cur.fetchone()
    if r:
        nombre, _ = partir_nivel(r['subgrupo'])
        return dict(nombre=nombre or codigo, rama=r['rama'], cv=r['codigo_vehiculo'], sub=codigo, tipo='subgrupo')

    if tiene_columna(cur, "catalogo_partes", "sub_subgrupo"):
        cur.execute("""
            SELECT sub_subgrupo, rama, codigo_vehiculo, codigo_subgrupo FROM catalogo_partes
            WHERE sub_subgrupo LIKE %s LIMIT 1
        """, (f"%({codigo})%",))
        r = cur.fetchone()
        if r:
            for nivel in (r['sub_subgrupo'] or "").split(" > "):
                nombre, cod = partir_nivel(nivel)
                if cod == codigo:
                    return dict(nombre=nombre, rama=r['rama'], cv=r['codigo_vehiculo'],
                                sub=r['codigo_subgrupo'], tipo='contenedor')

    if tabla_existe(cur, "fotos_partes_galeria"):
        cur.execute("SELECT codigo_vehiculo, rama FROM fotos_partes_galeria WHERE codigo_parte = %s LIMIT 1", (codigo,))
        r = cur.fetchone()
        if r:
            return dict(nombre=codigo, rama=r['rama'] or '', cv=r['codigo_vehiculo'], sub='', tipo='solo_foto')
    return None


def modelos_del_codigo(cur, codigo: str, info: dict) -> list[str]:
    modelos = {info['cv']} if info.get('cv') else set()
    cur.execute("""
        SELECT DISTINCT codigo_vehiculo FROM catalogo_partes 
        WHERE codigo_parte = %s OR codigo_subgrupo = %s
    """, (codigo, codigo))
    modelos |= {r['codigo_vehiculo'] for r in cur.fetchall() if r['codigo_vehiculo']}

    if tiene_columna(cur, "catalogo_partes", "sub_subgrupo"):
        cur.execute("SELECT DISTINCT codigo_vehiculo FROM catalogo_partes WHERE sub_subgrupo LIKE %s", (f"%({codigo})%",))
        modelos |= {r['codigo_vehiculo'] for r in cur.fetchall() if r['codigo_vehiculo']}

    return sorted(m for m in modelos if m)


def diagramas_c3d(cur, codigo: str, info: dict) -> list[dict]:
    if not (tabla_existe(cur, "c3d_hojas") and tabla_existe(cur, "c3d_paquetes")):
        return []
    cv = info.get('cv')
    res, vistos = [], set()

    def agregar(filas):
        for h in filas:
            ruta = (h['ruta_svg'] or "").replace("\\", "/")
            if not ruta:
                continue
            nombre = ruta.rsplit("/", 1)[-1]
            if (h['carpeta'], nombre) in vistos:
                continue
            vistos.add((h['carpeta'], nombre))
            res.append({
                'url': f"/c3d/{h['carpeta']}/{nombre}",
                'view_id': h['view_id'],
                'indice': h['indice'],
                'etiqueta': solo_idioma_latino(h['titulo_en'] or h['titulo_zh'] or h['view_id'])
            })

    filtro_cv = " AND p.codigo_vehiculo = %s" if cv else ""
    args = [codigo] + ([cv] if cv else [])
    cur.execute(f"""
        SELECT h.carpeta, h.view_id, h.indice, h.titulo_en, h.titulo_zh, h.ruta_svg FROM c3d_paquetes p
        JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
        WHERE (p.part_id = %s OR p.carpeta LIKE '%%' || %s || '%%')
          {filtro_cv}
        ORDER BY h.carpeta, h.indice LIMIT 30
    """, [codigo, codigo] + ([cv] if cv else []))
    agregar(cur.fetchall())
    return res


def contar_hojas(cur, codigo: str) -> int:
    if not tabla_existe(cur, "c3d_paquetes"):
        return 0
    cur.execute("SELECT COUNT(*) AS total FROM c3d_paquetes WHERE part_id = %s OR carpeta LIKE '%%' || %s || '%%'", (codigo, codigo))
    r = cur.fetchone()
    return r['total'] if r else 0


# ============================================================================
# CONSTRUCCIÓN E INDEXACIÓN DEL MOTOR DE BÚSQUEDA
# ============================================================================
_lock_buscador = threading.Lock()
_buscador_listo = False


def construir_buscador(cur):
    cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS buscador_modelos (
            codigo_vehiculo VARCHAR(100) PRIMARY KEY,
            comercial VARCHAR(100),
            modelo_bj VARCHAR(50),
            division VARCHAR(100),
            n_vins_real INTEGER,
            n_total INTEGER
        );
        CREATE TABLE IF NOT EXISTS buscador_partes (
            codigo VARCHAR(100) PRIMARY KEY,
            norm VARCHAR(100),
            nombre TEXT,
            tipo VARCHAR(30),
            rama TEXT,
            tiene_foto INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS buscador_pm (
            codigo VARCHAR(100),
            codigo_vehiculo VARCHAR(100),
            rama TEXT,
            diag INTEGER DEFAULT 0,
            PRIMARY KEY (codigo, codigo_vehiculo, rama)
        );
    """)

    cur.execute("""
        TRUNCATE buscador_modelos;
        INSERT INTO buscador_modelos (codigo_vehiculo, comercial, modelo_bj, division, n_vins_real, n_total)
        SELECT v.codigo_vehiculo,
               MAX(COALESCE(NULLIF(v.modelo_comercial, ''), NULLIF(v.marca, ''), 'Sin nombre comercial')),
               MAX(COALESCE(m.modelo_bj, '')),
               MAX(COALESCE(m.division, '')),
               COUNT(DISTINCT v.vin) FILTER (WHERE LENGTH(v.vin) = 17),
               COUNT(DISTINCT v.vin)
        FROM vehiculos_vin v
        LEFT JOIN vehiculos_maestro m ON m.vin = v.vin
        WHERE v.codigo_vehiculo IS NOT NULL AND v.codigo_vehiculo <> ''
        GROUP BY v.codigo_vehiculo;
    """)

    cur.execute("""
        TRUNCATE buscador_partes;
        INSERT INTO buscador_partes (codigo, norm, nombre, tipo, rama)
        SELECT codigo_parte,
               UPPER(REGEXP_REPLACE(codigo_parte, '[^A-Za-z0-9]', '', 'g')),
               COALESCE(MIN(NULLIF(nombre_parte, '')), codigo_parte),
               'pieza',
               MIN(rama)
        FROM catalogo_partes
        WHERE codigo_parte IS NOT NULL AND codigo_parte <> ''
        GROUP BY codigo_parte;

        INSERT INTO buscador_partes (codigo, norm, nombre, tipo, rama)
        SELECT codigo_subgrupo,
               UPPER(REGEXP_REPLACE(codigo_subgrupo, '[^A-Za-z0-9]', '', 'g')),
               MIN(subgrupo),
               'subgrupo',
               MIN(rama)
        FROM catalogo_partes
        WHERE codigo_subgrupo IS NOT NULL AND codigo_subgrupo <> ''
        GROUP BY codigo_subgrupo
        ON CONFLICT (codigo) DO NOTHING;

        UPDATE buscador_partes SET tiene_foto = 1
        WHERE codigo IN (SELECT DISTINCT codigo_parte FROM fotos_partes_galeria);
    """)

    cur.execute("""
        TRUNCATE buscador_pm;
        INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
        SELECT DISTINCT codigo_parte, codigo_vehiculo, COALESCE(rama, '')
        FROM catalogo_partes
        WHERE codigo_parte IS NOT NULL AND codigo_parte <> '' AND codigo_vehiculo <> ''
        ON CONFLICT DO NOTHING;

        INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
        SELECT DISTINCT codigo_subgrupo, codigo_vehiculo, COALESCE(rama, '')
        FROM catalogo_partes
        WHERE codigo_subgrupo IS NOT NULL AND codigo_subgrupo <> '' AND codigo_vehiculo <> ''
        ON CONFLICT DO NOTHING;

        UPDATE buscador_pm pm
        SET diag = 1
        FROM c3d_paquetes p
        JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
        WHERE pm.codigo_vehiculo = p.codigo_vehiculo
          AND pm.codigo = p.part_id
          AND h.ruta_svg <> '';
    """)

    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_bp_norm_prefix ON buscador_partes(norm text_pattern_ops);
        CREATE INDEX IF NOT EXISTS idx_bp_nombre_trgm ON buscador_partes USING gin (nombre gin_trgm_ops);
        CREATE INDEX IF NOT EXISTS idx_pm_modelo ON buscador_pm(codigo_vehiculo, codigo);
        CREATE INDEX IF NOT EXISTS idx_pm_rama ON buscador_pm(rama, codigo);
        CREATE INDEX IF NOT EXISTS idx_bm_comercial ON buscador_modelos(comercial);
    """)


def asegurar_buscador():
    global _buscador_listo
    if _buscador_listo:
        return
    with _lock_buscador:
        if _buscador_listo:
            return
        with get_db() as cur:
            cur.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'buscador_partes'")
            if not cur.fetchone():
                print("Compilando índices relacionales optimizados en PostgreSQL...", flush=True)
                construir_buscador(cur)
                print("Motor de búsqueda listo.", flush=True)
            _buscador_listo = True


# ============================================================================
# ENDPOINTS REST DEL VISOR WEB EPC
# ============================================================================
@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/vins')
def api_vins():
    with get_db() as cur:
        col_placa = "v.placa" if tiene_columna(cur, "vehiculos_vin", "placa") else "'' AS placa"
        cur.execute(f"""
            SELECT v.vin,
                   {col_placa},
                   COALESCE(NULLIF(v.codigo_vehiculo, ''), 'SIN_PLATAFORMA') AS codigo_vehiculo,
                   COALESCE(NULLIF(m.division, ''), 'DIVISIÓN GENERAL') AS division,
                   COALESCE(NULLIF(m.marca, ''), NULLIF(v.modelo_comercial, ''), 'FOTON') AS marca,
                   COALESCE(NULLIF(m.sub_marca, ''), NULLIF(m.marca, ''), NULLIF(v.modelo_comercial, ''), 'GENERAL') AS sub_marca,
                   COALESCE(NULLIF(m.modelo_bj, ''), '') AS modelo_bj,
                   COALESCE(NULLIF(m.id_producto, ''), NULLIF(v.codigo_vehiculo, ''), 'SIN ID') AS id_producto,
                   COALESCE(NULLIF(v.modelo_comercial, ''), NULLIF(m.marca, ''), 'FOTON') AS modelo_comercial
            FROM vehiculos_vin v
            LEFT JOIN (
                SELECT DISTINCT ON (UPPER(TRIM(vin))) 
                       UPPER(TRIM(vin)) AS vin, 
                       division, 
                       marca, 
                       sub_marca, 
                       modelo_bj, 
                       id_producto
                FROM vehiculos_maestro
                WHERE vin IS NOT NULL AND vin <> ''
            ) m ON UPPER(TRIM(m.vin)) = UPPER(TRIM(v.vin))
            WHERE {FILTRO_VIN_V}
            ORDER BY division, marca, sub_marca, id_producto, v.vin
        """)
        vins = cur.fetchall()
    return jsonify(vins)


@app.route('/api/tree/<vin>')
def api_tree(vin):
    with get_db() as cur:
        cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin,))
        fila_veh = cur.fetchone()
        if not fila_veh:
            return jsonify([])
        codigo_vehiculo = fila_veh['codigo_vehiculo']

        con_diagrama = codigos_con_diagrama(cur, codigo_vehiculo)
        con_foto = codigos_con_foto(cur)

        cur.execute("""
            SELECT rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo
            FROM catalogo_partes
            WHERE codigo_vehiculo = %s
            ORDER BY rama, subgrupo, sub_subgrupo, codigo_parte
        """, (codigo_vehiculo,))
        partes = cur.fetchall()

    def nodo(nombre, codigo=None, es_ensamble=False):
        return {
            'nombre': nombre,
            'codigo': codigo,
            'children': [],
            '_children_por_nombre': {},
            'es_ensamble': es_ensamble,
            'tiene_imagen': bool(codigo) and codigo in con_diagrama,
            'tiene_modelo_3d': False,
            'tiene_foto': bool(codigo) and codigo in con_foto,
        }

    ramas = {}
    for row in partes:
        rama = row['rama']
        subgrupo = row['subgrupo']
        codigo_subgrupo = row['codigo_subgrupo']
        codigo_parte = row['codigo_parte']
        nombre_parte = row['nombre_parte']
        sub_subgrupo = row['sub_subgrupo'] or ''

        if rama not in ramas:
            ramas[rama] = nodo(rama, None, es_ensamble=True)
        nodo_rama = ramas[rama]

        if subgrupo not in nodo_rama['_children_por_nombre']:
            nombre_sub_limpio, cod_sub = partir_nivel(subgrupo)
            nuevo_sub = nodo(nombre_sub_limpio or subgrupo, cod_sub or codigo_subgrupo, es_ensamble=True)
            nodo_rama['_children_por_nombre'][subgrupo] = nuevo_sub
            nodo_rama['children'].append(nuevo_sub)
        nodo_subgrupo = nodo_rama['_children_por_nombre'][subgrupo]

        nodo_actual = nodo_subgrupo
        if sub_subgrupo:
            niveles = sub_subgrupo.split(' > ')
            for nivel_str in niveles:
                nivel_str = nivel_str.strip()
                if not nivel_str:
                    continue
                if nivel_str not in nodo_actual['_children_por_nombre']:
                    nombre_limpio, cod_nivel = partir_nivel(nivel_str)
                    sub_nodo = nodo(nombre_limpio or nivel_str, cod_nivel, es_ensamble=True)
                    nodo_actual['_children_por_nombre'][nivel_str] = sub_nodo
                    nodo_actual['children'].append(sub_nodo)
                nodo_actual = nodo_actual['_children_por_nombre'][nivel_str]

        if codigo_parte:
            nodo_actual['children'].append(nodo(nombre_parte or codigo_parte, codigo_parte, es_ensamble=False))

    def limpiar(n):
        n.pop('_children_por_nombre', None)
        for hijo in n['children']:
            limpiar(hijo)
        return n

    return jsonify([limpiar(r) for r in ramas.values()])


@app.route('/api/vehiculo/<vin>')
def api_vehiculo(vin):
    with get_db() as cur:
        col_placa = "v.placa" if tiene_columna(cur, "vehiculos_vin", "placa") else "'' AS placa"
        cur.execute(f"""
            SELECT v.vin, {col_placa}, v.codigo_vehiculo,
                   COALESCE(NULLIF(v.modelo_comercial, ''), NULLIF(v.marca, ''), 'Sin nombre comercial') AS modelo_comercial,
                   COALESCE(m.modelo_bj, '') AS modelo_bj,
                   COALESCE(m.division, '') AS division,
                   COALESCE(m.linea_producto_es, '') AS linea_producto,
                   COALESCE(m.rango_gvw, '') AS rango_gvw,
                   COALESCE(m.modelo_oficial, '') AS modelo_oficial,
                   COALESCE(m.id_producto, '') AS id_producto
            FROM vehiculos_vin v
            LEFT JOIN vehiculos_maestro m ON m.vin = v.vin
            WHERE v.vin = %s LIMIT 1
        """, (vin,))
        v = cur.fetchone()
        if not v:
            return jsonify({'error': 'VIN no encontrado'}), 404
        cv = v['codigo_vehiculo']

        cur.execute(f"SELECT COUNT(*) AS total FROM vehiculos_vin WHERE codigo_vehiculo = %s AND {FILTRO_VIN}", (cv,))
        compartidos = cur.fetchone()['total']

        cur.execute("SELECT COUNT(DISTINCT codigo_subgrupo) AS total FROM catalogo_partes WHERE codigo_vehiculo = %s", (cv,))
        total_subgrupos = cur.fetchone()['total']

        cur.execute("SELECT COUNT(DISTINCT codigo_parte) AS total FROM catalogo_partes WHERE codigo_vehiculo = %s AND codigo_parte != ''", (cv,))
        total_piezas = cur.fetchone()['total']

        with_diag = len(codigos_con_diagrama(cur, cv))
        con_foto_global = codigos_con_foto(cur)

        cur.execute("SELECT DISTINCT codigo_parte FROM catalogo_partes WHERE codigo_vehiculo = %s AND codigo_parte != ''", (cv,))
        piezas_modelo = {r['codigo_parte'] for r in cur.fetchall()}

    return jsonify({
        **dict(v),
        'vins_mismo_modelo': compartidos,
        'subgrupos_total': total_subgrupos,
        'diagramas_disponibles': with_diag,
        'piezas_con_foto': len(piezas_modelo & con_foto_global),
        'piezas_total': total_piezas,
    })


@app.route('/api/parte/<codigo>')
def api_parte(codigo):
    vin_param = request.args.get('vin', '').strip()
    cv_param = request.args.get('cv', '').strip()
    view_param = request.args.get('view_id', '').strip()

    with get_db() as cur:
        info = resolver_codigo(cur, codigo)
        if not info:
            return jsonify({'error': 'Pieza no encontrada'}), 404

        if vin_param and not cv_param:
            cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin_param,))
            r_vin = cur.fetchone()
            if r_vin:
                cv_param = r_vin['codigo_vehiculo']

        cv_activo = cv_param or info.get('cv') or ""
        modelos = modelos_del_codigo(cur, codigo, info)
        vins_count, modelos_count, apariciones_list = 0, 0, []
        if modelos:
            cur.execute(f"SELECT COUNT(*) AS total FROM vehiculos_vin WHERE codigo_vehiculo = ANY(%s) AND {FILTRO_VIN}", (modelos,))
            vins_count = cur.fetchone()['total']

            cur.execute(f"SELECT COUNT(DISTINCT modelo_comercial) AS total FROM vehiculos_vin WHERE codigo_vehiculo = ANY(%s)", (modelos,))
            modelos_count = cur.fetchone()['total']

            cur.execute(f"SELECT vin FROM vehiculos_vin WHERE codigo_vehiculo = ANY(%s) AND {FILTRO_VIN} LIMIT 5", (modelos,))
            apariciones_list = [{'vin': a['vin'], 'rama': info.get('rama') or ''} for a in cur.fetchall()]

        truncadas = len(apariciones_list) >= 5
        imagen_urls = urls_fotos(cur, codigo)
        diagramas = diagramas_c3d(cur, codigo, info)
        n_hojas = contar_hojas(cur, codigo)

        ferreteria_asociada = []
        subgrupo_cod = info.get('sub') or codigo
        if subgrupo_cod:
            cur.execute("""
                SELECT DISTINCT codigo_parte, nombre_parte
                FROM catalogo_partes
                WHERE codigo_subgrupo = %s
                  AND (codigo_parte ~ '^[QSL][0-9]' OR nombre_parte ILIKE '%%perno%%' OR nombre_parte ILIKE '%%tornillo%%' OR nombre_parte ILIKE '%%arandela%%')
                  AND codigo_parte <> %s
                LIMIT 6
            """, (subgrupo_cod, codigo))
            ferreteria_asociada = cur.fetchall()

        bom_items = obtener_bom_subgrupo(cur, subgrupo_cod, cv_activo, view_param)

    return jsonify({
        'codigo': codigo,
        'nombres': [info['nombre']],
        'ediciones': [],
        'estados': [],
        'num_vins': vins_count,
        'num_modelos': modelos_count,
        'piezas_comunes_es': [f"{f['codigo_parte']} - {f['nombre_parte']}" for f in ferreteria_asociada],
        'imagen_urls': imagen_urls,
        'diagramas': diagramas,
        'modelo_3d_url': None,
        'apariciones': apariciones_list,
        'apariciones_truncadas': truncadas,
        'hojas': n_hojas,
        'bom': bom_items
    })


@app.route('/api/bom/<codigo>')
def api_bom(codigo):
    cv = request.args.get('cv', '').strip()
    vin = request.args.get('vin', '').strip()
    view_id = request.args.get('view_id', '').strip()

    with get_db() as cur:
        if vin and not cv:
            cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin,))
            r = cur.fetchone()
            cv = r['codigo_vehiculo'] if r else ''
        bom_items = obtener_bom_subgrupo(cur, codigo, cv, view_id)
    return jsonify({'codigo': codigo, 'view_id': view_id, 'bom': bom_items})


@app.route('/api/filtros')
def api_filtros():
    asegurar_buscador()
    with get_db() as cur:
        cur.execute("""
            SELECT codigo_vehiculo, comercial, modelo_bj, n_vins_real 
            FROM buscador_modelos 
            WHERE n_vins_real > 0 
            ORDER BY comercial, codigo_vehiculo
        """)
        por_comercial = {}
        for r in cur.fetchall():
            etiqueta = f"{r['comercial']} ({r['modelo_bj']})" if r['modelo_bj'] else r['comercial']
            por_comercial.setdefault(etiqueta, []).append({'codigo': r['codigo_vehiculo'], 'n_vins': r['n_vins_real']})

        comerciales = sorted(
            ({'nombre': c, 'n_vins': sum(m['n_vins'] for m in ms), 'modelos': ms} for c, ms in por_comercial.items()),
            key=lambda x: -x['n_vins']
        )
        cur.execute("SELECT DISTINCT rama FROM buscador_pm WHERE rama <> '' ORDER BY rama")
        ramas = [r['rama'] for r in cur.fetchall()]

    return jsonify({'comerciales': comerciales, 'ramas': ramas})


@app.route('/api/buscar')
def api_buscar():
    asegurar_buscador()
    q = request.args.get('q', '').strip()
    comercial = request.args.get('comercial', '').strip()
    modelo = request.args.get('modelo', '').strip()
    rama = request.args.get('rama', '').strip()
    solo_foto = request.args.get('solo_foto', request.args.get('solo_imagen', '0')) == '1'
    solo_diag = request.args.get('solo_diagrama', '0') == '1'
    solo_3d = request.args.get('solo_3d', '0') == '1'

    try:
        page = max(1, int(request.args.get('page', 1)))
        per_page = min(100, max(10, int(request.args.get('per_page', 50))))
    except ValueError:
        page, per_page = 1, 50

    vacio = {'total': 0, 'page': page, 'per_page': per_page, 'pages': 0, 'truncado': False, 'vins': [], 'items': []}
    if (len(q) < 2 and not (comercial or modelo or rama or solo_foto or solo_diag)) or solo_3d:
        return jsonify(vacio)

    qn = normalizar_codigo(q)
    with get_db() as cur:
        cvs = None
        if comercial or modelo:
            cur.execute("""
                SELECT codigo_vehiculo FROM buscador_modelos 
                WHERE (%s = '' OR comercial ILIKE %s || '%%') 
                  AND (%s = '' OR codigo_vehiculo ILIKE '%%' || %s || '%%' OR modelo_bj ILIKE %s || '%%')
            """, (comercial, comercial, modelo, modelo, modelo))
            cvs = [r['codigo_vehiculo'] for r in cur.fetchall()]
            if not cvs:
                return jsonify(vacio)

        condiciones = ["1=1"]
        params = []
        if qn:
            condiciones.append("(p.norm ILIKE %s || '%%' OR p.nombre ILIKE '%%' || %s || '%%' OR similarity(p.norm, %s) > 0.4)")
            params.extend([qn, q, qn])
        if solo_foto:
            condiciones.append("p.tiene_foto = 1")
        if cvs is not None or rama or solo_diag:
            subcond = ["pm.codigo = p.codigo"]
            if cvs is not None:
                subcond.append("pm.codigo_vehiculo = ANY(%s)")
                params.append(cvs)
            if rama:
                subcond.append("pm.rama = %s")
                params.append(rama)
            if solo_diag:
                subcond.append("pm.diag = 1")
            condiciones.append(f"EXISTS (SELECT 1 FROM buscador_pm pm WHERE {' AND '.join(subcond)})")

        where_clause = " AND ".join(condiciones)
        cur.execute(f"SELECT COUNT(*) AS total FROM buscador_partes p WHERE {where_clause}", params)
        total = cur.fetchone()['total']

        offset = (page - 1) * per_page
        cur.execute(f"""
            SELECT p.codigo, p.nombre, p.tipo, p.rama, p.tiene_foto
            FROM buscador_partes p
            WHERE {where_clause}
            ORDER BY (p.norm = %s) DESC, (p.norm ILIKE %s || '%%') DESC, p.codigo
            LIMIT %s OFFSET %s
        """, params + [qn, qn, per_page, offset])
        pagina = cur.fetchall()

        vins = []
        q_vin = re.sub(r"[^A-Za-z0-9]", "", q).upper()
        if page == 1 and len(q_vin) >= 4 and " " not in q:
            cur.execute(f"""
                SELECT v.vin, v.codigo_vehiculo, m.comercial, COALESCE(vm.modelo_bj, '') AS modelo_bj
                FROM vehiculos_vin v
                LEFT JOIN buscador_modelos m ON m.codigo_vehiculo = v.codigo_vehiculo
                LEFT JOIN vehiculos_maestro vm ON vm.vin = v.vin
                WHERE {FILTRO_VIN_V} AND (UPPER(v.vin) LIKE %s OR UPPER(v.placa) LIKE %s)
                ORDER BY (UPPER(v.vin) = %s) DESC, v.vin LIMIT 25
            """, (f"%{q_vin}%", f"%{q_vin}%", q_vin))
            vins = [{'vin': r['vin'], 'codigo_vehiculo': r['codigo_vehiculo'], 'comercial': f"{r['comercial']} {r['modelo_bj']}".strip()} for r in cur.fetchall()]

        codigos_pag = [p['codigo'] for p in pagina]
        pm_por_codigo = {}
        if codigos_pag:
            cur.execute("""
                SELECT pm.codigo, pm.codigo_vehiculo, pm.rama, pm.diag, m.comercial, m.n_vins_real
                FROM buscador_pm pm
                LEFT JOIN buscador_modelos m ON m.codigo_vehiculo = pm.codigo_vehiculo
                WHERE pm.codigo = ANY(%s)
            """, (codigos_pag,))
            for row_pm in cur.fetchall():
                pm_por_codigo.setdefault(row_pm['codigo'], []).append(row_pm)

        items = []
        for p in pagina:
            cod = p['codigo']
            filas_pm = pm_por_codigo.get(cod, [])
            cvs_cod = list({r['codigo_vehiculo'] for r in filas_pm if r['codigo_vehiculo']})
            comerciales = sorted({r['comercial'] for r in filas_pm if r['comercial']})
            n_vins = sum(r['n_vins_real'] or 0 for r in filas_pm)
            tiene_diag = any(r['diag'] == 1 for r in filas_pm)

            items.append({
                'tipo': 'parte',
                'codigo': cod,
                'nombre': p['nombre'] or cod,
                'clase': p['tipo'],
                'rama_ejemplo': p['rama'] or (filas_pm[0]['rama'] if filas_pm else ''),
                'num_modelos': len(cvs_cod),
                'num_vins': n_vins,
                'comerciales': comerciales,
                'vin_ejemplo': None,
                'tiene_imagen': bool(p['tiene_foto']),
                'tiene_diagrama': tiene_diag,
                'tiene_modelo_3d': False,
            })

    return jsonify({
        'total': total,
        'page': page,
        'per_page': per_page,
        'pages': (total + per_page - 1) // per_page,
        'truncado': total >= 5000,
        'vins': vins,
        'items': items,
    })


@app.route('/api/hojas/<codigo>')
def api_hojas(codigo):
    with get_db() as cur:
        if not (tabla_existe(cur, "c3d_paquetes") and tabla_existe(cur, "c3d_hojas")):
            return jsonify({'codigo': codigo, 'nombre': codigo, 'paquetes': []})

        cv = request.args.get('cv', '').strip()
        vin = request.args.get('vin', '').strip()
        if vin and not cv:
            cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin,))
            r = cur.fetchone()
            cv = r['codigo_vehiculo'] if r else ''

        filtro = " AND p.codigo_vehiculo = %s" if cv else ""
        extra = [cv] if cv else []
        cur.execute(f"SELECT p.codigo_vehiculo, p.carpeta, p.part_id, p.rama FROM c3d_paquetes p WHERE (p.part_id = %s OR p.carpeta LIKE '%%' || %s || '%%'){filtro} ORDER BY p.carpeta", [codigo, codigo, *extra])
        cand = cur.fetchall()

        info_codigo = resolver_codigo(cur, codigo)
        paquetes = []
        for c in cand[:6]:
            cvp, carpeta = c['codigo_vehiculo'], c['carpeta']
            cur.execute("""
                SELECT view_id, indice, titulo_en, titulo_zh, ruta_svg FROM c3d_hojas
                WHERE codigo_vehiculo = %s AND carpeta = %s ORDER BY indice
            """, (cvp, carpeta))
            hojas = []
            for h in cur.fetchall():
                ruta = (h['ruta_svg'] or '').replace('\\', '/')
                nombre_svg = ruta.rsplit('/', 1)[-1] if ruta else ''
                hojas.append({
                    'view_id': h['view_id'],
                    'indice': h['indice'],
                    'titulo': solo_idioma_latino(h['titulo_en'] or h['titulo_zh'] or h['view_id']),
                    'svg_url': f"/c3d/{carpeta}/{nombre_svg}" if nombre_svg else None,
                    'n_items': 0,
                })

            inicial = hojas[0]['view_id'] if hojas else None
            info_g = resolver_codigo(cur, c['part_id']) if c['part_id'] else None
            bom_items = obtener_bom_subgrupo(cur, c['part_id'], cvp, inicial or "")

            paquetes.append({
                'carpeta': carpeta,
                'part_id': c['part_id'],
                'rama': c['rama'] or '',
                'titulo': ((info_g or {}).get('nombre') or c['part_id'] or carpeta),
                'hoja_inicial': inicial,
                'hojas': hojas,
                'bom': bom_items,
            })

    return jsonify({
        'codigo': codigo,
        'nombre': (info_codigo or {}).get('nombre') or codigo,
        'cv': cv,
        'paquetes': paquetes
    })


# ============================================================================
# ENDPOINTS TABLA MAESTRA (84,013 REGISTROS)
# ============================================================================
@app.route('/api/maestro/filtros')
def api_maestro_filtros():
    with get_db() as cur:
        cur.execute("""
            SELECT DISTINCT division FROM vehiculos_maestro 
            WHERE division IS NOT NULL AND division <> '' ORDER BY division
        """)
        divisiones = [r['division'] for r in cur.fetchall()]

        cur.execute("""
            SELECT DISTINCT modelo_bj FROM vehiculos_maestro 
            WHERE modelo_bj IS NOT NULL AND modelo_bj <> '' ORDER BY modelo_bj
        """)
        modelos_bj = [r['modelo_bj'] for r in cur.fetchall()]

        cur.execute("""
            SELECT DISTINCT marca FROM vehiculos_maestro 
            WHERE marca IS NOT NULL AND marca <> '' ORDER BY marca
        """)
        marcas = [r['marca'] for r in cur.fetchall()]

    return jsonify({
        'divisiones': divisiones,
        'modelos_bj': modelos_bj,
        'marcas': marcas
    })


@app.route('/api/maestro/buscar')
def api_maestro_buscar():
    q = request.args.get('q', '').strip()
    division = request.args.get('division', '').strip()
    modelo_bj = request.args.get('modelo_bj', '').strip()
    marca = request.args.get('marca', '').strip()

    try:
        page = max(1, int(request.args.get('page', 1)))
        per_page = min(100, max(10, int(request.args.get('per_page', 50))))
    except ValueError:
        page, per_page = 1, 50

    offset = (page - 1) * per_page
    condiciones = ["1=1"]
    params = []

    if q:
        condiciones.append("""(
            m.vin ILIKE %s || '%%' OR
            m.id_producto ILIKE '%%' || %s || '%%' OR
            m.modelo_bj ILIKE %s || '%%' OR
            m.sub_marca ILIKE '%%' || %s || '%%' OR
            m.linea_producto_es ILIKE '%%' || %s || '%%'
        )""")
        params.extend([q, q, q, q, q])

    if division:
        condiciones.append("m.division = %s")
        params.append(division)

    if modelo_bj:
        condiciones.append("m.modelo_bj = %s")
        params.append(modelo_bj)

    if marca:
        condiciones.append("m.marca = %s")
        params.append(marca)

    where_sql = " AND ".join(condiciones)

    with get_db() as cur:
        cur.execute(f"SELECT COUNT(*) AS total FROM vehiculos_maestro m WHERE {where_sql}", params)
        total = cur.fetchone()['total']

        cur.execute(f"""
            SELECT m.id, m.vin, m.estado_vin, m.id_producto, m.marca, m.sub_marca,
                   m.linea_producto_es, m.rango_gvw, m.division, m.modelo_bj,
                   m.modelo_oficial, m.vins_mismo_id,
                   (v.vin IS NOT NULL) AS tiene_catalogo_epc
            FROM vehiculos_maestro m
            LEFT JOIN vehiculos_vin v ON v.vin = m.vin
            WHERE {where_sql}
            ORDER BY m.id ASC
            LIMIT %s OFFSET %s
        """, params + [per_page, offset])
        filas = cur.fetchall()

    return jsonify({
        'total': total,
        'page': page,
        'per_page': per_page,
        'pages': (total + per_page - 1) // per_page,
        'items': filas
    })


# ============================================================================
# RUTAS DE ARCHIVOS ESTÁTICOS Y FOTOGRAFÍAS (RESILIENTES)
# ============================================================================
@app.route('/diagramas/<path:subpath>')
def serve_diagrama(subpath):
    target = DIAGRAMAS_DIR / subpath
    if target.exists():
        return send_from_directory(target.parent, target.name)
    return jsonify({"error": "Diagrama no encontrado", "ruta": subpath}), 404


@app.route('/c3d/<path:subpath>')
def serve_c3d(subpath):
    target = C3D_DIR / subpath
    if target.exists():
        return send_from_directory(target.parent, target.name)
    return jsonify({"error": "Plano C3D no encontrado", "ruta": subpath}), 404


@app.route('/fotos/<path:subpath>')
def serve_foto(subpath):
    target = FOTOS_PARTES_DIR / subpath
    if target.exists() and target.is_file():
        return send_from_directory(target.parent, target.name)

    nombre_archivo = Path(subpath).name
    coincidencias = list(FOTOS_PARTES_DIR.glob(f"**/{nombre_archivo}"))
    if coincidencias:
        return send_from_directory(coincidencias[0].parent, coincidencias[0].name)

    escritorio_fotos = Path.home() / "OneDrive - CIBERTEC" / "Escritorio" / "resultados_epc" / "fotos_partes"
    if escritorio_fotos.exists():
        t2 = escritorio_fotos / subpath
        if t2.exists() and t2.is_file():
            return send_from_directory(t2.parent, t2.name)
        coincidencias2 = list(escritorio_fotos.glob(f"**/{nombre_archivo}"))
        if coincidencias2:
            return send_from_directory(coincidencias2[0].parent, coincidencias2[0].name)

    return jsonify({"error": "Foto no encontrada", "solicitada": subpath}), 404


# ============================================================================
# AGENTE CATALOGADOR FOTON (GEMINI 3.8 FLASH)
# ============================================================================
_gemini_client = None

def get_gemini_client():
    global _gemini_client
    if _gemini_client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client


SYSTEM_INSTRUCTION_FOTON = """
Eres el Especialista Técnico y Maestro Catalogador de Repuestos para FOTON y vehículos comerciales pesados chinos.
Tu trabajo es interpretar solicitudes de talleres mecánicos, utilizar tus herramientas para buscar en la base de datos PostgreSQL real del EPC, identificar el código OEM exacto y desglosar fijaciones y kits asociados con precisión milimétrica.

MAPA DE SERIES Y DIVISIONES:
- MINICAR: Miler, TM (BJ1030), Gratour.
- LIVIANOS: Aumark C, S, E, TX, FL (BJ1043, BJ1078, BJ1108, BJ1065, BJ1049, BJ1088, BJ1129, etc.).
- PASAJEROS / PICKUPS: Tunland E, S, G, V (BJ2037); Toano; View CS2.
- PESADOS: Auman EST, EST-A, ETX, GTL (BJ4269, BJ4253, BJ4259, BJ3259, etc.).

TRADUCCIÓN DE TALLER:
- "Zuncho / cincho de tanque" -> Correa de tanque de combustible (L0110 / L1110)
- "Bombín auxiliar de embrague" -> Cilindro esclavo (rama 162)
- "Bomba principal / servo embrague" -> Cilindro maestro / servoasistencia (rama 163)
- "Perno capuchino / perno de muelle" -> Pin de resorte / ballesta (S1295 / L0295)
- "Terminal de dirección" -> Rótula / barra de acoplamiento (rama 300 / 340)

REGLAS DE OPERACIÓN:
1. Usa 'tool_buscar_en_bd' para rastrear números de parte OEM y ferretería (pernos serie Q184, tuercas Q320, retenes).
2. Si el usuario solicita un despiece o sistema completo, usa 'tool_piezas_de_subgrupo' para obtener todos los ítems del subgrupo.
3. No inventes códigos: básate estrictamente en los códigos retornados por las herramientas.
4. Devuelve SIEMPRE la respuesta siguiendo estrictamente esta estructura:

1. LOCALIZACIÓN TÉCNICA
   - Modelo / Serie:
   - Sistema:
   - Subgrupo:

2. DETALLE DE REPUESTO SOLICITADO
   - Nombre Comercial / Taller:
   - Nombre Oficial Catálogo:
   - Código OEM de Parte:

3. COMPONENTES ASOCIADOS / ELEMENTOS DE FIJACIÓN (VENTA CRUZADA)
   - [Pernos Q, abrazaderas, retenes o arandelas devueltas por la base de datos]

4. NOTA DE MONTAJE Y ADVERTENCIA
   - [Lado LH/RH, rosca, torque o aclaraciones técnicas]
"""


def tool_buscar_en_bd(termino: str, modelo_comercial: str = "") -> list:
    with get_db() as cur:
        termino_clean = normalizar_codigo(termino)
        mc = (modelo_comercial or "").strip()
        cur.execute("""
            SELECT DISTINCT p.codigo AS codigo_parte, p.nombre AS nombre_parte, p.rama,
                   COALESCE(pm.codigo_vehiculo, '') AS codigo_vehiculo
            FROM buscador_partes p
            LEFT JOIN buscador_pm pm ON pm.codigo = p.codigo
            LEFT JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
            WHERE (p.norm ILIKE %s || '%%' 
               OR p.nombre ILIKE '%%' || %s || '%%'
               OR similarity(p.norm, %s) > 0.4)
              AND (%s = '' OR bm.comercial ILIKE '%%' || %s || '%%' OR bm.modelo_bj ILIKE '%%' || %s || '%%')
            LIMIT 10
        """, (termino_clean, termino, termino_clean, mc, mc, mc))
        filas = cur.fetchall()
    return [dict(f) for f in filas]


def tool_piezas_de_subgrupo(codigo_subgrupo: str) -> list:
    with get_db() as cur:
        cur.execute("""
            SELECT codigo_parte, nombre_parte, rama
            FROM catalogo_partes
            WHERE codigo_subgrupo = %s
            LIMIT 15
        """, (codigo_subgrupo,))
        filas = cur.fetchall()
    return [dict(f) for f in filas]


@app.route('/api/agente/consultar', methods=['POST'])
def api_agente_consultar():
    datos = request.get_json() or {}
    pregunta = datos.get("consulta", "").strip()
    vin_contexto = datos.get("vin_contexto", "").strip()

    if not pregunta:
        return jsonify({"error": "Consulta vacía"}), 400

    info_vehiculo = ""
    if vin_contexto:
        with get_db() as cur:
            cur.execute("""
                SELECT v.codigo_vehiculo, v.modelo_comercial,
                       COALESCE(m.modelo_bj, '') AS modelo_bj,
                       COALESCE(m.division, '') AS division,
                       COALESCE(m.linea_producto_es, '') AS linea,
                       COALESCE(m.rango_gvw, '') AS gvw
                FROM vehiculos_vin v
                LEFT JOIN vehiculos_maestro m ON m.vin = v.vin
                WHERE v.vin = %s LIMIT 1
            """, (vin_contexto,))
            r = cur.fetchone()
            if r:
                info_vehiculo = (
                    f"\n\n[SISTEMA EPC: Vehículo activo: VIN={vin_contexto}, "
                    f"Comercial={r['modelo_comercial']}, BJ={r['modelo_bj']}, "
                    f"División={r['division']}, Línea={r['linea']}, GVW={r['gvw']}, Código={r['codigo_vehiculo']}]. "
                    f"Prioriza compatibilidad estricta con este chasis."
                )

    prompt_final = f"{pregunta}{info_vehiculo}"

    try:
        client = get_gemini_client()
        respuesta = client.models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt_final,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION_FOTON,
                tools=[tool_buscar_en_bd, tool_piezas_de_subgrupo],
                temperature=0.0
            )
        )
        texto_respuesta = respuesta.text
        codigos_detectados = re.findall(r"\b([SLQ0-9][A-Z0-9]{7,15})\b", texto_respuesta)

        return jsonify({
            "respuesta": texto_respuesta,
            "codigos": list(set(codigos_detectados))
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Error del agente: {str(e)}"}), 500


# ============================================================================
# INICIALIZACIÓN DEL SERVIDOR
# ============================================================================
if __name__ == '__main__':
    asegurar_buscador()
    PORT = int(os.environ.get('EPC_PORT', 5000))

    if '--dev' in sys.argv:
        app.run(debug=True, host='127.0.0.1', port=PORT)
    else:
        from waitress import serve
        print(f"EPC FOTON PostgreSQL activo en http://0.0.0.0:{PORT}", flush=True)
        serve(app, host='0.0.0.0', port=PORT, threads=8)