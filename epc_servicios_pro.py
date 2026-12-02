"""
epc_servicios_pro.py — Servicios Enterprise v2.0 para FOTON EPC:
  1. GET /api/autocompletar        -> Omnibar instantánea con fotos WebP y badge de compatibilidad con VIN activo.
  2. GET /api/compatibilidad/<cod> -> Matriz de compatibilidad cruzada entre series BJ, plataformas y códigos hermanos en plano.
  3. GET /api/kits/<vin>           -> Generador automático de Kits Comerciales por chasis (Filtros, Embrague, Frenos, Refrigeración, Suspensión).
  4. GET /api/sistemas-resumen/<v> -> Miniaturas reales de planos SVG por sistema para el Mosaico Visual Enterprise.
"""
import os
import re
from pathlib import Path
from flask import Blueprint, jsonify, request
from epc_catalogo_utils import canonizar_rama


def _norm_cod(txt: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (txt or "").upper())


def crear_blueprint_enterprise(*, get_db_fn, mapa_vin: dict, asegurar_buscador_fn, cargar_vins_fn, fotos_dir: Path):
    bp = Blueprint("epc_enterprise_v2", __name__)

    _cache_kits_cv = {}
    _cache_compat = {}
    _cache_previews_cv = {}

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

            cods_foto = [r["codigo"] for r in filas if r["tiene_foto"]]
            mapa_f = _construir_mapa_fotos_lote(cur, cods_foto)

            partes = [{
                "codigo": r["codigo"],
                "nombre": r["nombre"] or r["codigo"],
                "tipo": r["tipo"],
                "rama": r["rama"] or "",
                "foto_url": mapa_f.get(r["codigo"], ""),
                "tiene_plano": bool(r["tiene_plano"]),
                "compatible_vin_activo": bool(r["en_vin_activo"]) if cv_activo else None,
            } for r in filas]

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

    return bp
