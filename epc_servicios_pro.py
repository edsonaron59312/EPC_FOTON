"""
epc_servicios_pro.py — Servicios Enterprise v2.5 para FOTON EPC:
  1. GET  /api/autocompletar             -> Omnibar instantánea con fotos WebP, stock/precio y badge de compatibilidad.
  2. GET  /api/compatibilidad/<cod>      -> Matriz de compatibilidad cruzada entre series BJ, plataformas y códigos hermanos en plano.
  3. GET  /api/kits/<vin>                -> Generador automático de Kits Comerciales por chasis (Filtros, Embrague, Frenos, Refrigeración, Suspensión).
  4. GET  /api/sistemas-resumen/<v>      -> Miniaturas reales de planos SVG por sistema para el Mosaico Visual Enterprise.
  5. GET/POST /api/inventario/*          -> Consulta en lote, edición unitaria e importación masiva CSV/Excel de Stock, Precios (S/ y USD) y Ubicación.
  6. GET/POST /api/cotizaciones/*        -> Historial y persistencia en la nube (Supabase) de Proformas Comerciales compartibles por link.
  7. GET/POST /api/flota/etiquetas*      -> CRM ligero de flota: asignación de Cliente / Empresa, Placa actual y WhatsApp por chasis VIN.
"""
import csv
import io
import json
import os
import random
import re
from datetime import datetime
from pathlib import Path
from flask import Blueprint, jsonify, request
from psycopg2.extras import execute_values
from epc_catalogo_utils import canonizar_rama


def _norm_cod(txt: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (txt or "").upper())


