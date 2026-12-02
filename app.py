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
from decimal import Decimal
from flask import Flask, jsonify, render_template, request, send_from_directory
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from google import genai
from google.genai import types
from epc_catalogo_utils import canonizar_rama

BASE_DIR = Path(__file__).resolve().parent

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)

# Compatibilidad simultánea con Flask 2.x y Flask 3.x
try:
    from flask.json.provider import DefaultJSONProvider

    class _SafeJSONProvider(DefaultJSONProvider):
        def default(self, o):
            if isinstance(o, Decimal):
                return int(o) if o == int(o) else float(o)
            return super().default(o)

    app.json = _SafeJSONProvider(app)
except ImportError:
    from flask.json import JSONEncoder

    class _SafeJSONEncoder(JSONEncoder):
        def default(self, o):
            if isinstance(o, Decimal):
                return int(o) if o == int(o) else float(o)
            return super().default(o)

    app.json_encoder = _SafeJSONEncoder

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
# CONFIGURACIÓN Y POOL DE CONEXIONES POSTGRESQL RESILIENTE (epc_db.py)
# ============================================================================
from epc_db import pg_pool, get_db

INCLUIR_PLACAS = False
FILTRO_VIN = "1=1" if INCLUIR_PLACAS else "LENGTH(vin) = 17"
FILTRO_VIN_V = "1=1" if INCLUIR_PLACAS else "LENGTH(v.vin) = 17"

_NIVEL_CON_CODIGO = re.compile(r"^(.*?)\(([A-Za-z0-9][A-Za-z0-9._\-]{4,})\)\s*$")
_CJK = re.compile(r"[\u3400-\u9fff]")


_RUTAS_CACHE_CATALOGO = (
    "/api/vins",
    "/api/tree/",
    "/api/vehiculo/",
    "/api/parte/",
    "/api/bom/",
    "/api/hojas/",
    "/api/filtros",
    "/api/maestro/filtros",
    "/api/agente/modelos-bj",
    "/api/compatibilidad/",
    "/api/kits/",
    "/api/sistemas-resumen/",
)
_RUTAS_CACHE_BUSQUEDA = (
    "/api/buscar",
    "/api/maestro/buscar",
    "/api/autocompletar",
)


_RUTAS_DINAMICAS_SIN_CACHE = (
    "/api/inventario/",
    "/api/cotizaciones/",
    "/api/flota/",
)


@app.after_request
def optimizar_y_cachear_respuesta_http(response):
    """Aplica cabeceras de Caché Edge CDN (Vercel s-maxage + stale-while-revalidate) y compresión GZIP."""
    ruta = request.path or ""

    # 1) Políticas de Caché Edge CDN para peticiones de lectura exitosas
    if request.method in ("GET", "HEAD"):
        if ruta == "/healthz" or ruta.startswith(_RUTAS_DINAMICAS_SIN_CACHE):
            response.headers["Cache-Control"] = "no-store"
        elif response.status_code == 200 and ruta.startswith("/static/"):
            if request.args.get("v"):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                response.headers["Cache-Control"] = "public, max-age=86400, s-maxage=604800"
        elif response.status_code == 200 and "Cache-Control" not in response.headers:
            if ruta == "/":
                response.headers["Cache-Control"] = "public, max-age=60, s-maxage=600, stale-while-revalidate=86400"
            elif ruta.startswith(_RUTAS_CACHE_CATALOGO):
                response.headers["Cache-Control"] = "public, max-age=300, s-maxage=86400, stale-while-revalidate=604800"
            elif ruta.startswith(_RUTAS_CACHE_BUSQUEDA):
                response.headers["Cache-Control"] = "public, max-age=120, s-maxage=3600, stale-while-revalidate=86400"
            elif ruta.startswith(("/c3d/", "/diagramas/")):
                response.headers["Cache-Control"] = "public, max-age=604800, s-maxage=2592000, stale-while-revalidate=2592000"
        elif response.status_code in (301, 302) and ruta.startswith(("/fotos/", "/diagramas/")):
            response.headers.setdefault("Cache-Control", "public, max-age=86400, s-maxage=604800")
    else:
        response.headers.setdefault("Cache-Control", "no-store")

    # 2) Compresión GZIP automática (>1 KB)
    if (
        response.status_code < 200
        or response.status_code >= 300
        or response.direct_passthrough
        or "Content-Encoding" in response.headers
        or "gzip" not in request.headers.get("Accept-Encoding", "").lower()
    ):
        return response
    ctype = (response.content_type or "").lower()
    if not any(t in ctype for t in ("json", "text/", "javascript", "svg", "xml")):
        return response
    data = response.get_data()
    if len(data) < 1024:
        return response
    import gzip as _gz_http
    gz_data = _gz_http.compress(data, compresslevel=5)
    response.set_data(gz_data)
    response.headers["Content-Encoding"] = "gzip"
    response.headers["Content-Length"] = str(len(gz_data))
    response.headers["Vary"] = "Accept-Encoding"
    return response


# ============================================================================
# CACHÉ EN MEMORIA (ELIMINA ROUND-TRIPS INNECESARIOS EN BD EN LA NUBE)
# ============================================================================
_cache_lock = threading.Lock()
_CACHE_TABLAS: dict[str, bool] = {}
_CACHE_COLUMNAS: dict[tuple[str, str], bool] = {}
_CACHE_CON_FOTO: set[str] | None = None
_CACHE_VINS: list[dict] | None = None
_MAPA_VIN: dict[str, dict] = {}
_CACHE_STATS_CV: dict[str, dict] = {}
_CACHE_FILTROS: dict | None = None
_CACHE_MAESTRO_FILTROS: dict | None = None
_CACHE_TREE_POR_CV: dict[str, list] = {}
_CACHE_PARTE: dict[tuple[str, str, str], dict] = {}
_CACHE_SVG_BYTES: dict[str, bytes] = {}
_CACHE_VINS_GZ: bytes | None = None
_precalentado_ok = False
_precalentado_lock = threading.Lock()


def limpiar_cache_memoria():
    global _CACHE_CON_FOTO, _CACHE_VINS, _CACHE_FILTROS, _CACHE_MAESTRO_FILTROS, _CACHE_VINS_GZ, _precalentado_ok
    with _cache_lock:
        _CACHE_TABLAS.clear()
        _CACHE_COLUMNAS.clear()
        _CACHE_CON_FOTO = None
        _CACHE_VINS = None
        _CACHE_VINS_GZ = None
        _MAPA_VIN.clear()
        _CACHE_STATS_CV.clear()
        _CACHE_FILTROS = None
        _CACHE_MAESTRO_FILTROS = None
        _CACHE_TREE_POR_CV.clear()
        _CACHE_PARTE.clear()
        _CACHE_SVG_BYTES.clear()
        _precalentado_ok = False


# ============================================================================
# UTILITARIOS DE CATÁLOGO Y PARSEO DE BOM
# ============================================================================
def tabla_existe(cur, nombre: str) -> bool:
    key = nombre.lower()
    if key in _CACHE_TABLAS:
        return _CACHE_TABLAS[key]
    cur.execute("""
        SELECT 1 FROM information_schema.tables 
        WHERE table_schema = 'public' AND table_name = %s
    """, (key,))
    existe = cur.fetchone() is not None
    _CACHE_TABLAS[key] = existe
    return existe


def tiene_columna(cur, tabla: str, columna: str) -> bool:
    key = (tabla.lower(), columna.lower())
    if key in _CACHE_COLUMNAS:
        return _CACHE_COLUMNAS[key]
    cur.execute("""
        SELECT 1 FROM information_schema.columns 
        WHERE table_schema = 'public' AND table_name = %s AND column_name = %s
    """, key)
    existe = cur.fetchone() is not None
    _CACHE_COLUMNAS[key] = existe
    return existe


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