def crear_blueprint_enterprise(*, get_db_fn, mapa_vin: dict, asegurar_buscador_fn, cargar_vins_fn, fotos_dir: Path):
    bp = Blueprint("epc_enterprise_v2", __name__)

    _cache_kits_cv = {}
    _cache_compat = {}
    _cache_previews_cv = {}
    _tablas_comerciales_ok = {"ready": False}

    def _asegurar_tablas_comerciales(cur):
        if _tablas_comerciales_ok["ready"]:
            return
        cur.execute("""
            CREATE TABLE IF NOT EXISTS inventario_precios (
                codigo_parte VARCHAR(100) PRIMARY KEY,
                stock INTEGER NOT NULL DEFAULT 0,
                precio_pen NUMERIC(12,2) NOT NULL DEFAULT 0,
                precio_usd NUMERIC(12,2) NOT NULL DEFAULT 0,
                ubicacion VARCHAR(80) NOT NULL DEFAULT '',
                marca_repuesto VARCHAR(80) NOT NULL DEFAULT 'OEM FOTON',
                actualizado_en TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS cotizaciones_guardadas (
                id SERIAL PRIMARY KEY,
                codigo_cot VARCHAR(36) UNIQUE NOT NULL,
                cliente VARCHAR(200) NOT NULL DEFAULT '',
                telefono VARCHAR(50) NOT NULL DEFAULT '',
                referencia VARCHAR(120) NOT NULL DEFAULT '',
                asesor VARCHAR(120) NOT NULL DEFAULT '',
                moneda VARCHAR(5) NOT NULL DEFAULT 'PEN',
                incluye_igv BOOLEAN NOT NULL DEFAULT TRUE,
                descuento_pct NUMERIC(5,2) NOT NULL DEFAULT 0,
                subtotal NUMERIC(12,2) NOT NULL DEFAULT 0,
                igv NUMERIC(12,2) NOT NULL DEFAULT 0,
                total NUMERIC(12,2) NOT NULL DEFAULT 0,
                notas TEXT NOT NULL DEFAULT '',
                items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                creado_en TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS clientes_flota_notas (
                vin VARCHAR(30) PRIMARY KEY,
                cliente_nombre VARCHAR(180) NOT NULL DEFAULT '',
                placa_actual VARCHAR(30) NOT NULL DEFAULT '',
                telefono VARCHAR(50) NOT NULL DEFAULT '',
                notas TEXT NOT NULL DEFAULT '',
                actualizado_en TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """)
        _tablas_comerciales_ok["ready"] = True

    def _consultar_inventario_lote(cur, codigos: list) -> dict:
        if not codigos:
            return {}
        try:
            cur.execute("""
                SELECT codigo_parte, stock, precio_pen, precio_usd, ubicacion, marca_repuesto
                FROM inventario_precios
                WHERE codigo_parte = ANY(%s)
            """, (codigos,))
            out = {}
            for r in cur.fetchall():
                out[r["codigo_parte"]] = {
                    "stock": int(r["stock"] or 0),
                    "precio_pen": float(r["precio_pen"] or 0),
                    "precio_usd": float(r["precio_usd"] or 0),
                    "ubicacion": r["ubicacion"] or "",
                    "marca_repuesto": r["marca_repuesto"] or "OEM FOTON",
                }
            return out
        except Exception:
            return {}

    def _construir_mapa_fotos_lote(cur, codigos: list) -> dict:
        if not codigos:
            return {}
        cur.execute("""
            SELECT DISTINCT ON (codigo_parte) codigo_parte, ruta_foto, codigo_vehiculo
            FROM fotos_partes_galeria
            WHERE codigo_parte = ANY(%s)
            ORDER BY codigo_parte, indice_foto
        """, (codigos,))
        supa_base = os.environ.get("SUPABASE_URL", "").strip().strip('"').rstrip("/")
        if not supa_base:
            m_s = re.search(r"postgres\.([a-z0-9]{15,30})", os.environ.get("SUPABASE_DATABASE_URL", ""))
            if m_s:
                supa_base = f"https://{m_s.group(1)}.supabase.co"
        supa_bkt = os.environ.get("SUPABASE_STORAGE_BUCKET", "foton-epc").strip().strip('"')
        forzar_cloud = os.environ.get("FORZAR_CLOUD_MEDIA", "0").strip() == "1"
        usar_cdn = bool(
            supa_base
            and (os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip() or os.environ.get("SUPABASE_STORAGE_ENABLED", "") == "1")
            and (forzar_cloud or not fotos_dir.exists())
        )
        out = {}
        for rf in cur.fetchall():
            ruta = (rf["ruta_foto"] or "").replace("\\", "/").strip()
            if not ruta:
                continue
            partes_r = ruta.split("/")
            nombre_f = partes_r[-1]
            if usar_cdn:
                stem = Path(nombre_f).stem
                out[rf["codigo_parte"]] = f"{supa_base}/storage/v1/object/public/{supa_bkt}/fotos_unicas/{stem}.webp"
            else:
                carpeta_r = partes_r[-2] if len(partes_r) >= 2 else (rf["codigo_vehiculo"] or "general")
                out[rf["codigo_parte"]] = f"/fotos/{carpeta_r}/{nombre_f}"
        return out

    @bp.route("/api/autocompletar")
    def api_autocompletar():
        q = (request.args.get("q") or "").strip()
        vin = (request.args.get("vin") or "").strip().upper()
        if len(q) < 2:
            return jsonify({"partes": [], "vins": []})

        asegurar_buscador_fn()
        qn = _norm_cod(q)

        with get_db_fn(readonly=True) as cur:
            if not mapa_vin:
                cargar_vins_fn(cur)

            cv_activo = (mapa_vin.get(vin) or {}).get("codigo_vehiculo") or ""

            # 1) Vehículos sugeridos rápidos (VIN, placa o serie BJ)
            vins_sug = []
            if len(qn) >= 3:
                q_up = q.upper()
                for v in mapa_vin.values():
                    blob = f"{v['vin']} {v.get('placa','')} {v.get('sub_marca','')} {v.get('modelo_bj','')}".upper()
                    if q_up in blob or qn in v["vin"].upper():
                        vins_sug.append({
                            "vin": v["vin"],
                            "placa": v.get("placa") or "",
                            "modelo": f"{v.get('sub_marca') or v.get('modelo_comercial') or 'FOTON'} {('· ' + v['modelo_bj']) if v.get('modelo_bj') else ''}".strip(),
                            "codigo_vehiculo": v.get("codigo_vehiculo") or "",
                        })
                        if len(vins_sug) >= 3:
                            break

            # 2) Repuestos instantáneos priorizando coincidencia de código, foto disponible y compatibilidad con VIN activo
            cur.execute("""
                SELECT p.codigo, p.nombre, p.tipo, p.rama, p.tiene_foto,
                       EXISTS (
                           SELECT 1 FROM buscador_pm pmv
                           WHERE pmv.codigo = p.codigo AND (%s <> '' AND pmv.codigo_vehiculo = %s)
                       ) AS en_vin_activo,
                       EXISTS (
                           SELECT 1 FROM buscador_pm pmd
                           WHERE pmd.codigo = p.codigo AND pmd.diag = 1
                       ) AS tiene_plano
                FROM buscador_partes p
                WHERE (
                    (%s <> '' AND p.norm ILIKE '%%' || %s || '%%')
                    OR p.nombre ILIKE '%%' || %s || '%%'
                    OR COALESCE(p.nombre_orig, '') ILIKE '%%' || %s || '%%'
                )
                ORDER BY
                    (p.norm = %s) DESC,
                    (CASE WHEN %s <> '' THEN EXISTS (SELECT 1 FROM buscador_pm pmx WHERE pmx.codigo = p.codigo AND pmx.codigo_vehiculo = %s) ELSE FALSE END) DESC,
                    (p.norm ILIKE %s || '%%') DESC,
                    p.tiene_foto DESC,
                    p.codigo ASC
                LIMIT 8
            """, (cv_activo, cv_activo, qn, qn, q, q, qn, cv_activo, cv_activo, qn))
            filas = cur.fetchall()

            cods_todos = [r["codigo"] for r in filas]
            cods_foto = [r["codigo"] for r in filas if r["tiene_foto"]]
            mapa_f = _construir_mapa_fotos_lote(cur, cods_foto)
            mapa_inv = _consultar_inventario_lote(cur, cods_todos)

            partes = []
            for r in filas:
                inv = mapa_inv.get(r["codigo"]) or {}
                partes.append({
                    "codigo": r["codigo"],
                    "nombre": r["nombre"] or r["codigo"],
                    "tipo": r["tipo"],
                    "rama": r["rama"] or "",
                    "foto_url": mapa_f.get(r["codigo"], ""),
                    "tiene_plano": bool(r["tiene_plano"]),
                    "compatible_vin_activo": bool(r["en_vin_activo"]) if cv_activo else None,
                    "stock": inv.get("stock"),
                    "precio_pen": inv.get("precio_pen"),
                    "precio_usd": inv.get("precio_usd"),
                })

        return jsonify({"partes": partes, "vins": vins_sug})

    @bp.route("/api/compatibilidad/<codigo>")
    def api_compatibilidad(codigo: str):
        cod = (codigo or "").strip()
        if not cod:
            return jsonify({"error": "Código requerido"}), 400
        if cod in _cache_compat:
            return jsonify(_cache_compat[cod])

        asegurar_buscador_fn()
        with get_db_fn(readonly=True) as cur:
            if not mapa_vin:
                cargar_vins_fn(cur)

            cur.execute("SELECT codigo, nombre, rama, tipo, tiene_foto FROM buscador_partes WHERE codigo = %s LIMIT 1", (cod,))
            info_p = cur.fetchone()

            cur.execute("""
                SELECT pm.codigo_vehiculo,
                       MAX(pm.rama) AS rama,
                       MAX(pm.diag) AS tiene_diag,
                       COALESCE(bm.comercial, pm.codigo_vehiculo) AS comercial,
                       COALESCE(bm.modelo_bj, '') AS modelo_bj,
                       COALESCE(bm.division, '') AS division,
                       COALESCE(bm.n_vins_real, 0) AS n_vins
                FROM buscador_pm pm
                LEFT JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
                WHERE pm.codigo = %s
                GROUP BY pm.codigo_vehiculo, bm.comercial, bm.modelo_bj, bm.division, bm.n_vins_real
                ORDER BY COALESCE(bm.n_vins_real, 0) DESC, bm.comercial ASC
            """, (cod,))
            filas_pm = cur.fetchall()

            # Buscar un VIN ejemplo real en memoria para cada codigo_vehiculo
            vin_por_cv = {}
            for v in mapa_vin.values():
                cv_v = v.get("codigo_vehiculo") or ""
                if cv_v and cv_v not in vin_por_cv:
                    vin_por_cv[cv_v] = v["vin"]

            plataformas = []
            modelos_set = set()
            total_vins = 0
            for r in filas_pm:
                cv_r = r["codigo_vehiculo"]
                com = r["comercial"] or cv_r
                modelos_set.add(com)
                nv = int(r["n_vins"] or 0)
                total_vins += nv
                plataformas.append({
                    "comercial": com,
                    "modelo_bj": r["modelo_bj"] or "",
                    "division": r["division"] or "",
                    "codigo_vehiculo": cv_r,
                    "n_vins": nv,
                    "rama": canonizar_rama(r["rama"] or "")[0],
                    "tiene_plano": bool(r["tiene_diag"]),
                    "vin_ejemplo": vin_por_cv.get(cv_r, ""),
                })

            # Buscar códigos variantes/hermanos que ocupan exactamente el mismo globo en el mismo plano C3D
            cur.execute("""
                WITH ubicaciones AS (
                    SELECT DISTINCT codigo_vehiculo, carpeta, globo
                    FROM c3d_bom
                    WHERE codigo_parte = %s AND globo <> ''
                    LIMIT 12
                )
                SELECT DISTINCT b.codigo_parte,
                       COALESCE(NULLIF(b.nombre_en, ''), b.nombre_zh, b.codigo_parte) AS nombre,
                       b.globo,
                       p.part_id AS subgrupo_codigo
                FROM c3d_bom b
                JOIN ubicaciones u
                  ON u.codigo_vehiculo = b.codigo_vehiculo
                 AND u.carpeta = b.carpeta
                 AND u.globo = b.globo
                JOIN c3d_paquetes p
                  ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                WHERE b.codigo_parte <> %s AND b.codigo_parte <> ''
                LIMIT 10
            """, (cod, cod))
            hermanos = [dict(h) for h in cur.fetchall()]
            fotos_h = _construir_mapa_fotos_lote(cur, [h["codigo_parte"] for h in hermanos])
            for h in hermanos:
                h["foto_url"] = fotos_h.get(h["codigo_parte"], "")

        res = {
            "codigo": cod,
            "nombre": (info_p["nombre"] if info_p else cod),
            "total_modelos": len(modelos_set),
            "total_plataformas": len(plataformas),
            "total_vins": total_vins,
            "plataformas": plataformas,
            "variantes_mismo_globo": hermanos,
        }
        if len(_cache_compat) > 600:
            _cache_compat.clear()
        _cache_compat[cod] = res
        return jsonify(res)

    # Definición de los 5 Kits Comerciales de Mostrador
    _REGLAS_KITS = [
        {
            "id": "filtros",
            "icono": "🛢️",
            "titulo": "Kit Filtros y Afinamiento",
            "descripcion": "Filtros de aceite, aire, combustible, separador de agua y cabina",
            "likes": ["%filtro%", "%separador de agua%", "%elemento filtrante%", "%oil filter%", "%fuel filter%", "%air cleaner%"],
            "excluir": ["%soporte%", "%perno%", "%tuerca%", "%arandela%", "%abrazadera%", "%manguera%", "%tuberia%", "%bracket%"],
        },
        {
            "id": "embrague",
            "icono": "🔧",
            "titulo": "Kit Embrague y Accionamiento",
            "descripcion": "Disco, prensa/plato, collarín, bomba principal y bombín esclavo",
            "likes": ["%disco de embrague%", "%prensa de embrague%", "%collarin%", "%bomba principal de embrague%", "%cilindro esclavo%", "%bombin%", "%clutch driven%", "%pressure plate%", "%release bearing%", "%clutch master%"],
            "excluir": ["%perno%", "%tuerca%", "%arandela%", "%pedal%", "%interruptor%", "%grapa%"],
        },
        {
            "id": "frenos",
            "icono": "🛑",
            "titulo": "Kit Frenos y Rodaje",
            "descripcion": "Pastillas, zapatas, discos, tambores, mordazas y sensores ABS",
            "likes": ["%pastilla%", "%zapata%", "%disco de freno%", "%tambor de freno%", "%mordaza%", "%caliper%", "%cilindro de rueda%", "%sensor de velocidad de rueda%", "%brake pad%", "%brake shoe%"],
            "excluir": ["%perno%", "%tuerca%", "%arandela%", "%abrazadera%", "%soporte%"],
        },
        {
            "id": "refrigeracion",
            "icono": "🌡️",
            "titulo": "Kit Refrigeración y Correas",
            "descripcion": "Bomba de agua, termostato, radiador, correas, tensor y depósito",
            "likes": ["%bomba de agua%", "%termostato%", "%radiador%", "%correa%", "%polea tensora%", "%tensor%", "%tanque de agua%", "%deposito de expansion%", "%water pump%", "%thermostat%"],
            "excluir": ["%perno%", "%tuerca%", "%arandela%", "%abrazadera%"],
        },
        {
            "id": "suspension",
            "icono": "🔩",
            "titulo": "Kit Suspensión y Dirección",
            "descripcion": "Amortiguadores, terminales de dirección, rótulas, ballestas y bujes",
            "likes": ["%amortiguador%", "%terminal de direccion%", "%barra de direccion%", "%rotula%", "%ballesta%", "%buje%", "%munon%", "%shock absorber%", "%tie rod%"],
            "excluir": ["%perno%", "%tuerca%", "%arandela%", "%remache%"],
        },
    ]

    @bp.route("/api/kits/<vin>")
    def api_kits_vehiculo(vin: str):
        vin_u = (vin or "").strip().upper()
        with get_db_fn(readonly=True) as cur:
            if not mapa_vin:
                cargar_vins_fn(cur)
            v_info = mapa_vin.get(vin_u)
            if not v_info:
                cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE UPPER(vin) = %s LIMIT 1", (vin_u,))
                rv = cur.fetchone()
                cv = rv["codigo_vehiculo"] if rv else ""
            else:
                cv = v_info.get("codigo_vehiculo") or ""

            if not cv:
                return jsonify({"vin": vin_u, "kits": []})

            if cv in _cache_kits_cv:
                return jsonify({"vin": vin_u, "codigo_vehiculo": cv, "kits": _cache_kits_cv[cv]})

            kits_out = []
            todos_cods = set()
            kits_crudos = []

            for rk in _REGLAS_KITS:
                like_sql = " OR ".join(["(cp.nombre_parte ILIKE %s OR COALESCE(cp.nombre_parte_orig, '') ILIKE %s)"] * len(rk["likes"]))
                excl_sql = " AND ".join(["cp.nombre_parte NOT ILIKE %s"] * len(rk["excluir"]))
                params = [cv]
                for lk in rk["likes"]:
                    params.extend([lk, lk])
                params.extend(rk["excluir"])

                cur.execute(f"""
                    SELECT DISTINCT ON (cp.codigo_parte)
                           cp.codigo_parte AS codigo,
                           cp.nombre_parte AS nombre,
                           cp.rama,
                           cp.codigo_subgrupo,
                           cp.subgrupo
                    FROM catalogo_partes cp
                    WHERE cp.codigo_vehiculo = %s
                      AND cp.codigo_parte <> ''
                      AND cp.codigo_parte !~ '^[QSL][0-9]'
                      AND ({like_sql})
                      AND ({excl_sql})
                    ORDER BY cp.codigo_parte
                    LIMIT 12
                """, params)
                items_k = [dict(x) for x in cur.fetchall()]

                # Complementar también con piezas exclusivas de c3d_bom si faltan
                if len(items_k) < 10:
                    like_bom = " OR ".join(["(COALESCE(b.nombre_en, '') ILIKE %s OR COALESCE(b.nombre_en_orig, '') ILIKE %s)"] * len(rk["likes"]))
                    excl_bom = " AND ".join(["COALESCE(b.nombre_en, '') NOT ILIKE %s"] * len(rk["excluir"]))
                    params_b = [cv]
                    for lk in rk["likes"]:
                        params_b.extend([lk, lk])
                    params_b.extend(rk["excluir"])
                    cur.execute(f"""
                        SELECT DISTINCT ON (b.codigo_parte)
                               b.codigo_parte AS codigo,
                               COALESCE(NULLIF(b.nombre_en, ''), b.nombre_zh, b.codigo_parte) AS nombre,
                               p.rama,
                               p.part_id AS codigo_subgrupo,
                               b.globo,
                               b.cantidad
                        FROM c3d_bom b
                        JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                        WHERE b.codigo_vehiculo = %s
                          AND b.codigo_parte <> ''
                          AND b.codigo_parte !~ '^[QSL][0-9]'
                          AND ({like_bom})
                          AND ({excl_bom})
                        ORDER BY b.codigo_parte
                        LIMIT 10
                    """, params_b)
                    vistos_k = {it["codigo"] for it in items_k}
                    for rb in cur.fetchall():
                        if rb["codigo"] not in vistos_k and len(items_k) < 12:
                            vistos_k.add(rb["codigo"])
                            items_k.append(dict(rb))

                for it in items_k:
                    todos_cods.add(it["codigo"])
                kits_crudos.append((rk, items_k))

            mapa_fotos = _construir_mapa_fotos_lote(cur, list(todos_cods))

            for rk, items_k in kits_crudos:
                piezas_fmt = []
                for it in items_k:
                    sub_c = (it.get("codigo_subgrupo") or "").strip()
                    if not sub_c and "(" in (it.get("subgrupo") or ""):
                        m_sub = re.search(r"\(([A-Za-z0-9._\-]{5,})\)\s*$", it.get("subgrupo") or "")
                        if m_sub:
                            sub_c = m_sub.group(1)
                    piezas_fmt.append({
                        "codigo": it["codigo"],
                        "nombre": it["nombre"] or it["codigo"],
                        "rama": canonizar_rama(it.get("rama") or "")[0],
                        "subgrupo_codigo": sub_c,
                        "callout": str(it.get("globo") or ""),
                        "cantidad": str(it.get("cantidad") or "1"),
                        "foto_url": mapa_fotos.get(it["codigo"], ""),
                    })
                kits_out.append({
                    "id": rk["id"],
                    "icono": rk["icono"],
                    "titulo": rk["titulo"],
                    "descripcion": rk["descripcion"],
                    "total_piezas": len(piezas_fmt),
                    "piezas": piezas_fmt,
                })

            if len(_cache_kits_cv) > 60:
                _cache_kits_cv.clear()
            _cache_kits_cv[cv] = kits_out

        return jsonify({"vin": vin_u, "codigo_vehiculo": cv, "kits": kits_out})

    @bp.route("/api/sistemas-resumen/<vin>")
    def api_sistemas_resumen(vin: str):
        """Devuelve hasta 1 miniatura de plano SVG representativo por cada subgrupo/sistema del VIN para el Mosaico Visual."""
        vin_u = (vin or "").strip().upper()
        with get_db_fn(readonly=True) as cur:
            if not mapa_vin:
                cargar_vins_fn(cur)
            v_info = mapa_vin.get(vin_u)
            cv = (v_info or {}).get("codigo_vehiculo") or ""
            if not cv:
                cur.execute("SELECT codigo_vehiculo FROM vehiculos_vin WHERE UPPER(vin) = %s LIMIT 1", (vin_u,))
                rv = cur.fetchone()
                cv = rv["codigo_vehiculo"] if rv else ""
            if not cv:
                return jsonify({"planos_por_subgrupo": {}})

            if cv in _cache_previews_cv:
                return jsonify({"codigo_vehiculo": cv, "planos_por_subgrupo": _cache_previews_cv[cv]})

            cur.execute("""
                SELECT DISTINCT ON (p.part_id)
                       p.part_id, p.carpeta, h.ruta_svg
                FROM c3d_paquetes p
                JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
                WHERE p.codigo_vehiculo = %s AND p.part_id <> '' AND h.ruta_svg <> ''
                ORDER BY p.part_id, h.indice ASC
            """, (cv,))
            mapa_svg = {}
            for r in cur.fetchall():
                ruta = (r["ruta_svg"] or "").replace("\\", "/")
                nombre_svg = ruta.rsplit("/", 1)[-1] if ruta else ""
                if nombre_svg:
                    mapa_svg[r["part_id"]] = f"/c3d/{r['carpeta']}/{nombre_svg}"

            if len(_cache_previews_cv) > 60:
                _cache_previews_cv.clear()
            _cache_previews_cv[cv] = mapa_svg

        return jsonify({"codigo_vehiculo": cv, "planos_por_subgrupo": mapa_svg})

    # =========================================================================
    # MÓDULO COMERCIAL ENTERPRISE v2.5: INVENTARIO / PRECIOS, COTIZADOR NUBE Y CRM FLOTA
    # =========================================================================
    def _parse_num(val, default=0.0) -> float:
        if val is None:
            return default
        s = str(val).strip().replace("S/", "").replace("s/", "").replace("$", "").replace("USD", "").strip()
        if not s:
            return default
        if "," in s and "." not in s:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
        try:
            return round(float(s), 2)
        except ValueError:
            return default

    @bp.route("/api/inventario/consultar", methods=["GET", "POST"])
    def api_inventario_consultar():
        if request.method == "POST":
            payload = request.get_json(silent=True) or {}
            codigos = payload.get("codigos") or []
        else:
            raw = (request.args.get("codigos") or "").strip()
            codigos = [c.strip() for c in raw.split(",") if c.strip()]
        codigos = list({c.strip() for c in codigos if c and c.strip()})[:300]
        if not codigos:
            return jsonify({"inventario": {}, "resumen_almacen": {"total_skus": 0, "con_stock": 0}})

        with get_db_fn(readonly=True) as cur:
            inv = _consultar_inventario_lote(cur, codigos)
        return jsonify({"inventario": inv})

    @bp.route("/api/inventario/resumen")
    def api_inventario_resumen():
        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            cur.execute("""
                SELECT COUNT(*)::int AS total_skus,
                       COUNT(*) FILTER (WHERE stock > 0)::int AS con_stock,
                       COALESCE(SUM(GREATEST(stock, 0)), 0)::int AS unidades_totales
                FROM inventario_precios
            """)
            r = cur.fetchone() or {"total_skus": 0, "con_stock": 0, "unidades_totales": 0}
            cur.execute("""
                SELECT i.codigo_parte, i.stock, i.precio_pen, i.precio_usd, i.ubicacion, i.marca_repuesto,
                       COALESCE(bp.nombre, i.codigo_parte) AS nombre
                FROM inventario_precios i
                LEFT JOIN buscador_partes bp ON bp.codigo = i.codigo_parte
                ORDER BY i.actualizado_en DESC, i.stock DESC
                LIMIT 50
            """)
            ultimos = [dict(x) for x in cur.fetchall()]
            for u in ultimos:
                u["precio_pen"] = float(u.get("precio_pen") or 0)
                u["precio_usd"] = float(u.get("precio_usd") or 0)
        return jsonify({"resumen": dict(r), "items": ultimos})

    @bp.route("/api/inventario/guardar-item", methods=["POST"])
    def api_inventario_guardar_item():
        d = request.get_json(silent=True) or {}
        cod = (d.get("codigo_parte") or d.get("codigo") or "").strip()
        if not cod:
            return jsonify({"error": "Código OEM requerido"}), 400
        try:
            stock = int(float(str(d.get("stock", 0)).strip() or 0))
        except ValueError:
            stock = 0
        precio_pen = max(0.0, _parse_num(d.get("precio_pen"), 0.0))
        precio_usd = max(0.0, _parse_num(d.get("precio_usd"), 0.0))
        ubicacion = str(d.get("ubicacion") or "").strip()[:80]
        marca_rep = str(d.get("marca_repuesto") or "OEM FOTON").strip()[:80] or "OEM FOTON"

        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            cur.execute("""
                INSERT INTO inventario_precios (codigo_parte, stock, precio_pen, precio_usd, ubicacion, marca_repuesto, actualizado_en)
                VALUES (%s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (codigo_parte) DO UPDATE SET
                    stock = EXCLUDED.stock,
                    precio_pen = EXCLUDED.precio_pen,
                    precio_usd = EXCLUDED.precio_usd,
                    ubicacion = EXCLUDED.ubicacion,
                    marca_repuesto = EXCLUDED.marca_repuesto,
                    actualizado_en = NOW()
            """, (cod, stock, precio_pen, precio_usd, ubicacion, marca_rep))
        return jsonify({
            "ok": True,
            "item": {
                "codigo_parte": cod,
                "stock": stock,
                "precio_pen": precio_pen,
                "precio_usd": precio_usd,
                "ubicacion": ubicacion,
                "marca_repuesto": marca_rep,
            },
        })

    @bp.route("/api/inventario/importar", methods=["POST"])
    def api_inventario_importar():
        """Importa masivamente stock y precios desde texto CSV/TSV (pegado desde Excel) o JSON."""
        d = request.get_json(silent=True) or {}
        csv_text = (d.get("csv_texto") or "").strip()
        items_in = d.get("items") or []
        filas_upsert = {}

        if csv_text:
            lineas = [ln for ln in csv_text.splitlines() if ln.strip()]
            if lineas:
                muestra = lineas[0]
                delim = "\t" if "\t" in muestra else (";" if muestra.count(";") >= muestra.count(",") else ",")
                reader = csv.reader(io.StringIO(csv_text), delimiter=delim)
                encabezados = None
                for idx_r, row in enumerate(reader):
                    cols = [c.strip() for c in row]
                    if not any(cols):
                        continue
                    low0 = cols[0].lower()
                    if idx_r == 0 and any(p in low0 for p in ("cod", "oem", "sku", "parte", "repuesto")):
                        encabezados = [c.lower() for c in cols]
                        continue
                    if encabezados:
                        mapa_r = {encabezados[i]: cols[i] for i in range(min(len(encabezados), len(cols)))}
                        cod = (
                            mapa_r.get("codigo") or mapa_r.get("codigo_oem") or mapa_r.get("codigo_parte")
                            or mapa_r.get("oem") or mapa_r.get("sku") or cols[0]
                        ).strip()
                        stk_raw = mapa_r.get("stock") or mapa_r.get("cant") or mapa_r.get("cantidad") or (cols[1] if len(cols) > 1 else "0")
                        pen_raw = mapa_r.get("precio_pen") or mapa_r.get("precio") or mapa_r.get("soles") or mapa_r.get("pen") or (cols[2] if len(cols) > 2 else "0")
                        usd_raw = mapa_r.get("precio_usd") or mapa_r.get("usd") or mapa_r.get("dolares") or (cols[3] if len(cols) > 3 else "0")
                        ubi_raw = mapa_r.get("ubicacion") or mapa_r.get("almacen") or mapa_r.get("anaquel") or (cols[4] if len(cols) > 4 else "")
                    else:
                        cod = cols[0].strip()
                        stk_raw = cols[1] if len(cols) > 1 else "0"
                        pen_raw = cols[2] if len(cols) > 2 else "0"
                        usd_raw = cols[3] if len(cols) > 3 else "0"
                        ubi_raw = cols[4] if len(cols) > 4 else ""
                    if not cod:
                        continue
                    try:
                        stk = int(float(str(stk_raw).strip() or 0))
                    except ValueError:
                        stk = 0
                    filas_upsert[cod] = (
                        cod[:100],
                        stk,
                        max(0.0, _parse_num(pen_raw, 0.0)),
                        max(0.0, _parse_num(usd_raw, 0.0)),
                        str(ubi_raw or "").strip()[:80],
                        "OEM FOTON",
                    )

        for it in items_in:
            cod = str(it.get("codigo_parte") or it.get("codigo") or "").strip()
            if not cod:
                continue
            try:
                stk = int(float(str(it.get("stock", 0)).strip() or 0))
            except ValueError:
                stk = 0
            filas_upsert[cod] = (
                cod[:100],
                stk,
                max(0.0, _parse_num(it.get("precio_pen"), 0.0)),
                max(0.0, _parse_num(it.get("precio_usd"), 0.0)),
                str(it.get("ubicacion") or "").strip()[:80],
                str(it.get("marca_repuesto") or "OEM FOTON").strip()[:80] or "OEM FOTON",
            )

        if not filas_upsert:
            return jsonify({"error": "No se detectaron filas válidas para importar. Formato: CODIGO_OEM;STOCK;PRECIO_PEN;PRECIO_USD;UBICACION"}), 400

        valores = list(filas_upsert.values())
        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            execute_values(
                cur,
                """
                INSERT INTO inventario_precios (codigo_parte, stock, precio_pen, precio_usd, ubicacion, marca_repuesto)
                VALUES %s
                ON CONFLICT (codigo_parte) DO UPDATE SET
                    stock = EXCLUDED.stock,
                    precio_pen = EXCLUDED.precio_pen,
                    precio_usd = EXCLUDED.precio_usd,
                    ubicacion = CASE WHEN EXCLUDED.ubicacion <> '' THEN EXCLUDED.ubicacion ELSE inventario_precios.ubicacion END,
                    marca_repuesto = EXCLUDED.marca_repuesto,
                    actualizado_en = NOW()
                """,
                valores,
                page_size=500,
            )
        return jsonify({"ok": True, "importados": len(valores)})

    # ------------------- COTIZACIONES EN LA NUBE (SUPABASE) -------------------
    @bp.route("/api/cotizaciones/guardar", methods=["POST"])
    def api_cotizaciones_guardar():
        d = request.get_json(silent=True) or {}
        items = d.get("items") or []
        if not items or not isinstance(items, list):
            return jsonify({"error": "La cotización debe incluir al menos un repuesto."}), 400

        codigo_cot = (d.get("codigo_cot") or "").strip().upper()
        if not codigo_cot:
            fecha_str = datetime.now().strftime("%Y%m%d")
            sufijo = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=4))
            codigo_cot = f"COT-{fecha_str}-{sufijo}"

        moneda = "USD" if str(d.get("moneda") or "").upper() == "USD" else "PEN"
        incluye_igv = bool(d.get("incluye_igv", True))
        descuento_pct = min(100.0, max(0.0, _parse_num(d.get("descuento_pct"), 0.0)))

        items_limpios = []
        bruto = 0.0
        for raw_it in items[:200]:
            cod = str(raw_it.get("codigo") or "").strip()
            if not cod:
                continue
            cant = max(1, int(float(str(raw_it.get("cantidad") or 1))))
            p_unit = max(0.0, _parse_num(raw_it.get("precio_unit"), 0.0))
            importe = round(cant * p_unit, 2)
            bruto += importe
            items_limpios.append({
                "vin": str(raw_it.get("vin") or "GENERAL").strip()[:30],
                "modelo": str(raw_it.get("modelo") or "").strip()[:100],
                "codigo": cod[:100],
                "nombre": str(raw_it.get("nombre") or cod).strip()[:220],
                "cantidad": cant,
                "precio_unit": p_unit,
                "importe": importe,
                "foto_url": str(raw_it.get("foto_url") or "").strip()[:350],
            })

        if not items_limpios:
            return jsonify({"error": "No hay ítems válidos en la cotización."}), 400

        factor_desc = 1.0 - (descuento_pct / 100.0)
        base_con_desc = round(bruto * factor_desc, 2)
        if incluye_igv:
            # En Perú comercialmente se cotiza Valor Venta + 18% IGV o Precio con IGV incluido; usamos Subtotal + 18% IGV explícito
            subtotal = base_con_desc
            igv = round(subtotal * 0.18, 2)
            total = round(subtotal + igv, 2)
        else:
            subtotal = base_con_desc
            igv = 0.0
            total = subtotal

        cliente = str(d.get("cliente") or "").strip()[:200]
        telefono = str(d.get("telefono") or "").strip()[:50]
        referencia = str(d.get("referencia") or "").strip()[:120]
        asesor = str(d.get("asesor") or "").strip()[:120]
        notas = str(d.get("notas") or "").strip()[:800]

        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            cur.execute("""
                INSERT INTO cotizaciones_guardadas (
                    codigo_cot, cliente, telefono, referencia, asesor,
                    moneda, incluye_igv, descuento_pct, subtotal, igv, total, notas, items_json, creado_en
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
                ON CONFLICT (codigo_cot) DO UPDATE SET
                    cliente = EXCLUDED.cliente,
                    telefono = EXCLUDED.telefono,
                    referencia = EXCLUDED.referencia,
                    asesor = EXCLUDED.asesor,
                    moneda = EXCLUDED.moneda,
                    incluye_igv = EXCLUDED.incluye_igv,
                    descuento_pct = EXCLUDED.descuento_pct,
                    subtotal = EXCLUDED.subtotal,
                    igv = EXCLUDED.igv,
                    total = EXCLUDED.total,
                    notas = EXCLUDED.notas,
                    items_json = EXCLUDED.items_json,
                    creado_en = NOW()
                RETURNING creado_en
            """, (
                codigo_cot, cliente, telefono, referencia, asesor,
                moneda, incluye_igv, descuento_pct, subtotal, igv, total, notas,
                json.dumps(items_limpios, ensure_ascii=False),
            ))
            row_ret = cur.fetchone()

        return jsonify({
            "ok": True,
            "codigo_cot": codigo_cot,
            "subtotal": subtotal,
            "igv": igv,
            "total": total,
            "moneda": moneda,
            "creado_en": row_ret["creado_en"].isoformat() if row_ret and row_ret.get("creado_en") else "",
        })

    @bp.route("/api/cotizaciones/listar")
    def api_cotizaciones_listar():
        q = (request.args.get("q") or "").strip()
        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            if q:
                cur.execute("""
                    SELECT codigo_cot, cliente, telefono, referencia, asesor, moneda, incluye_igv,
                           descuento_pct, subtotal, igv, total, jsonb_array_length(items_json) AS num_items, creado_en
                    FROM cotizaciones_guardadas
                    WHERE codigo_cot ILIKE '%%' || %s || '%%'
                       OR cliente ILIKE '%%' || %s || '%%'
                       OR referencia ILIKE '%%' || %s || '%%'
                       OR asesor ILIKE '%%' || %s || '%%'
                    ORDER BY creado_en DESC
                    LIMIT 40
                """, (q, q, q, q))
            else:
                cur.execute("""
                    SELECT codigo_cot, cliente, telefono, referencia, asesor, moneda, incluye_igv,
                           descuento_pct, subtotal, igv, total, jsonb_array_length(items_json) AS num_items, creado_en
                    FROM cotizaciones_guardadas
                    ORDER BY creado_en DESC
                    LIMIT 40
                """)
            filas = []
            for r in cur.fetchall():
                filas.append({
                    "codigo_cot": r["codigo_cot"],
                    "cliente": r["cliente"] or "Mostrador General",
                    "telefono": r["telefono"] or "",
                    "referencia": r["referencia"] or "",
                    "asesor": r["asesor"] or "",
                    "moneda": r["moneda"] or "PEN",
                    "incluye_igv": bool(r["incluye_igv"]),
                    "descuento_pct": float(r["descuento_pct"] or 0),
                    "subtotal": float(r["subtotal"] or 0),
                    "igv": float(r["igv"] or 0),
                    "total": float(r["total"] or 0),
                    "num_items": int(r["num_items"] or 0),
                    "creado_en": r["creado_en"].isoformat() if r.get("creado_en") else "",
                })
        return jsonify({"cotizaciones": filas})

    @bp.route("/api/cotizaciones/<codigo_cot>")
    def api_cotizaciones_obtener(codigo_cot: str):
        cod = (codigo_cot or "").strip().upper()
        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            cur.execute("""
                SELECT codigo_cot, cliente, telefono, referencia, asesor, moneda, incluye_igv,
                       descuento_pct, subtotal, igv, total, notas, items_json, creado_en
                FROM cotizaciones_guardadas
                WHERE UPPER(codigo_cot) = %s
                LIMIT 1
            """, (cod,))
            r = cur.fetchone()
            if not r:
                return jsonify({"error": "Cotización no encontrada"}), 404
            items = r["items_json"] if isinstance(r["items_json"], list) else json.loads(r["items_json"] or "[]")
            cods_foto = [it["codigo"] for it in items if it.get("codigo") and not it.get("foto_url")]
            if cods_foto:
                mapa_f = _construir_mapa_fotos_lote(cur, cods_foto)
                for it in items:
                    if not it.get("foto_url") and it.get("codigo") in mapa_f:
                        it["foto_url"] = mapa_f[it["codigo"]]
        return jsonify({
            "codigo_cot": r["codigo_cot"],
            "cliente": r["cliente"] or "",
            "telefono": r["telefono"] or "",
            "referencia": r["referencia"] or "",
            "asesor": r["asesor"] or "",
            "moneda": r["moneda"] or "PEN",
            "incluye_igv": bool(r["incluye_igv"]),
            "descuento_pct": float(r["descuento_pct"] or 0),
            "subtotal": float(r["subtotal"] or 0),
            "igv": float(r["igv"] or 0),
            "total": float(r["total"] or 0),
            "notas": r["notas"] or "",
            "items": items,
            "creado_en": r["creado_en"].isoformat() if r.get("creado_en") else "",
        })

    # ------------------- ETIQUETAS DE CLIENTES / PLACAS POR VIN (CRM FLOTA) -------------------
    @bp.route("/api/flota/etiquetas")
    def api_flota_etiquetas_listar():
        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            cur.execute("""
                SELECT vin, cliente_nombre, placa_actual, telefono, notas, actualizado_en
                FROM clientes_flota_notas
                ORDER BY actualizado_en DESC
                LIMIT 2000
            """)
            mapa_etq = {}
            for r in cur.fetchall():
                v_up = (r["vin"] or "").strip().upper()
                if v_up:
                    mapa_etq[v_up] = {
                        "vin": v_up,
                        "cliente_nombre": r["cliente_nombre"] or "",
                        "placa_actual": r["placa_actual"] or "",
                        "telefono": r["telefono"] or "",
                        "notas": r["notas"] or "",
                    }
        return jsonify({"etiquetas": mapa_etq})

    @bp.route("/api/flota/etiquetar", methods=["POST"])
    def api_flota_etiquetar():
        d = request.get_json(silent=True) or {}
        vin_u = (d.get("vin") or "").strip().upper()
        if not vin_u or len(vin_u) < 5:
            return jsonify({"error": "VIN válido requerido"}), 400
        cliente_nombre = str(d.get("cliente_nombre") or "").strip()[:180]
        placa_actual = str(d.get("placa_actual") or "").strip().upper()[:30]
        telefono = str(d.get("telefono") or "").strip()[:50]
        notas = str(d.get("notas") or "").strip()[:500]

        with get_db_fn(readonly=False) as cur:
            _asegurar_tablas_comerciales(cur)
            if not (cliente_nombre or placa_actual or telefono or notas):
                cur.execute("DELETE FROM clientes_flota_notas WHERE vin = %s", (vin_u,))
                eliminado = True
            else:
                cur.execute("""
                    INSERT INTO clientes_flota_notas (vin, cliente_nombre, placa_actual, telefono, notas, actualizado_en)
                    VALUES (%s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (vin) DO UPDATE SET
                        cliente_nombre = EXCLUDED.cliente_nombre,
                        placa_actual = EXCLUDED.placa_actual,
                        telefono = EXCLUDED.telefono,
                        notas = EXCLUDED.notas,
                        actualizado_en = NOW()
                """, (vin_u, cliente_nombre, placa_actual, telefono, notas))
                eliminado = False

        if vin_u in mapa_vin and placa_actual:
            mapa_vin[vin_u]["placa"] = placa_actual

        return jsonify({
            "ok": True,
            "eliminado": eliminado,
            "etiqueta": None if eliminado else {
                "vin": vin_u,
                "cliente_nombre": cliente_nombre,
                "placa_actual": placa_actual,
                "telefono": telefono,
                "notas": notas,
            },
        })

    return bp