def _normalizar_lista_bom(rows_dict: list[dict], con_foto: set[str] | None = None, cur=None) -> list[dict]:
    mapa_fotos: dict[str, list[str]] = {}
    if cur is not None and rows_dict and tabla_existe(cur, "fotos_partes_galeria"):
        cods = list({(r.get('codigo_parte') or r.get('codigo') or '').strip() for r in rows_dict if (r.get('codigo_parte') or r.get('codigo'))})
        if cods:
            cur.execute("""
                SELECT codigo_parte, ruta_foto, codigo_vehiculo
                FROM fotos_partes_galeria
                WHERE codigo_parte = ANY(%s)
                ORDER BY codigo_parte, indice_foto
            """, (cods,))
            usar_cdn_directa = bool(
                SUPABASE_URL
                and SUPABASE_STORAGE_ENABLED
                and (FORZAR_CLOUD_MEDIA or not FOTOS_PARTES_DIR.exists())
            )
            for rf in cur.fetchall():
                ruta = (rf['ruta_foto'] or '').replace('\\', '/').strip()
                if not ruta:
                    continue
                partes_r = ruta.split('/')
                nombre_f = partes_r[-1]
                if usar_cdn_directa:
                    url_f = _url_supabase_public(f"fotos_unicas/{Path(nombre_f).stem}.webp")
                else:
                    carpeta_r = partes_r[-2] if len(partes_r) >= 2 else (rf['codigo_vehiculo'] or 'general')
                    url_f = f"/fotos/{carpeta_r}/{nombre_f}"
                lista_cod = mapa_fotos.setdefault(rf['codigo_parte'], [])
                if url_f not in lista_cod and len(lista_cod) < 8:
                    lista_cod.append(url_f)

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
        galeria_urls = mapa_fotos.get(cod, [])
        f_url = galeria_urls[0] if galeria_urls else ''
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
            'tiene_foto': bool(f_url or (con_foto and cod in con_foto)),
            'foto_url': f_url,
            'fotos_urls': galeria_urls,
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
        if v_clean and v_clean != "__ALL__":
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
                return _normalizar_lista_bom([dict(r) for r in rows], cur=cur)
        else:
            if v_clean != "__ALL__":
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
                    return _normalizar_lista_bom([dict(r) for r in rows], cur=cur)

            # Fallback a todas las hojas del paquete si no usa view_0 o se pidió __ALL__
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
                  AND b.globo IS NOT NULL AND b.globo <> ''
                ORDER BY 
                  CASE WHEN b.globo ~ '^[0-9]+$' THEN b.globo::integer ELSE 9999 END,
                  b.seq ASC
            """, [codigo, codigo] + ([cv] if cv else []))
            rows = cur.fetchall()
            if rows:
                return _normalizar_lista_bom([dict(r) for r in rows], cur=cur)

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
        SELECT DISTINCT codigo_parte, nombre_parte
        FROM catalogo_partes
        WHERE (codigo_subgrupo = %s OR subgrupo LIKE '%%(' || %s || ')%%'){filtro_cv} AND codigo_parte <> ''
        ORDER BY codigo_parte
    """, [codigo, codigo] + ([cv] if cv else []))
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
    global _CACHE_CON_FOTO
    if _CACHE_CON_FOTO is not None:
        return _CACHE_CON_FOTO
    if not tabla_existe(cur, "fotos_partes_galeria"):
        _CACHE_CON_FOTO = set()
        return _CACHE_CON_FOTO
    cur.execute("SELECT DISTINCT codigo_parte FROM fotos_partes_galeria")
    _CACHE_CON_FOTO = {r["codigo_parte"] for r in cur.fetchall() if r["codigo_parte"]}
    return _CACHE_CON_FOTO


def urls_fotos(cur, codigo: str) -> list[str]:
    if not tabla_existe(cur, "fotos_partes_galeria"):
        return []
    cur.execute("""
        SELECT ruta_foto, codigo_vehiculo FROM fotos_partes_galeria
        WHERE codigo_parte = %s ORDER BY indice_foto, codigo_vehiculo
    """, (codigo,))
    usar_cdn_directa = bool(
        SUPABASE_URL
        and SUPABASE_STORAGE_ENABLED
        and (FORZAR_CLOUD_MEDIA or not FOTOS_PARTES_DIR.exists())
    )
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
        if usar_cdn_directa:
            stem = Path(nombre).stem
            urls.append(_url_supabase_public(f"fotos_unicas/{stem}.webp"))
        else:
            urls.append(f"/fotos/{carpeta}/{nombre}")
    return urls


def resolver_codigo(cur, codigo: str, cv_preferido: str = ""):
    orden_cv = "ORDER BY (codigo_vehiculo = %s) DESC" if cv_preferido else ""
    params_cv = [codigo, cv_preferido] if cv_preferido else [codigo]

    cur.execute(f"""
        SELECT nombre_parte, rama, codigo_vehiculo, codigo_subgrupo, subgrupo
        FROM catalogo_partes WHERE codigo_parte = %s {orden_cv} LIMIT 1
    """, params_cv)
    r = cur.fetchone()
    if r:
        _, cod_sub_extra = partir_nivel(r.get('subgrupo') or '')
        sub_resuelto = (r.get('codigo_subgrupo') or '').strip() or cod_sub_extra or ''
        return dict(nombre=r['nombre_parte'] or codigo, rama=r['rama'], cv=r['codigo_vehiculo'],
                    sub=sub_resuelto, tipo='pieza')

    cur.execute(f"""
        SELECT subgrupo, rama, codigo_vehiculo FROM catalogo_partes
        WHERE (codigo_subgrupo = %s OR subgrupo LIKE '%%(' || %s || ')%%') {orden_cv} LIMIT 1
    """, ([codigo, codigo, cv_preferido] if cv_preferido else [codigo, codigo]))
    r = cur.fetchone()
    if r:
        nombre, _ = partir_nivel(r['subgrupo'])
        return dict(nombre=nombre or codigo, rama=r['rama'], cv=r['codigo_vehiculo'], sub=codigo, tipo='subgrupo')

    if tiene_columna(cur, "catalogo_partes", "sub_subgrupo"):
        cur.execute(f"""
            SELECT sub_subgrupo, subgrupo, rama, codigo_vehiculo, codigo_subgrupo FROM catalogo_partes
            WHERE sub_subgrupo LIKE %s {orden_cv} LIMIT 1
        """, ([f"%({codigo})%", cv_preferido] if cv_preferido else [f"%({codigo})%"]))
        r = cur.fetchone()
        if r:
            _, cod_sub_extra = partir_nivel(r.get('subgrupo') or '')
            sub_resuelto = (r.get('codigo_subgrupo') or '').strip() or cod_sub_extra or ''
            for nivel in (r['sub_subgrupo'] or "").split(" > "):
                nombre, cod = partir_nivel(nivel)
                if cod == codigo:
                    return dict(nombre=nombre, rama=r['rama'], cv=r['codigo_vehiculo'],
                                sub=sub_resuelto, tipo='contenedor')

    if tabla_existe(cur, "c3d_bom") and tabla_existe(cur, "c3d_paquetes"):
        cur.execute("""
            SELECT COALESCE(NULLIF(b.nombre_en, ''), NULLIF(b.nombre_zh, ''), b.codigo_parte) AS nombre,
                   p.rama, b.codigo_vehiculo, p.part_id
            FROM c3d_bom b
            JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
            WHERE b.codigo_parte = %s
            LIMIT 1
        """, (codigo,))
        r = cur.fetchone()
        if r:
            return dict(nombre=solo_idioma_latino(r['nombre']) or codigo, rama=r['rama'] or '',
                        cv=r['codigo_vehiculo'], sub=r['part_id'] or '', tipo='pieza')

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
            nombre_orig TEXT,
            tipo VARCHAR(30),
            rama TEXT,
            tiene_foto INTEGER DEFAULT 0
        );
        ALTER TABLE buscador_partes ADD COLUMN IF NOT EXISTS nombre_orig TEXT;
        CREATE TABLE IF NOT EXISTS buscador_pm (
            codigo VARCHAR(100),
            codigo_vehiculo VARCHAR(100),
            rama TEXT,
            diag INTEGER DEFAULT 0,
            PRIMARY KEY (codigo, codigo_vehiculo, rama)
        );
    """)

    # Mapa temporal de ramas crudas -> nombre canónico en español
    cur.execute("""
        CREATE TEMP TABLE IF NOT EXISTS _tmp_ramas_canon (
            raw_rama TEXT PRIMARY KEY,
            canon_rama TEXT NOT NULL
        ) ON COMMIT DROP;
        TRUNCATE _tmp_ramas_canon;
    """)
    ramas_crudas = set()
    cur.execute("SELECT DISTINCT COALESCE(rama, '') AS r FROM catalogo_partes")
    ramas_crudas |= {row['r'] for row in cur.fetchall()}
    if tabla_existe(cur, "c3d_paquetes"):
        cur.execute("SELECT DISTINCT COALESCE(rama, '') AS r FROM c3d_paquetes")
        ramas_crudas |= {row['r'] for row in cur.fetchall()}

    from psycopg2.extras import execute_values
    pares_rama = [(r, canonizar_rama(r)[0] if r.strip() else '') for r in ramas_crudas]
    if pares_rama:
        execute_values(
            cur,
            "INSERT INTO _tmp_ramas_canon (raw_rama, canon_rama) VALUES %s ON CONFLICT (raw_rama) DO NOTHING",
            pares_rama,
        )

    cur.execute("""
        TRUNCATE buscador_modelos;
        INSERT INTO buscador_modelos (codigo_vehiculo, comercial, modelo_bj, division, n_vins_real, n_total)
        SELECT v.codigo_vehiculo,
               MAX(COALESCE(NULLIF(m.sub_marca, ''), NULLIF(v.modelo_comercial, ''), NULLIF(v.marca, ''), 'Sin nombre comercial')),
               MAX(COALESCE(m.modelo_bj, '')),
               MAX(COALESCE(m.division, '')),
               COUNT(DISTINCT v.vin) FILTER (WHERE LENGTH(v.vin) = 17),
               COUNT(DISTINCT v.vin)
        FROM vehiculos_vin v
        LEFT JOIN vehiculos_maestro m ON m.vin = v.vin
        WHERE v.codigo_vehiculo IS NOT NULL AND v.codigo_vehiculo <> ''
        GROUP BY v.codigo_vehiculo;
    """)

    col_np_orig = "cp.nombre_parte_orig" if tiene_columna(cur, "catalogo_partes", "nombre_parte_orig") else "cp.nombre_parte"
    col_sub_orig = "cp.subgrupo_orig" if tiene_columna(cur, "catalogo_partes", "subgrupo_orig") else "cp.subgrupo"
    col_ssub_orig = "sub_subgrupo_orig" if tiene_columna(cur, "catalogo_partes", "sub_subgrupo_orig") else "sub_subgrupo"

    cur.execute(f"""
        TRUNCATE buscador_partes;

        -- 1) Piezas directas de catalogo_partes
        INSERT INTO buscador_partes (codigo, norm, nombre, nombre_orig, tipo, rama)
        SELECT cp.codigo_parte,
               UPPER(REGEXP_REPLACE(cp.codigo_parte, '[^A-Za-z0-9]', '', 'g')),
               COALESCE(MIN(NULLIF(TRIM(cp.nombre_parte), '')), cp.codigo_parte),
               MIN(NULLIF(TRIM({col_np_orig}), '')),
               'pieza',
               COALESCE(MIN(NULLIF(rc.canon_rama, '')), '')
        FROM catalogo_partes cp
        LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(cp.rama, '')
        WHERE cp.codigo_parte IS NOT NULL AND cp.codigo_parte <> ''
        GROUP BY cp.codigo_parte;

        -- 2) Subgrupos de catalogo_partes (columna codigo_subgrupo o sufijo (CODIGO) en subgrupo)
        WITH sub_extra AS (
            SELECT COALESCE(
                       NULLIF(TRIM(cp.codigo_subgrupo), ''),
                       (REGEXP_MATCH(SPLIT_PART(COALESCE(cp.subgrupo, ''), '<', 1), '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1]
                   ) AS cod_sub,
                   TRIM(REGEXP_REPLACE(SPLIT_PART(COALESCE(cp.subgrupo, ''), '<', 1), '\\s*\\([A-Za-z0-9._\\-]{4,}\\)\\s*$', '')) AS nom_sub,
                   TRIM(REGEXP_REPLACE(SPLIT_PART(COALESCE({col_sub_orig}, ''), '<', 1), '\\s*\\([A-Za-z0-9._\\-]{4,}\\)\\s*$', '')) AS nom_sub_orig,
                   COALESCE(rc.canon_rama, '') AS canon_rama
            FROM catalogo_partes cp
            LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(cp.rama, '')
        )
        INSERT INTO buscador_partes (codigo, norm, nombre, nombre_orig, tipo, rama)
        SELECT cod_sub,
               UPPER(REGEXP_REPLACE(cod_sub, '[^A-Za-z0-9]', '', 'g')),
               COALESCE(MIN(NULLIF(nom_sub, '')), cod_sub),
               MIN(NULLIF(nom_sub_orig, '')),
               'subgrupo',
               COALESCE(MIN(NULLIF(canon_rama, '')), '')
        FROM sub_extra
        WHERE cod_sub IS NOT NULL AND cod_sub <> '' AND cod_sub ~ '[0-9]'
        GROUP BY cod_sub
        ON CONFLICT (codigo) DO NOTHING;

        -- 3) Contenedores / ensambles intermedios en sub_subgrupo (ej. Tanque auxiliar de agua(C5130410101A0))
        WITH niveles AS (
            SELECT SPLIT_PART(TRIM(niv), '<', 1) AS base_niv,
                   COALESCE(rc.canon_rama, '') AS canon_rama
            FROM (
                SELECT DISTINCT sub_subgrupo, COALESCE(rama, '') AS rama
                FROM catalogo_partes
                WHERE sub_subgrupo IS NOT NULL AND sub_subgrupo <> '' AND POSITION('(' IN sub_subgrupo) > 0
            ) s
            LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = s.rama,
            LATERAL regexp_split_to_table(s.sub_subgrupo, '\\s*>\\s*') AS niv
        ),
        niveles_orig AS (
            SELECT (REGEXP_MATCH(SPLIT_PART(TRIM(niv_o), '<', 1), '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1] AS cod_o,
                   MIN(NULLIF(TRIM(REGEXP_REPLACE(SPLIT_PART(TRIM(niv_o), '<', 1), '\\s*\\([A-Za-z0-9._\\-]{4,}\\)\\s*$', '')), '')) AS nom_o
            FROM (
                SELECT DISTINCT {col_ssub_orig} AS ssub_o
                FROM catalogo_partes
                WHERE {col_ssub_orig} IS NOT NULL AND {col_ssub_orig} <> '' AND POSITION('(' IN {col_ssub_orig}) > 0
            ) so,
            LATERAL regexp_split_to_table(so.ssub_o, '\\s*>\\s*') AS niv_o
            WHERE SPLIT_PART(TRIM(niv_o), '<', 1) ~ '\\([A-Za-z0-9][A-Za-z0-9._\\-]{4,}\\)\\s*$'
            GROUP BY 1
        ),
        contenedores AS (
            SELECT (REGEXP_MATCH(base_niv, '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1] AS cod_cont,
                   TRIM(REGEXP_REPLACE(base_niv, '\\s*\\([A-Za-z0-9._\\-]{4,}\\)\\s*$', '')) AS nom_cont,
                   canon_rama
            FROM niveles
            WHERE base_niv ~ '\\([A-Za-z0-9][A-Za-z0-9._\\-]{4,}\\)\\s*$'
        )
        INSERT INTO buscador_partes (codigo, norm, nombre, nombre_orig, tipo, rama)
        SELECT c.cod_cont,
               UPPER(REGEXP_REPLACE(c.cod_cont, '[^A-Za-z0-9]', '', 'g')),
               COALESCE(MIN(NULLIF(c.nom_cont, '')), c.cod_cont),
               MIN(no.nom_o),
               'contenedor',
               COALESCE(MIN(NULLIF(c.canon_rama, '')), '')
        FROM contenedores c
        LEFT JOIN niveles_orig no ON no.cod_o = c.cod_cont
        WHERE c.cod_cont IS NOT NULL AND c.cod_cont <> '' AND c.cod_cont ~ '[0-9]'
        GROUP BY c.cod_cont
        ON CONFLICT (codigo) DO NOTHING;
    """)

    # 4) Piezas de despiece vectorial c3d_bom (47k+ ítems, incluyendo los que solo viven en planos C3D)
    if tabla_existe(cur, "c3d_bom") and tabla_existe(cur, "c3d_paquetes"):
        col_bom_orig = "b.nombre_en_orig" if tiene_columna(cur, "c3d_bom", "nombre_en_orig") else "b.nombre_en"
        cur.execute(f"""
            INSERT INTO buscador_partes (codigo, norm, nombre, nombre_orig, tipo, rama)
            SELECT b.codigo_parte,
                   UPPER(REGEXP_REPLACE(b.codigo_parte, '[^A-Za-z0-9]', '', 'g')),
                   COALESCE(
                       MIN(NULLIF(TRIM(b.nombre_en), '')),
                       MIN(NULLIF(TRIM(REGEXP_REPLACE(COALESCE(b.nombre_zh, ''), '^.*/', '')), '')),
                       b.codigo_parte
                   ),
                   COALESCE(
                       MIN(NULLIF(TRIM({col_bom_orig}), '')),
                       MIN(NULLIF(TRIM(b.nombre_zh), ''))
                   ),
                   'pieza',
                   COALESCE(MIN(NULLIF(rc.canon_rama, '')), '')
            FROM c3d_bom b
            JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
            LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(p.rama, '')
            WHERE b.codigo_parte IS NOT NULL AND b.codigo_parte <> ''
            GROUP BY b.codigo_parte
            ON CONFLICT (codigo) DO UPDATE
            SET nombre = CASE
                    WHEN (buscador_partes.nombre IS NULL OR buscador_partes.nombre = buscador_partes.codigo)
                         AND EXCLUDED.nombre <> EXCLUDED.codigo
                    THEN EXCLUDED.nombre
                    ELSE buscador_partes.nombre
                END,
                nombre_orig = COALESCE(buscador_partes.nombre_orig, EXCLUDED.nombre_orig);
        """)

    if tabla_existe(cur, "fotos_partes_galeria"):
        cur.execute("""
            UPDATE buscador_partes SET tiene_foto = 1
            WHERE codigo IN (SELECT DISTINCT codigo_parte FROM fotos_partes_galeria WHERE codigo_parte <> '');
        """)

    cur.execute("""
        TRUNCATE buscador_pm;

        -- 1) Relación pieza <-> modelo desde catalogo_partes
        INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
        SELECT DISTINCT cp.codigo_parte, cp.codigo_vehiculo, COALESCE(rc.canon_rama, '')
        FROM catalogo_partes cp
        LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(cp.rama, '')
        WHERE cp.codigo_parte IS NOT NULL AND cp.codigo_parte <> ''
          AND cp.codigo_vehiculo IS NOT NULL AND cp.codigo_vehiculo <> ''
        ON CONFLICT DO NOTHING;

        -- 2) Relación subgrupo <-> modelo desde catalogo_partes
        INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
        SELECT DISTINCT
               COALESCE(
                   NULLIF(TRIM(cp.codigo_subgrupo), ''),
                   (REGEXP_MATCH(SPLIT_PART(COALESCE(cp.subgrupo, ''), '<', 1), '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1]
               ) AS cod_sub,
               cp.codigo_vehiculo,
               COALESCE(rc.canon_rama, '')
        FROM catalogo_partes cp
        LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(cp.rama, '')
        WHERE cp.codigo_vehiculo IS NOT NULL AND cp.codigo_vehiculo <> ''
          AND COALESCE(
                  NULLIF(TRIM(cp.codigo_subgrupo), ''),
                  (REGEXP_MATCH(SPLIT_PART(COALESCE(cp.subgrupo, ''), '<', 1), '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1]
              ) ~ '[0-9]'
        ON CONFLICT DO NOTHING;

        -- 3) Relación contenedor sub_subgrupo <-> modelo
        WITH niveles_pm AS (
            SELECT s.codigo_vehiculo,
                   COALESCE(rc.canon_rama, '') AS canon_rama,
                   SPLIT_PART(TRIM(niv), '<', 1) AS base_niv
            FROM (
                SELECT DISTINCT codigo_vehiculo, COALESCE(rama, '') AS rama, sub_subgrupo
                FROM catalogo_partes
                WHERE codigo_vehiculo IS NOT NULL AND codigo_vehiculo <> ''
                  AND sub_subgrupo IS NOT NULL AND sub_subgrupo <> '' AND POSITION('(' IN sub_subgrupo) > 0
            ) s
            LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = s.rama,
            LATERAL regexp_split_to_table(s.sub_subgrupo, '\\s*>\\s*') AS niv
        )
        INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
        SELECT DISTINCT
               (REGEXP_MATCH(base_niv, '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1] AS cod_cont,
               codigo_vehiculo,
               canon_rama
        FROM niveles_pm
        WHERE base_niv ~ '\\([A-Za-z0-9][A-Za-z0-9._\\-]{4,}\\)\\s*$'
          AND (REGEXP_MATCH(base_niv, '\\(([A-Za-z0-9][A-Za-z0-9._\\-]{4,})\\)\\s*$'))[1] ~ '[0-9]'
        ON CONFLICT DO NOTHING;
    """)

    # 4) Relación c3d_bom y c3d_paquetes <-> modelo + marcado de disponibilidad de plano SVG (diag = 1)
    if tabla_existe(cur, "c3d_paquetes"):
        if tabla_existe(cur, "c3d_bom"):
            cur.execute("""
                INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
                SELECT DISTINCT b.codigo_parte, b.codigo_vehiculo, COALESCE(rc.canon_rama, '')
                FROM c3d_bom b
                JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(p.rama, '')
                WHERE b.codigo_parte IS NOT NULL AND b.codigo_parte <> ''
                  AND b.codigo_vehiculo IS NOT NULL AND b.codigo_vehiculo <> ''
                ON CONFLICT DO NOTHING;
            """)
        cur.execute("""
            INSERT INTO buscador_pm (codigo, codigo_vehiculo, rama)
            SELECT DISTINCT p.part_id, p.codigo_vehiculo, COALESCE(rc.canon_rama, '')
            FROM c3d_paquetes p
            LEFT JOIN _tmp_ramas_canon rc ON rc.raw_rama = COALESCE(p.rama, '')
            WHERE p.part_id IS NOT NULL AND p.part_id <> ''
              AND p.codigo_vehiculo IS NOT NULL AND p.codigo_vehiculo <> ''
            ON CONFLICT DO NOTHING;
        """)
        if tabla_existe(cur, "c3d_hojas"):
            cur.execute("""
                WITH paq_svg AS (
                    SELECT DISTINCT p.codigo_vehiculo, p.carpeta, p.part_id
                    FROM c3d_paquetes p
                    JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
                    WHERE h.ruta_svg <> ''
                ),
                cods_con_svg AS (
                    SELECT codigo_vehiculo, part_id AS codigo FROM paq_svg WHERE part_id <> ''
                    UNION
                    SELECT b.codigo_vehiculo, b.codigo_parte AS codigo
                    FROM c3d_bom b
                    JOIN paq_svg ps ON ps.codigo_vehiculo = b.codigo_vehiculo AND ps.carpeta = b.carpeta
                    WHERE b.codigo_parte <> ''
                    UNION
                    SELECT cp.codigo_vehiculo, cp.codigo_parte AS codigo
                    FROM catalogo_partes cp
                    JOIN paq_svg ps ON ps.codigo_vehiculo = cp.codigo_vehiculo AND ps.part_id = cp.codigo_subgrupo
                    WHERE cp.codigo_parte <> '' AND cp.codigo_subgrupo <> ''
                )
                UPDATE buscador_pm pm
                SET diag = 1
                FROM cods_con_svg cs
                WHERE pm.codigo_vehiculo = cs.codigo_vehiculo
                  AND pm.codigo = cs.codigo;
            """)

    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_bp_norm_prefix ON buscador_partes(norm text_pattern_ops);
        CREATE INDEX IF NOT EXISTS idx_bp_norm_trgm ON buscador_partes USING gin (norm gin_trgm_ops);
        CREATE INDEX IF NOT EXISTS idx_bp_nombre_trgm ON buscador_partes USING gin (nombre gin_trgm_ops);
        CREATE INDEX IF NOT EXISTS idx_bp_nombre_orig_trgm ON buscador_partes USING gin (nombre_orig gin_trgm_ops);
        CREATE INDEX IF NOT EXISTS idx_pm_modelo ON buscador_pm(codigo_vehiculo, codigo);
        CREATE INDEX IF NOT EXISTS idx_pm_rama ON buscador_pm(rama, codigo);
        CREATE INDEX IF NOT EXISTS idx_bm_comercial ON buscador_modelos(comercial);
        ANALYZE buscador_modelos;
        ANALYZE buscador_partes;
        ANALYZE buscador_pm;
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


@app.route('/api/cache/limpiar', methods=['POST'])
def api_limpiar_cache():
    limpiar_cache_memoria()
    return jsonify({'ok': True, 'mensaje': 'Caché en memoria limpiada'})


def _cargar_vins_en_memoria(cur) -> list[dict]:
    global _CACHE_VINS
    if _CACHE_VINS is not None:
        return _CACHE_VINS
    if tabla_existe(cur, "flota_sidebar_cache"):
        cur.execute("""
            SELECT vin, placa, codigo_vehiculo, division, marca, sub_marca,
                   modelo_bj, id_producto, modelo_comercial,
                   linea_producto, rango_gvw, modelo_oficial
            FROM flota_sidebar_cache
        """)
    else:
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
                   COALESCE(NULLIF(v.modelo_comercial, ''), NULLIF(m.marca, ''), 'FOTON') AS modelo_comercial,
                   '' AS linea_producto, '' AS rango_gvw, '' AS modelo_oficial
            FROM vehiculos_vin v
            LEFT JOIN (
                SELECT DISTINCT ON (UPPER(TRIM(vin))) 
                       UPPER(TRIM(vin)) AS vin, division, marca, sub_marca, modelo_bj, id_producto
                FROM vehiculos_maestro
                WHERE vin IS NOT NULL AND vin <> ''
            ) m ON UPPER(TRIM(m.vin)) = UPPER(TRIM(v.vin))
            WHERE {FILTRO_VIN_V}
            ORDER BY division, marca, sub_marca, id_producto, v.vin
        """)
    vins = [dict(r) for r in cur.fetchall()]
    _MAPA_VIN.clear()
    for v in vins:
        _MAPA_VIN[v['vin']] = v
    _CACHE_VINS = vins
    return vins


def precalentar_servidor():
    """Pre-carga en una sola sesión el esquema, flota de VINs, fotos y filtros (~1s al iniciar)."""
    global _buscador_listo, _precalentado_ok
    if _precalentado_ok:
        return
    try:
        with get_db(readonly=True) as cur:
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
            existentes = {r['table_name'] for r in cur.fetchall()}
            for t in ("flota_sidebar_cache", "fotos_partes_galeria", "c3d_paquetes", "c3d_hojas", "c3d_bom",
                      "diagramas_hojas", "diagramas_bom", "buscador_partes", "buscador_modelos", "buscador_pm"):
                _CACHE_TABLAS[t] = (t in existentes)
            if "buscador_partes" in existentes:
                _buscador_listo = True
            _cargar_vins_en_memoria(cur)
            codigos_con_foto(cur)
        _precalentado_ok = True
        print(f"[CACHE] Pre-calentamiento listo: {len(_MAPA_VIN):,} VINs y {len(_CACHE_CON_FOTO or ()):,} códigos con foto en RAM.", flush=True)
        if not os.environ.get("VERCEL"):
            threading.Thread(target=_precalentar_arboles_background, daemon=True).start()
    except Exception as e:
        print(f"[WARN] Pre-calentamiento parcial: {e}", flush=True)


@app.route('/api/vins')
def api_vins():
    global _CACHE_VINS_GZ
    acepta_gz = "gzip" in request.headers.get("Accept-Encoding", "").lower()
    if acepta_gz and _CACHE_VINS_GZ is not None:
        return Response(
            _CACHE_VINS_GZ,
            mimetype="application/json",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    if _CACHE_VINS is not None:
        vins = _CACHE_VINS
    else:
        with get_db(readonly=True) as cur:
            vins = _cargar_vins_en_memoria(cur)
    resp = jsonify(vins)
    if acepta_gz:
        import gzip as _gz_v
        _CACHE_VINS_GZ = _gz_v.compress(resp.get_data(), compresslevel=5)
        return Response(
            _CACHE_VINS_GZ,
            mimetype="application/json",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    return resp


@app.route('/api/tree/<vin>')
def api_tree(vin):
    v_mem = _MAPA_VIN.get(vin)
    cv_mem = v_mem['codigo_vehiculo'] if v_mem else None
    if cv_mem and cv_mem in _CACHE_TREE_POR_CV:
        return jsonify(_CACHE_TREE_POR_CV[cv_mem])

    with get_db(readonly=True) as cur:
        if cv_mem:
            codigo_vehiculo = cv_mem
        else:
            cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin,))
            fila_veh = cur.fetchone()
            if not fila_veh:
                return jsonify([])
            codigo_vehiculo = fila_veh['codigo_vehiculo']

        if codigo_vehiculo in _CACHE_TREE_POR_CV:
            return jsonify(_CACHE_TREE_POR_CV[codigo_vehiculo])

        con_diagrama = codigos_con_diagrama(cur, codigo_vehiculo)
        con_foto = codigos_con_foto(cur)

        cur.execute("""
            SELECT rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo
            FROM catalogo_partes
            WHERE codigo_vehiculo = %s
            ORDER BY rama, subgrupo, sub_subgrupo, codigo_parte
        """, (codigo_vehiculo,))
        partes = cur.fetchall()

    resultado = _construir_nodos_arbol(partes, con_diagrama, con_foto)
    _CACHE_TREE_POR_CV[codigo_vehiculo] = resultado
    return jsonify(resultado)


def _construir_nodos_arbol(partes, con_diagrama: set[str], con_foto: set[str]) -> list[dict]:
    def nodo(nombre, codigo=None, es_ensamble=False, icono_sistema=None):
        d = {
            'nombre': nombre,
            'codigo': codigo,
            'children': [],
            '_children_por_nombre': {},
            '_piezas_vistas': set(),
            'es_ensamble': es_ensamble,
            'tiene_imagen': bool(codigo) and codigo in con_diagrama,
            'tiene_modelo_3d': False,
            'tiene_foto': bool(codigo) and codigo in con_foto,
        }
        if icono_sistema:
            d['icono_sistema'] = icono_sistema
        return d

    ramas = {}
    for row in partes:
        rama_canonica, icono_cat = canonizar_rama(row['rama'])
        subgrupo = row['subgrupo']
        codigo_subgrupo = row['codigo_subgrupo']
        codigo_parte = row['codigo_parte']
        nombre_parte = row['nombre_parte']
        sub_subgrupo = row['sub_subgrupo'] or ''

        if rama_canonica not in ramas:
            ramas[rama_canonica] = nodo(rama_canonica, None, es_ensamble=True, icono_sistema=icono_cat)
        nodo_rama = ramas[rama_canonica]

        nombre_sub_limpio, cod_sub = partir_nivel(subgrupo)
        cod_sub_efectivo = cod_sub or codigo_subgrupo
        sub_key = cod_sub_efectivo or (nombre_sub_limpio or subgrupo or '').strip().lower()

        if sub_key not in nodo_rama['_children_por_nombre']:
            nuevo_sub = nodo(nombre_sub_limpio or subgrupo, cod_sub_efectivo, es_ensamble=True)
            nodo_rama['_children_por_nombre'][sub_key] = nuevo_sub
            nodo_rama['children'].append(nuevo_sub)
        nodo_subgrupo = nodo_rama['_children_por_nombre'][sub_key]

        nodo_actual = nodo_subgrupo
        if sub_subgrupo:
            for nivel_str in sub_subgrupo.split(' > '):
                nivel_str = nivel_str.strip()
                if not nivel_str:
                    continue
                nombre_limpio, cod_nivel = partir_nivel(nivel_str)
                n_key = cod_nivel or (nombre_limpio or nivel_str).lower()
                if n_key not in nodo_actual['_children_por_nombre']:
                    sub_nodo = nodo(nombre_limpio or nivel_str, cod_nivel, es_ensamble=True)
                    nodo_actual['_children_por_nombre'][n_key] = sub_nodo
                    nodo_actual['children'].append(sub_nodo)
                nodo_actual = nodo_actual['_children_por_nombre'][n_key]

        if codigo_parte and codigo_parte not in nodo_actual['_piezas_vistas']:
            nodo_actual['_piezas_vistas'].add(codigo_parte)
            nodo_actual['children'].append(nodo(nombre_parte or codigo_parte, codigo_parte, es_ensamble=False))

    def limpiar(n):
        n.pop('_children_por_nombre', None)
        n.pop('_piezas_vistas', None)
        for hijo in n['children']:
            limpiar(hijo)
        return n

    return [limpiar(r) for r in sorted(ramas.values(), key=lambda x: x['nombre'])]


def _precalentar_arboles_background():
    """Compila en segundo plano los árboles de todos los modelos en RAM (~15 ms para cualquier VIN)."""
    try:
        with get_db(readonly=True) as cur:
            con_foto = codigos_con_foto(cur)
            diag_por_cv: dict[str, set[str]] = {}
            if tabla_existe(cur, "c3d_paquetes") and tabla_existe(cur, "c3d_hojas"):
                cur.execute("""
                    SELECT DISTINCT p.codigo_vehiculo, p.part_id
                    FROM c3d_paquetes p
                    JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
                    WHERE h.ruta_svg <> '' AND p.part_id <> ''
                """)
                for r in cur.fetchall():
                    diag_por_cv.setdefault(r['codigo_vehiculo'], set()).add(r['part_id'])

            vins_por_cv: dict[str, int] = {}
            for v in (_CACHE_VINS or []):
                cv_v = v.get('codigo_vehiculo') or ''
                vins_por_cv[cv_v] = vins_por_cv.get(cv_v, 0) + 1

            cur.execute("""
                SELECT codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte, nombre_parte, sub_subgrupo
                FROM catalogo_partes
                ORDER BY codigo_vehiculo, rama, subgrupo, sub_subgrupo, codigo_parte
            """)
            por_cv: dict[str, list] = {}
            for row in cur.fetchall():
                por_cv.setdefault(row['codigo_vehiculo'], []).append(row)

            for cv_k, filas_cv in por_cv.items():
                diags = diag_por_cv.get(cv_k, set())
                _CACHE_TREE_POR_CV[cv_k] = _construir_nodos_arbol(filas_cv, diags, con_foto)
                piezas_set = {f['codigo_parte'] for f in filas_cv if f['codigo_parte']}
                subs_set = {(f['codigo_subgrupo'] or f['subgrupo']) for f in filas_cv}
                _CACHE_STATS_CV[cv_k] = {
                    'vins_mismo_modelo': vins_por_cv.get(cv_k, 1),
                    'subgrupos_total': len(subs_set),
                    'diagramas_disponibles': len(diags),
                    'piezas_con_foto': len(piezas_set & con_foto),
                    'piezas_total': len(piezas_set),
                }
        print(f"[CACHE] {len(_CACHE_TREE_POR_CV)} árboles completos de modelos pre-compilados en RAM.", flush=True)
    except Exception as e:
        print(f"[WARN] Pre-compilación background de árboles: {e}", flush=True)


@app.route('/api/vehiculo/<vin>')
def api_vehiculo(vin):
    v = _MAPA_VIN.get(vin)
    if v and v['codigo_vehiculo'] in _CACHE_STATS_CV:
        return jsonify({**v, **_CACHE_STATS_CV[v['codigo_vehiculo']]})
    with get_db(readonly=True) as cur:
        if not v:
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
            row_v = cur.fetchone()
            if not row_v:
                return jsonify({'error': 'VIN no encontrado'}), 404
            v = dict(row_v)

        cv = v['codigo_vehiculo']
        stats = _CACHE_STATS_CV.get(cv)
        if not stats:
            cur.execute(f"SELECT COUNT(*) AS total FROM vehiculos_vin WHERE codigo_vehiculo = %s AND {FILTRO_VIN}", (cv,))
            compartidos = cur.fetchone()['total']

            cur.execute("""
                SELECT COUNT(DISTINCT COALESCE(NULLIF(codigo_subgrupo, ''), subgrupo)) AS subgrupos,
                       ARRAY_AGG(DISTINCT codigo_parte) FILTER (WHERE codigo_parte <> '') AS piezas
                FROM catalogo_partes WHERE codigo_vehiculo = %s
            """, (cv,))
            agg = cur.fetchone()
            piezas_modelo = set(agg['piezas'] or [])
            con_foto_global = codigos_con_foto(cur)
            stats = {
                'vins_mismo_modelo': compartidos,
                'subgrupos_total': agg['subgrupos'] or 0,
                'diagramas_disponibles': len(codigos_con_diagrama(cur, cv)),
                'piezas_con_foto': len(piezas_modelo & con_foto_global),
                'piezas_total': len(piezas_modelo),
            }
            _CACHE_STATS_CV[cv] = stats

    return jsonify({**v, **stats})


@app.route('/api/parte/<codigo>')
def api_parte(codigo):
    vin_param = request.args.get('vin', '').strip()
    cv_param = request.args.get('cv', '').strip()
    view_param = request.args.get('view_id', '').strip()

    if vin_param and not cv_param and vin_param in _MAPA_VIN:
        cv_param = _MAPA_VIN[vin_param]['codigo_vehiculo']

    cache_key = (codigo, cv_param, view_param)
    if cache_key in _CACHE_PARTE:
        return jsonify(_CACHE_PARTE[cache_key])

    with get_db(readonly=True) as cur:
        if vin_param and not cv_param:
            cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin_param,))
            r_vin = cur.fetchone()
            if r_vin:
                cv_param = r_vin['codigo_vehiculo']

        info = resolver_codigo(cur, codigo, cv_preferido=cv_param)
        if not info:
            return jsonify({'error': 'Pieza no encontrada'}), 404

        cv_activo = cv_param or info.get('cv') or ""
        info_ctx = {**info, 'cv': cv_activo}

        # Conteo ultrarrápido desde índice buscador_pm + buscador_modelos (sin escanear catalogo_partes)
        vins_count, modelos_count, apariciones_list = 0, 0, []
        if tabla_existe(cur, "buscador_pm") and tabla_existe(cur, "buscador_modelos"):
            cur.execute("""
                SELECT COALESCE(SUM(bm.n_vins_real), 0) AS total_vins,
                       COUNT(DISTINCT bm.comercial) AS total_modelos
                FROM (SELECT DISTINCT codigo_vehiculo FROM buscador_pm WHERE codigo = %s) pm
                JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
            """, (codigo,))
            rc = cur.fetchone()
            vins_count = int(rc['total_vins'] or 0)
            modelos_count = int(rc['total_modelos'] or 0)

        if modelos_count == 0 and cv_activo:
            if tabla_existe(cur, "buscador_modelos"):
                cur.execute("""
                    SELECT COALESCE(NULLIF(n_vins_real, 0), NULLIF(n_total, 0), 1) AS total_vins
                    FROM buscador_modelos WHERE codigo_vehiculo = %s LIMIT 1
                """, (cv_activo,))
                rbm = cur.fetchone()
                if rbm:
                    modelos_count = 1
                    vins_count = int(rbm['total_vins'] or 1)
            if modelos_count == 0:
                modelos_count = 1
                vins_count = max(vins_count, 1)

        truncadas = vins_count > 5
        imagen_urls = urls_fotos(cur, codigo)
        subgrupo_cod = info.get('sub') or codigo

        diagramas = diagramas_c3d(cur, codigo, info_ctx)
        codigo_diagrama_padre = codigo
        if not diagramas and subgrupo_cod and subgrupo_cod != codigo:
            diagramas = diagramas_c3d(cur, subgrupo_cod, info_ctx)
            if diagramas:
                codigo_diagrama_padre = subgrupo_cod
        if not diagramas and info.get('cv') and info.get('cv') != cv_activo:
            diagramas = diagramas_c3d(cur, subgrupo_cod, info)
            if diagramas:
                codigo_diagrama_padre = subgrupo_cod

        n_hojas = len(diagramas)

        ferreteria_asociada = []
        if subgrupo_cod and cv_activo:
            cur.execute("""
                SELECT DISTINCT codigo_parte, nombre_parte
                FROM catalogo_partes
                WHERE codigo_vehiculo = %s
                  AND codigo_subgrupo = %s
                  AND (codigo_parte ~ '^[QSL][0-9]' OR nombre_parte ILIKE '%%perno%%' OR nombre_parte ILIKE '%%tornillo%%' OR nombre_parte ILIKE '%%arandela%%' OR nombre_parte ILIKE '%%bolt%%' OR nombre_parte ILIKE '%%nut%%' OR nombre_parte ILIKE '%%screw%%' OR nombre_parte ILIKE '%%washer%%')
                  AND codigo_parte <> %s
                LIMIT 6
            """, (cv_activo, subgrupo_cod, codigo))
            ferreteria_asociada = cur.fetchall()

        bom_items = obtener_bom_subgrupo(cur, subgrupo_cod, cv_activo, view_param or "__ALL__")
        if not bom_items and info.get('cv') and info.get('cv') != cv_activo:
            bom_items = obtener_bom_subgrupo(cur, subgrupo_cod, info['cv'], view_param or "__ALL__")

        callout_pieza = ""
        view_pieza = ""
        for b in bom_items:
            if (b.get('codigo_parte') or '').strip().upper() == codigo.strip().upper():
                callout_pieza = str(b.get('callout') or '')
                vistas_b = b.get('vistas') or []
                view_pieza = vistas_b[0] if vistas_b else (b.get('view_id') or '')
                break

    rama_limpia, _ = canonizar_rama(info.get('rama') or '')
    resp_obj = {
        'codigo': codigo,
        'tipo_item': info.get('tipo', 'pieza'),
        'rama': rama_limpia,
        'subgrupo_codigo': codigo_diagrama_padre if diagramas else subgrupo_cod,
        'callout_pieza': callout_pieza,
        'view_pieza': view_pieza,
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
    }
    if len(_CACHE_PARTE) > 1500:
        _CACHE_PARTE.clear()
    _CACHE_PARTE[cache_key] = resp_obj
    return jsonify(resp_obj)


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
    global _CACHE_FILTROS
    if _CACHE_FILTROS is not None:
        return jsonify(_CACHE_FILTROS)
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

    _CACHE_FILTROS = {'comerciales': comerciales, 'ramas': ramas}
    return jsonify(_CACHE_FILTROS)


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
    with get_db(readonly=True) as cur:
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
            if tiene_columna(cur, "buscador_partes", "nombre_orig"):
                condiciones.append("(p.norm ILIKE '%%' || %s || '%%' OR p.nombre ILIKE '%%' || %s || '%%' OR COALESCE(p.nombre_orig, '') ILIKE '%%' || %s || '%%')")
                params.extend([qn, q, q])
            else:
                condiciones.append("(p.norm ILIKE '%%' || %s || '%%' OR p.nombre ILIKE '%%' || %s || '%%')")
                params.extend([qn, q])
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
        offset = (page - 1) * per_page
        cur.execute(f"""
            SELECT p.codigo, p.nombre, p.tipo, p.rama, p.tiene_foto,
                   COUNT(*) OVER() AS total_full
            FROM buscador_partes p
            WHERE {where_clause}
            ORDER BY (p.norm = %s) DESC, (p.norm ILIKE %s || '%%') DESC, p.codigo
            LIMIT %s OFFSET %s
        """, params + [qn, qn, per_page, offset])
        pagina = cur.fetchall()
        total = pagina[0]['total_full'] if pagina else 0

        vins = []
        q_vin = re.sub(r"[^A-Za-z0-9]", "", q).upper()
        if page == 1 and len(q_vin) >= 4 and " " not in q and _CACHE_VINS:
            for vm in _CACHE_VINS:
                if q_vin in vm['vin'].upper() or q_vin in (vm.get('placa') or '').upper():
                    vins.append({
                        'vin': vm['vin'],
                        'codigo_vehiculo': vm['codigo_vehiculo'],
                        'comercial': f"{vm['modelo_comercial']} {vm['modelo_bj']}".strip()
                    })
                    if len(vins) >= 25:
                        break

        codigos_pag = [p['codigo'] for p in pagina]
        pm_por_codigo = {}
        fotos_por_codigo = {}
        inv_por_codigo = {}
        if codigos_pag:
            cur.execute("""
                SELECT pm.codigo, pm.codigo_vehiculo, pm.rama, pm.diag, m.comercial, m.n_vins_real
                FROM buscador_pm pm
                LEFT JOIN buscador_modelos m ON m.codigo_vehiculo = pm.codigo_vehiculo
                WHERE pm.codigo = ANY(%s)
            """, (codigos_pag,))
            for row_pm in cur.fetchall():
                pm_por_codigo.setdefault(row_pm['codigo'], []).append(row_pm)

            cods_con_foto = [p['codigo'] for p in pagina if p['tiene_foto']]
            if cods_con_foto and tabla_existe(cur, "fotos_partes_galeria"):
                cur.execute("""
                    SELECT DISTINCT ON (codigo_parte) codigo_parte, ruta_foto, codigo_vehiculo
                    FROM fotos_partes_galeria
                    WHERE codigo_parte = ANY(%s)
                    ORDER BY codigo_parte, indice_foto
                """, (cods_con_foto,))
                usar_cdn_busq = bool(
                    SUPABASE_URL
                    and SUPABASE_STORAGE_ENABLED
                    and (FORZAR_CLOUD_MEDIA or not FOTOS_PARTES_DIR.exists())
                )
                for rf in cur.fetchall():
                    ruta_f = (rf['ruta_foto'] or '').replace('\\', '/').strip()
                    if not ruta_f:
                        continue
                    partes_f = ruta_f.split('/')
                    nom_f = partes_f[-1]
                    if usar_cdn_busq:
                        fotos_por_codigo[rf['codigo_parte']] = _url_supabase_public(f"fotos_unicas/{Path(nom_f).stem}.webp")
                    else:
                        carp_f = partes_f[-2] if len(partes_f) >= 2 else (rf['codigo_vehiculo'] or 'general')
                        fotos_por_codigo[rf['codigo_parte']] = f"/fotos/{carp_f}/{nom_f}"

            if tabla_existe(cur, "inventario_precios"):
                cur.execute("""
                    SELECT codigo_parte, stock, precio_pen, precio_usd, ubicacion
                    FROM inventario_precios
                    WHERE codigo_parte = ANY(%s)
                """, (codigos_pag,))
                for ri in cur.fetchall():
                    inv_por_codigo[ri['codigo_parte']] = {
                        'stock': int(ri['stock'] or 0),
                        'precio_pen': float(ri['precio_pen'] or 0),
                        'precio_usd': float(ri['precio_usd'] or 0),
                        'ubicacion': ri['ubicacion'] or '',
                    }

        items = []
        for p in pagina:
            cod = p['codigo']
            filas_pm = pm_por_codigo.get(cod, [])
            cvs_cod = list({r['codigo_vehiculo'] for r in filas_pm if r['codigo_vehiculo']})
            comerciales = sorted({r['comercial'] for r in filas_pm if r['comercial']})
            n_vins = sum(r['n_vins_real'] or 0 for r in filas_pm)
            tiene_diag = any(r['diag'] == 1 for r in filas_pm)
            inv_cod = inv_por_codigo.get(cod) or {}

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
                'foto_url': fotos_por_codigo.get(cod, ''),
                'tiene_diagrama': tiene_diag,
                'tiene_modelo_3d': False,
                'stock': inv_cod.get('stock'),
                'precio_pen': inv_cod.get('precio_pen'),
                'precio_usd': inv_cod.get('precio_usd'),
                'ubicacion': inv_cod.get('ubicacion', ''),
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
    global _CACHE_MAESTRO_FILTROS
    if _CACHE_MAESTRO_FILTROS is not None:
        return jsonify(_CACHE_MAESTRO_FILTROS)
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

    _CACHE_MAESTRO_FILTROS = {
        'divisiones': divisiones,
        'modelos_bj': modelos_bj,
        'marcas': marcas
    }
    return jsonify(_CACHE_MAESTRO_FILTROS)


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

    with get_db(readonly=True) as cur:
        if where_sql == "1=1":
            if getattr(app, "_maestro_total_cache", None) is None:
                cur.execute("SELECT COUNT(*) AS total FROM vehiculos_maestro")
                app._maestro_total_cache = cur.fetchone()['total']
            total = app._maestro_total_cache
            cur.execute("""
                SELECT m.id, m.vin, m.estado_vin, m.id_producto, m.marca, m.sub_marca,
                       m.linea_producto_es, m.rango_gvw, m.division, m.modelo_bj,
                       m.modelo_oficial, COALESCE(m.vins_mismo_id, 0)::integer AS vins_mismo_id
                FROM vehiculos_maestro m
                ORDER BY m.id ASC
                LIMIT %s OFFSET %s
            """, [per_page, offset])
            filas_raw = cur.fetchall()
        else:
            cur.execute(f"""
                SELECT m.id, m.vin, m.estado_vin, m.id_producto, m.marca, m.sub_marca,
                       m.linea_producto_es, m.rango_gvw, m.division, m.modelo_bj,
                       m.modelo_oficial, COALESCE(m.vins_mismo_id, 0)::integer AS vins_mismo_id,
                       COUNT(*) OVER() AS total_full
                FROM vehiculos_maestro m
                WHERE {where_sql}
                ORDER BY m.id ASC
                LIMIT %s OFFSET %s
            """, params + [per_page, offset])
            filas_raw = cur.fetchall()
            total = filas_raw[0]['total_full'] if filas_raw else 0

    filas = []
    for r in filas_raw:
        d = dict(r)
        d.pop('total_full', None)
        d['tiene_catalogo_epc'] = bool(d.get('vin') and d['vin'] in _MAPA_VIN)
        filas.append(d)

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
# ============================================================================
# CLIENTE OBJECT STORAGE: SUPABASE STORAGE CDN + FALLBACK S3 (24/7 SIN PC LOCAL)
# ============================================================================
import gzip
import re as _re_supa
import boto3
from botocore.config import Config as BotoConfig
from flask import redirect, Response
import httpx as _httpx

_s3_client = None
_http_media_client = None
_presigned_cache: dict[str, tuple[float, str]] = {}
FORZAR_CLOUD_MEDIA = os.environ.get("FORZAR_CLOUD_MEDIA", "0").strip() == "1"


def _detectar_supabase_url() -> str:
    explicit = os.environ.get("SUPABASE_URL", "").strip().strip('"').rstrip("/")
    if explicit:
        return explicit
    supa_db = os.environ.get("SUPABASE_DATABASE_URL", "").strip()
    m = _re_supa.search(r"postgres\.([a-z0-9]{15,30})", supa_db)
    if m:
        return f"https://{m.group(1)}.supabase.co"
    return ""


SUPABASE_URL = _detectar_supabase_url()
SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET", "foton-epc").strip().strip('"')
SUPABASE_STORAGE_ENABLED = (
    os.environ.get("SUPABASE_STORAGE_ENABLED", "").strip() == "1"
    or bool(os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip())
)

R2_PUBLIC_URL = os.environ.get("R2_PUBLIC_URL", "").strip().strip('"').rstrip("/")
S3_BUCKET = (
    os.environ.get("R2_BUCKET_NAME")
    or os.environ.get("S3_BUCKET_NAME")
    or ("foton-epc" if os.environ.get("R2_ENDPOINT_URL") else "assets")
).strip().strip('"')


def get_http_media_client():
    global _http_media_client
    if _http_media_client is None:
        _http_media_client = _httpx.Client(timeout=15.0, follow_redirects=True)
    return _http_media_client


def get_s3_client():
    global _s3_client
    if _s3_client is None:
        ep = (os.environ.get("R2_ENDPOINT_URL") or os.environ.get("AWS_ENDPOINT_URL_S3") or "").strip().strip('"')
        ak = (os.environ.get("R2_ACCESS_KEY_ID") or os.environ.get("AWS_ACCESS_KEY_ID") or "").strip().strip('"')
        sk = (os.environ.get("R2_SECRET_ACCESS_KEY") or os.environ.get("AWS_SECRET_ACCESS_KEY") or "").strip().strip('"')
        reg = (os.environ.get("AWS_REGION") or "auto").strip().strip('"')
        if "r2.cloudflarestorage.com" in ep.lower():
            reg = "auto"
        if ep and ak and sk:
            _s3_client = boto3.client(
                "s3",
                endpoint_url=ep,
                aws_access_key_id=ak,
                aws_secret_access_key=sk,
                region_name=reg,
                config=BotoConfig(s3={"addressing_style": "path"}, signature_version="s3v4"),
            )
    return _s3_client


def _url_supabase_public(key: str) -> str:
    return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_STORAGE_BUCKET}/{key.lstrip('/')}"


def _url_cloud_objeto(s3_key: str) -> str | None:
    if R2_PUBLIC_URL:
        return f"{R2_PUBLIC_URL}/{s3_key}"
    s3 = get_s3_client()
    if not s3:
        return None
    import time as _t
    ahora = _t.time()
    cached = _presigned_cache.get(s3_key)
    if cached and cached[0] > ahora:
        return cached[1]
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": S3_BUCKET, "Key": s3_key},
        ExpiresIn=86400,
    )
    if len(_presigned_cache) > 10000:
        _presigned_cache.clear()
    _presigned_cache[s3_key] = (ahora + 80000, url)
    return url


def _resolver_archivo_seguro(base_dir: Path, subpath: str) -> Path | None:
    if FORZAR_CLOUD_MEDIA:
        return None
    try:
        base_res = base_dir.resolve()
        target = (base_res / subpath).resolve()
        target.relative_to(base_res)
        if target.exists() and target.is_file():
            return target
    except (ValueError, OSError):
        return None
    return None


@app.route('/diagramas/<path:subpath>')
def serve_diagrama(subpath):
    target = _resolver_archivo_seguro(DIAGRAMAS_DIR, subpath)
    if target:
        return send_from_directory(target.parent, target.name)
    url = _url_cloud_objeto(f"diagramas/{subpath}")
    if url:
        return redirect(url)
    return jsonify({"error": "Diagrama no encontrado", "ruta": subpath}), 404


@app.route('/c3d/<path:subpath>')
def serve_c3d(subpath):
    mimetype = "image/svg+xml" if subpath.lower().endswith(".svg") else "application/xml"
    if subpath in _CACHE_SVG_BYTES:
        return Response(_CACHE_SVG_BYTES[subpath], mimetype=mimetype, headers={"Cache-Control": "public, max-age=604800, s-maxage=2592000, stale-while-revalidate=2592000"})

    target = _resolver_archivo_seguro(C3D_DIR, subpath)
    if target:
        return send_from_directory(target.parent, target.name)

    if SUPABASE_URL and SUPABASE_STORAGE_ENABLED:
        cli = get_http_media_client()
        for suf in (".gz", ""):
            try:
                r = cli.get(_url_supabase_public(f"c3d/{subpath}{suf}"))
                if r.status_code == 200:
                    contenido = r.content
                    if suf == ".gz" or contenido[:2] == b"\x1f\x8b":
                        contenido = gzip.decompress(contenido)
                    if len(_CACHE_SVG_BYTES) > 60:
                        _CACHE_SVG_BYTES.clear()
                    _CACHE_SVG_BYTES[subpath] = contenido
                    return Response(contenido, mimetype=mimetype, headers={"Cache-Control": "public, max-age=604800, s-maxage=2592000, stale-while-revalidate=2592000"})
            except Exception:
                pass

    s3 = get_s3_client()
    if s3:
        try:
            obj = s3.get_object(Bucket=S3_BUCKET, Key=f"c3d/{subpath}")
            contenido = obj["Body"].read()
            if obj.get("ContentEncoding") == "gzip" or contenido[:2] == b"\x1f\x8b":
                contenido = gzip.decompress(contenido)
            return Response(contenido, mimetype=mimetype, headers={"Cache-Control": "public, max-age=604800, s-maxage=2592000, stale-while-revalidate=2592000"})
        except Exception as e:
            return jsonify({"error": f"Plano C3D no encontrado en Object Storage: {e}", "ruta": subpath}), 404
    return jsonify({"error": "Plano C3D no encontrado", "ruta": subpath}), 404


@app.route('/fotos/<path:subpath>')
def serve_foto(subpath):
    target = _resolver_archivo_seguro(FOTOS_PARTES_DIR, subpath)
    if target:
        return send_from_directory(target.parent, target.name)

    nombre_archivo = Path(subpath).name
    if SUPABASE_URL and SUPABASE_STORAGE_ENABLED:
        stem = Path(nombre_archivo).stem
        return redirect(_url_supabase_public(f"fotos_unicas/{stem}.webp"))

    url = _url_cloud_objeto(f"fotos_unicas/{nombre_archivo}")
    if url:
        return redirect(url)
    if not FORZAR_CLOUD_MEDIA and FOTOS_PARTES_DIR.exists():
        coincidencias = list(FOTOS_PARTES_DIR.glob(f"**/{nombre_archivo}"))
        if coincidencias:
            return send_from_directory(coincidencias[0].parent, coincidencias[0].name)
    return jsonify({"error": "Foto no encontrada", "solicitada": subpath}), 404


# ============================================================================
# SERVICIOS ENTERPRISE V2.0 (AUTOCOMPLETADO, COMPATIBILIDAD Y KITS RÁPIDOS)
# ============================================================================
from epc_servicios_pro import crear_blueprint_enterprise

app.register_blueprint(
    crear_blueprint_enterprise(
        get_db_fn=get_db,
        mapa_vin=_MAPA_VIN,
        asegurar_buscador_fn=asegurar_buscador,
        cargar_vins_fn=_cargar_vins_en_memoria,
        fotos_dir=FOTOS_PARTES_DIR,
    )
)


# ============================================================================
# COPILOT Y MAESTRO CATALOGADOR IA FOTON (MULTI-HERRAMIENTA)
# ============================================================================
from epc_agente_ia import ejecutar_consulta_agente, construir_catalogo_modelos_resumen


@app.route('/api/agente/modelos-bj')
def api_agente_modelos_bj():
    """Devuelve las familias comerciales y series BJ agrupadas con un VIN representativo listo para elegir."""
    if not _MAPA_VIN:
        with get_db(readonly=True) as cur:
            _cargar_vins_en_memoria(cur)
    resumen = construir_catalogo_modelos_resumen(_MAPA_VIN)
    # Agrupar por marca comercial con sus variantes principales (sub_marca + BJ + plataforma)
    familias = {}
    for g in resumen:
        marca = g['marca']
        lista_m = familias.setdefault(marca, [])
        # Evitar repetir misma combinación sub_marca + modelo_bj si ya hay una representativa con más VINs
        ya = any(x['sub_marca'] == g['sub_marca'] and x['modelo_bj'] == g['modelo_bj'] and x['codigo_vehiculo'] == g['codigo_vehiculo'] for x in lista_m)
        if not ya and len(lista_m) < 8:
            lista_m.append(g)
    return jsonify({'familias': familias})


@app.route('/api/agente/consultar', methods=['POST'])
def api_agente_consultar():
    datos = request.get_json(silent=True) or {}
    pregunta = (datos.get("consulta") or "").strip()
    vin_contexto = (datos.get("vin_contexto") or "").strip()
    parte_contexto = (datos.get("parte_contexto") or "").strip()
    historial = datos.get("historial") or []
    imagenes = datos.get("imagenes") or []

    if not pregunta and not imagenes:
        return jsonify({"error": "Escribe una consulta o pega/adjunta una fotografía (Ctrl+V)"}), 400

    if not _MAPA_VIN:
        with get_db(readonly=True) as cur:
            _cargar_vins_en_memoria(cur)

    try:
        resultado = ejecutar_consulta_agente(
            pregunta=pregunta,
            historial=historial,
            vin_contexto=vin_contexto,
            parte_contexto=parte_contexto,
            get_db_fn=get_db,
            mapa_vin=_MAPA_VIN,
            urls_fotos_fn=urls_fotos,
            diagramas_c3d_fn=diagramas_c3d,
            obtener_bom_fn=obtener_bom_subgrupo,
            imagenes=imagenes,
        )
        return jsonify(resultado)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Error del especialista IA: {str(e)}"}), 500


@app.route('/healthz')
def healthz():
    return jsonify({"status": "ok", "vins_en_ram": len(_MAPA_VIN)})


@app.before_request
def _hook_precalentar():
    if _precalentado_ok or request.path.startswith('/static/') or request.path in ('/', '/healthz', '/favicon.ico'):
        return
    with _precalentado_lock:
        if not _precalentado_ok:
            precalentar_servidor()


# ============================================================================
# INICIALIZACIÓN DEL SERVIDOR
# ============================================================================
if __name__ == '__main__':
    precalentar_servidor()
    asegurar_buscador()
    PORT = int(os.environ.get('PORT') or os.environ.get('EPC_PORT') or 5000)

    if '--dev' in sys.argv:
        app.run(debug=True, host='127.0.0.1', port=PORT)
    else:
        from waitress import serve
        print(f"EPC FOTON PostgreSQL activo en http://0.0.0.0:{PORT}", flush=True)
        serve(app, host='0.0.0.0', port=PORT, threads=8)