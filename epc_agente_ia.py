"""
epc_agente_ia.py — Asesor Experto de Ventas y Maestro Catalogador FOTON.
Incluye catálogo real de Series BJ, venta cruzada (kits), tarjetas con foto/plano y chips de seguimiento.
"""
import os
import re
from pathlib import Path
from typing import List
from google import genai
from google.genai import types
from epc_catalogo_utils import canonizar_rama

MODELO_PRIMARIO = os.environ.get("GEMINI_MODEL", "").strip()
if not MODELO_PRIMARIO or MODELO_PRIMARIO in ("gemini-3.8-flash", "gemini-2.5-flash"):
    MODELO_PRIMARIO = "gemini-3.5-flash-lite"

MODELOS_FALLBACK = [
    MODELO_PRIMARIO,
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
]

_gemini_client = None


def _get_client():
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(
            api_key=os.environ.get("GEMINI_API_KEY"),
            http_options={"timeout": 20000, "retry_options": {"attempts": 1}},
        )
    return _gemini_client


SYSTEM_PROMPT_EXPERTO = """
Eres el **Asesor Comercial Senior y Maestro Catalogador Oficial de Repuestos FOTON**.
Atiendes en mostrador y ventas corporativas toda la línea Foton:
- **TUNLAND (`BJ2037`)**: Pickups Tunland E y Tunland S (plataformas `2037Y3MDV` y `2037Y3KDV`).
- **TOANO (`BJ5038` / `BJ6608`)**: Vans Toano C, Toano S y Toano T.
- **VIEW (`BJ6549` / `BJ6489`)**: Minibuses View CS2 y View C2.
- **TRUCK MATE / TM (`BJ1030`)**: Minicamiones de reparto TM / Truck Mate T.
- **MILER (`C310` / `C010`)**: Camiones urbanos Miler E y Miler S.
- **AUMARK (`BJ1041`, `BJ1049`, `BJ1061`, `BJ1065`, `BJ1078`, `BJ1108`, `BJ1129`)**: Camiones livianos y medianos Aumark C, E, S y TX.
- **AUMAN (`BJ4269`, `BJ4259`, `BJ3259`, `BJ3319`, `BJ5259`, `BJ5319`, `BJ1126`, `BJ1226`, `BJ1356`, `BJ3253`)**: Pesados, remolcadores y volquetes Auman EST-A, EST, EST-M, GTL y ETX.
- **GRATOUR (`BJ6477`, `BJ6457`, `BJ5023`, `BJ1036`, `BJ5036`)** y **FOTON BUS (`BJ6670`, `BJ6730`)**.

REGLA #1 — CUANDO NO HAY CHASIS ACTIVO O EL USUARIO PIDE ORIENTACIÓN DE MODELOS:
- Si el usuario pregunta qué modelos/series manejamos, o pide un repuesto SIN tener un VIN activo en pantalla (y no especificó el modelo exacto), **llama a `listar_modelos_y_series_bj`** para ver las variantes reales con sus códigos BJ y plataformas, sugiérele las opciones exactas (ej. Tunland E vs Tunland S `BJ2037`, Aumark S `BJ1078` vs `BJ1065`, etc.) para que pueda elegir una con un clic en las tarjetas de modelos que aparecerán abajo, y si ya mencionó una familia (ej. "para Tunland"), busca de una vez referencias preliminares.

REGLA #2 — TRADUCCIÓN AUTOMÁTICA JERGA PERUANA/TALLER -> INGLÉS TÉCNICO EPC:
En la base de datos ~85% de descripciones están en INGLÉS y ~15% en ESPAÑOL. Siempre pasa en `terminos_busqueda` palabras raíz cortas en **INGLÉS y ESPAÑOL**:
- Bombín / cilindro esclavo -> ["clutch", "slave cylinder", "subpump", "release bearing", "booster", "embrague"]
- Bomba principal embrague -> ["clutch master", "master cylinder", "cilindro maestro"]
- Kit embrague (plato, disco, collarín) -> ["clutch cover", "pressure plate", "driven disc", "driven plate", "release bearing", "embrague"]
- Pastillas / zapatas / discos freno -> ["brake pad", "brake shoe", "brake disc", "brake drum", "caliper", "lining", "freno", "pastilla"]
- Filtros / kit afinamiento -> ["oil filter", "air filter", "air cleaner", "fuel filter", "water separator", "element", "filtro"]
- Parachoques / máscara / faro / neblinero / espejo -> ["bumper", "grille", "headlamp", "fog lamp", "tail lamp", "mirror", "fender", "faro", "parachoques"]
- Dirección / rótula / terminal / cremallera -> ["tie rod", "steering", "drag link", "ball joint", "knuckle", "direccion"]
- Suspensión / muelle / amortiguador / capuchino -> ["shock absorber", "leaf spring", "spring pin", "bushing", "amortiguador", "muelle"]
- Cardán / cruceta / soporte puente -> ["universal joint", "propeller shaft", "center bearing", "cardan"]
- Refrigeración (radiador, bomba agua, termostato) -> ["radiator", "intercooler", "water pump", "thermostat", "fan", "radiador"]
- Eléctrico (arrancador, alternador, sensores) -> ["starter", "alternator", "sensor", "switch", "relay", "arrancador", "alternador"]
- Zuncho / tanque combustible -> ["fuel tank", "tank strap", "fuel band", "tanque"]
- Retén / rodaje / bocamaza -> ["oil seal", "seal", "bearing", "wheel hub", "reten"]

REGLA #3 — MENTALIDAD DE VENDEDOR EXPERTO (VENTA CRUZADA Y KITS):
1. **NUNCA inventes códigos OEM.** Usa únicamente códigos devueltos por tus herramientas.
2. Si encuentras el subgrupo de la pieza solicitada, llama también a `obtener_despiece_subgrupo` cuando convenga para ofrecer **venta cruzada real** (retenes, empaques, mangueras, cañerías, abrazaderas o pernos serie `Q` asociados).
3. Aconseja comercialmente como vendedor senior:
   - Si pide *amortiguadores, discos, tambores, faros o plumillas*: recomienda cotizar el **par (LH + RH)** para desgaste parejo.
   - Si pide *kit de embrague*: sugiere revisar/incluir **collarín, retén posterior de cigüeñal y líquido/bomba**.
   - Si pide *un filtro*: ofrece armar el **Kit de Mantenimiento Completo** (aceite + aire + combustible + separador).
4. Estructura tu respuesta limpia, directa y vendedora con encabezados cortos (`###`), viñetas y códigos OEM en **negrita**.
5. Al final de tu respuesta, agrega SIEMPRE una última línea exacta con este formato de 3 sugerencias cortas de seguimiento separadas por `|` (máximo 45 caracteres cada una):
`[SUGERENCIAS]: Pregunta corta 1 | Pregunta corta 2 | Pregunta corta 3`
"""


def _norm_cod(txt: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (txt or "").upper())


def construir_catalogo_modelos_resumen(mapa_vin: dict) -> list:
    """Agrupa los 7,737 VINs en un catálogo limpio de Modelos Comerciales + Series BJ + VIN representativo."""
    grupos = {}
    for v in mapa_vin.values():
        marca = (v.get("marca") or v.get("modelo_comercial") or "FOTON").strip()
        sub = (v.get("sub_marca") or marca).strip()
        bj = (v.get("modelo_bj") or "").strip()
        cv = (v.get("codigo_vehiculo") or "").strip()
        div = (v.get("division") or "").strip()
        key = (marca, sub, bj, cv)
        if key not in grupos:
            grupos[key] = {
                "marca": marca,
                "sub_marca": sub,
                "modelo_bj": bj,
                "codigo_vehiculo": cv,
                "division": div,
                "n_vins": 0,
                "vin_ejemplo": v["vin"],
            }
        grupos[key]["n_vins"] += 1

    lista = sorted(grupos.values(), key=lambda x: (x["marca"], -x["n_vins"], x["sub_marca"]))
    return lista


def ejecutar_consulta_agente(
    *,
    pregunta: str,
    historial: list,
    vin_contexto: str,
    parte_contexto: str,
    get_db_fn,
    mapa_vin: dict,
    urls_fotos_fn,
    diagramas_c3d_fn,
    obtener_bom_fn,
) -> dict:
    candidatos_partes: dict = {}
    vins_sugeridos: list = []
    catalogo_resumen = construir_catalogo_modelos_resumen(mapa_vin)

    veh_activo = mapa_vin.get(vin_contexto) if vin_contexto else None
    cv_activo = (veh_activo or {}).get("codigo_vehiculo") or ""

    if vin_contexto and not cv_activo:
        with get_db_fn(readonly=True) as cur:
            cur.execute("SELECT codigo_vehiculo, modelo_comercial, placa FROM vehiculos_vin WHERE vin = %s LIMIT 1", (vin_contexto,))
            rv = cur.fetchone()
            if rv:
                cv_activo = rv["codigo_vehiculo"] or ""
                veh_activo = dict(rv)

    def _registrar_candidato(codigo: str, nombre: str, rama: str = "", subgrupo_cod: str = "", callout: str = "", cantidad: str = "1"):
        if not codigo or codigo in candidatos_partes or len(candidatos_partes) >= 30:
            return
        rama_es, _ = canonizar_rama(rama or "")
        candidatos_partes[codigo] = {
            "codigo": codigo,
            "nombre": (nombre or codigo).replace("\n", " ").strip(),
            "rama": rama_es,
            "subgrupo_codigo": subgrupo_cod or "",
            "callout": str(callout or ""),
            "cantidad": str(cantidad or "1"),
            "foto_url": "",
            "tiene_plano": False,
        }

    # ----------------- HERRAMIENTAS PARA GEMINI -----------------
    def listar_modelos_y_series_bj(filtro_familia: str = "") -> list:
        """Lista los modelos comerciales, sub-marcas, series BJ (ej. BJ2037 Tunland, BJ5038 Toano, BJ1065 Aumark, BJ4269 Auman)
        y códigos de plataforma disponibles en el catálogo para orientar al cliente o elegir vehículo."""
        f = (filtro_familia or "").strip().upper()
        seleccion = []
        vistos_sub_bj = set()
        for g in catalogo_resumen:
            blob = f"{g['marca']} {g['sub_marca']} {g['modelo_bj']} {g['codigo_vehiculo']} {g['division']}".upper()
            if f and f not in blob:
                continue
            clave_corta = (g["marca"], g["sub_marca"], g["modelo_bj"] or g["codigo_vehiculo"][:8])
            if clave_corta in vistos_sub_bj and len(seleccion) >= 12:
                continue
            vistos_sub_bj.add(clave_corta)
            seleccion.append(g)
            if len(vins_sugeridos) < 6 and not any(x["vin"] == g["vin_ejemplo"] for x in vins_sugeridos):
                etiqueta = f"{g['sub_marca']} {('· ' + g['modelo_bj']) if g['modelo_bj'] else ''}".strip()
                vins_sugeridos.append({
                    "vin": g["vin_ejemplo"],
                    "placa": "",
                    "modelo_comercial": etiqueta,
                    "modelo_bj": g["modelo_bj"],
                    "codigo_vehiculo": g["codigo_vehiculo"],
                    "n_vins": g["n_vins"],
                })
            if len(seleccion) >= 25:
                break
        return seleccion

    def buscar_repuestos_epc(terminos_busqueda: List[str], solo_vehiculo_activo: bool = True) -> list:
        """Busca repuestos en el catálogo PostgreSQL usando una lista de términos en inglés y español (o códigos OEM).
        Si solo_vehiculo_activo es True y hay un VIN activo, filtra estrictamente para el chasis actual."""
        try:
            terminos = [str(t).strip() for t in (terminos_busqueda or []) if t and len(str(t).strip()) >= 2][:8]
            if not terminos:
                return []

            resultados = []
            with get_db_fn(readonly=True) as cur:
                if solo_vehiculo_activo and cv_activo:
                    clauses = []
                    params = [cv_activo]
                    for t in terminos:
                        tn = _norm_cod(t)
                        clauses.append("(cp.nombre_parte ILIKE %s OR COALESCE(cp.nombre_parte_orig, '') ILIKE %s OR cp.subgrupo ILIKE %s OR UPPER(cp.codigo_parte) LIKE %s)")
                        params.extend([f"%{t}%", f"%{t}%", f"%{t}%", f"%{tn}%"])
                    cur.execute(f"""
                        SELECT DISTINCT cp.codigo_parte, cp.nombre_parte, cp.rama, cp.codigo_subgrupo, cp.subgrupo
                        FROM catalogo_partes cp
                        WHERE cp.codigo_vehiculo = %s
                          AND cp.codigo_parte <> ''
                          AND ({' OR '.join(clauses)})
                        LIMIT 20
                    """, params)
                    filas = cur.fetchall()

                    clauses_bom = []
                    params_bom = [cv_activo]
                    for t in terminos:
                        tn = _norm_cod(t)
                        clauses_bom.append("(COALESCE(b.nombre_en, '') ILIKE %s OR COALESCE(b.nombre_en_orig, '') ILIKE %s OR UPPER(b.codigo_parte) LIKE %s)")
                        params_bom.extend([f"%{t}%", f"%{t}%", f"%{tn}%"])
                    cur.execute(f"""
                        SELECT DISTINCT b.codigo_parte,
                               COALESCE(NULLIF(b.nombre_en, ''), b.nombre_zh, b.codigo_parte) AS nombre_parte,
                               p.rama, p.part_id AS codigo_subgrupo, b.globo, b.cantidad
                        FROM c3d_bom b
                        JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                        WHERE b.codigo_vehiculo = %s
                          AND b.codigo_parte <> ''
                          AND ({' OR '.join(clauses_bom)})
                        LIMIT 15
                    """, params_bom)
                    filas_bom = cur.fetchall()

                    vistos = set()
                    for r in filas_bom:
                        cod = r["codigo_parte"]
                        if cod in vistos:
                            continue
                        vistos.add(cod)
                        rama_es, _ = canonizar_rama(r["rama"] or "")
                        _registrar_candidato(cod, r["nombre_parte"], r["rama"], r["codigo_subgrupo"], r["globo"], r["cantidad"])
                        resultados.append({
                            "codigo_oem": cod,
                            "nombre": r["nombre_parte"],
                            "sistema": rama_es,
                            "codigo_subgrupo": r["codigo_subgrupo"] or "",
                            "globo_plano": r["globo"] or "",
                            "cantidad_sugerida": r["cantidad"] or "1",
                            "compatible_chasis_activo": True,
                        })

                    for r in filas:
                        cod = r["codigo_parte"]
                        if cod in vistos:
                            continue
                        vistos.add(cod)
                        sub_c = (r["codigo_subgrupo"] or "").strip()
                        if not sub_c and "(" in (r["subgrupo"] or ""):
                            m = re.search(r"\(([A-Za-z0-9._\-]{5,})\)\s*$", r["subgrupo"] or "")
                            if m:
                                sub_c = m.group(1)
                        rama_es, _ = canonizar_rama(r["rama"] or "")
                        _registrar_candidato(cod, r["nombre_parte"], r["rama"], sub_c)
                        resultados.append({
                            "codigo_oem": cod,
                            "nombre": r["nombre_parte"],
                            "sistema": rama_es,
                            "subgrupo_nombre": r["subgrupo"] or "",
                            "codigo_subgrupo": sub_c,
                            "compatible_chasis_activo": True,
                        })
                    return resultados[:22]

                clauses_g = []
                params_g = []
                for t in terminos:
                    tn = _norm_cod(t)
                    clauses_g.append("(p.nombre ILIKE %s OR COALESCE(p.nombre_orig, '') ILIKE %s OR p.norm ILIKE %s)")
                    params_g.extend([f"%{t}%", f"%{t}%", f"%{tn}%"])
                cur.execute(f"""
                    SELECT p.codigo, p.nombre, p.tipo, p.rama, p.tiene_foto,
                           ARRAY_AGG(DISTINCT bm.comercial) FILTER (WHERE bm.comercial IS NOT NULL) AS modelos_comerciales
                    FROM buscador_partes p
                    LEFT JOIN buscador_pm pm ON pm.codigo = p.codigo
                    LEFT JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
                    WHERE {' OR '.join(clauses_g)}
                    GROUP BY p.codigo, p.nombre, p.tipo, p.rama, p.tiene_foto
                    ORDER BY p.tiene_foto DESC, p.codigo
                    LIMIT 18
                """, params_g)
                for r in cur.fetchall():
                    cod = r["codigo"]
                    rama_es, _ = canonizar_rama(r["rama"] or "")
                    _registrar_candidato(cod, r["nombre"], r["rama"])
                    resultados.append({
                        "codigo_oem": cod,
                        "nombre": r["nombre"],
                        "tipo": r["tipo"],
                        "sistema": rama_es,
                        "modelos_compatibles": (r["modelos_comerciales"] or [])[:5],
                        "compatible_chasis_activo": False if cv_activo else None,
                    })
            return resultados
        except Exception as err_tool:
            print(f"[WARN tool buscar_repuestos_epc]: {err_tool}", flush=True)
            return [{"aviso": str(err_tool)}]

    def obtener_despiece_subgrupo(codigo_subgrupo: str) -> list:
        """Obtiene todas las piezas, globos, tuberías, pernos (serie Q), tuercas y cantidades de un subgrupo o plano."""
        try:
            sub = (codigo_subgrupo or "").strip()
            if not sub:
                return []
            with get_db_fn(readonly=True) as cur:
                bom = obtener_bom_fn(cur, sub, cv_activo, "__ALL__")
                salida = []
                for b in bom[:25]:
                    cod = b.get("codigo_parte") or ""
                    nom = b.get("nombre_parte") or cod
                    globo = b.get("callout") or ""
                    cant = b.get("cantidad") or "1"
                    _registrar_candidato(cod, nom, "", sub, globo, cant)
                    salida.append({
                        "globo": globo,
                        "codigo_oem": cod,
                        "nombre": nom,
                        "cantidad": cant,
                    })
                return salida
        except Exception as err_bom:
            print(f"[WARN tool obtener_despiece_subgrupo]: {err_bom}", flush=True)
            return []

    def inspeccionar_codigo_oem(codigo_oem: str) -> dict:
        """Consulta el detalle exacto, compatibilidad entre modelos y subgrupo de un código OEM específico."""
        try:
            cod = (codigo_oem or "").strip().upper()
            if not cod:
                return {"encontrado": False}
            with get_db_fn(readonly=True) as cur:
                cur.execute("""
                    SELECT cp.nombre_parte, cp.rama, cp.codigo_subgrupo, cp.subgrupo
                    FROM catalogo_partes cp
                    WHERE UPPER(cp.codigo_parte) = %s
                    LIMIT 1
                """, (cod,))
                r = cur.fetchone()
                if not r:
                    return {"encontrado": False, "codigo_oem": cod}
                sub_c = r["codigo_subgrupo"] or ""
                _registrar_candidato(cod, r["nombre_parte"], r["rama"], sub_c)
                cur.execute("""
                    SELECT DISTINCT bm.comercial, bm.modelo_bj
                    FROM buscador_pm pm
                    JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
                    WHERE UPPER(pm.codigo) = %s
                    LIMIT 8
                """, (cod,))
                mods = [f"{m['comercial']} {m['modelo_bj']}".strip() for m in cur.fetchall()]
                rama_es, _ = canonizar_rama(r["rama"] or "")
                return {
                    "encontrado": True,
                    "codigo_oem": cod,
                    "nombre": r["nombre_parte"],
                    "sistema": rama_es,
                    "subgrupo": r["subgrupo"],
                    "codigo_subgrupo": sub_c,
                    "modelos_comerciales": mods,
                }
        except Exception as err_ins:
            print(f"[WARN tool inspeccionar_codigo_oem]: {err_ins}", flush=True)
            return {"encontrado": False}

    def buscar_vehiculo_flota(termino_vehiculo: str) -> list:
        """Busca vehículos específicos en la flota por VIN parcial, placa, sub-marca o serie BJ."""
        q = (termino_vehiculo or "").strip().upper()
        if len(q) < 2:
            return []
        encontrados = []
        vistos_cv = set()
        for v in mapa_vin.values():
            blob = f"{v.get('vin','')} {v.get('placa','')} {v.get('modelo_comercial','')} {v.get('sub_marca','')} {v.get('modelo_bj','')} {v.get('codigo_vehiculo','')}".upper()
            if q in blob:
                etiqueta = f"{v.get('sub_marca') or v.get('modelo_comercial') or 'FOTON'} {('· ' + v['modelo_bj']) if v.get('modelo_bj') else ''}".strip()
                item = {
                    "vin": v["vin"],
                    "placa": v.get("placa") or "",
                    "modelo_comercial": etiqueta,
                    "modelo_bj": v.get("modelo_bj") or "",
                    "codigo_vehiculo": v.get("codigo_vehiculo") or "",
                }
                encontrados.append(item)
                cv_key = (v.get("codigo_vehiculo") or v["vin"])
                if len(vins_sugeridos) < 6 and cv_key not in vistos_cv:
                    vistos_cv.add(cv_key)
                    vins_sugeridos.append(item)
                if len(encontrados) >= 12:
                    break
        return encontrados

    # ----------------- CONTEXTO DINÁMICO DE PANTALLA -----------------
    bloques_ctx = []
    if veh_activo and vin_contexto:
        bloques_ctx.append(
            f"[VEHÍCULO ACTIVO EN PANTALLA]: VIN={vin_contexto} | "
            f"Marca/Submarca={veh_activo.get('sub_marca') or veh_activo.get('modelo_comercial','')} | "
            f"Serie_BJ={veh_activo.get('modelo_bj','')} | "
            f"División={veh_activo.get('division','')} | "
            f"Placa={veh_activo.get('placa','')} | "
            f"Plataforma={cv_activo}."
        )
    else:
        bloques_ctx.append(
            "[SIN VEHÍCULO ACTIVO EN PANTALLA]: El asesor aún no ha elegido chasis. "
            "Si pide repuestos sin indicar modelo o pregunta qué modelos existen, usa `listar_modelos_y_series_bj` para ofrecerle las opciones exactas con sus series BJ."
        )

    if parte_contexto:
        bloques_ctx.append(f"[PIEZA ABIERTA EN FICHA DERECHA]: Código OEM={parte_contexto}.")

    contents = []
    for turno in (historial or [])[-6:]:
        rol = "user" if turno.get("role") == "user" else "model"
        txt_h = (turno.get("text") or "").strip()
        if txt_h:
            contents.append(types.Content(role=rol, parts=[types.Part.from_text(text=txt_h)]))

    mensaje_actual = "\n".join(bloques_ctx) + "\n\n[CONSULTA EN MOSTRADOR]: " + pregunta
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=mensaje_actual)]))

    cli = _get_client()
    ultimo_error = None
    texto_respuesta = ""
    modelo_usado = ""

    vistos_m = set()
    lista_modelos = []
    for m in MODELOS_FALLBACK:
        if m and m not in vistos_m:
            vistos_m.add(m)
            lista_modelos.append(m)

    for nombre_modelo in lista_modelos:
        try:
            resp = cli.models.generate_content(
                model=nombre_modelo,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT_EXPERTO,
                    tools=[
                        listar_modelos_y_series_bj,
                        buscar_repuestos_epc,
                        obtener_despiece_subgrupo,
                        inspeccionar_codigo_oem,
                        buscar_vehiculo_flota,
                    ],
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=4),
                    thinking_config=types.ThinkingConfig(thinking_budget=256),
                    temperature=0.15,
                ),
            )
            texto_respuesta = (resp.text or "").strip()
            modelo_usado = nombre_modelo
            break
        except Exception as err:
            ultimo_error = err
            continue

    if not texto_respuesta and ultimo_error:
        raise ultimo_error

    # Extraer sugerencias de seguimiento [SUGERENCIAS]: A | B | C
    followups = []
    m_sug = re.search(r"\[SUGERENCIAS\]\s*:\s*(.+)$", texto_respuesta, flags=re.I | re.M)
    if m_sug:
        raw_sugs = m_sug.group(1)
        followups = [s.strip().strip("•-* ") for s in raw_sugs.split("|") if s.strip()][:3]
        texto_respuesta = (texto_respuesta[:m_sug.start()] + texto_respuesta[m_sug.end():]).strip()

    partes_lista = list(candidatos_partes.values())
    mencionadas = [p for p in partes_lista if p["codigo"].upper() in texto_respuesta.upper()]
    tarjetas_finales = (mencionadas if mencionadas else partes_lista)[:8]

    if tarjetas_finales:
        cods_lote = [p["codigo"] for p in tarjetas_finales]
        subs_lote = list({p["subgrupo_codigo"] or p["codigo"] for p in tarjetas_finales if (p["subgrupo_codigo"] or p["codigo"])})
        with get_db_fn(readonly=True) as cur:
            cur.execute("""
                SELECT DISTINCT ON (codigo_parte) codigo_parte, ruta_foto, codigo_vehiculo
                FROM fotos_partes_galeria
                WHERE codigo_parte = ANY(%s)
                ORDER BY codigo_parte, indice_foto
            """, (cods_lote,))
            fotos_map = {}
            supa_base = os.environ.get("SUPABASE_URL", "").strip().strip('"').rstrip("/")
            if not supa_base:
                m_s = re.search(r"postgres\.([a-z0-9]{15,30})", os.environ.get("SUPABASE_DATABASE_URL", ""))
                if m_s:
                    supa_base = f"https://{m_s.group(1)}.supabase.co"
            supa_bkt = os.environ.get("SUPABASE_STORAGE_BUCKET", "foton-epc").strip().strip('"')
            usar_cdn = bool(supa_base and os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip())

            for rf in cur.fetchall():
                ruta = (rf["ruta_foto"] or "").replace("\\", "/").strip()
                if ruta:
                    nombre_f = ruta.split("/")[-1]
                    if usar_cdn:
                        stem = Path(nombre_f).stem
                        fotos_map[rf["codigo_parte"]] = f"{supa_base}/storage/v1/object/public/{supa_bkt}/fotos_unicas/{stem}.webp"
                    else:
                        partes_r = ruta.split("/")
                        carpeta_r = partes_r[-2] if len(partes_r) >= 2 else (rf["codigo_vehiculo"] or "general")
                        fotos_map[rf["codigo_parte"]] = f"/fotos/{carpeta_r}/{nombre_f}"

            planos_set = set()
            if subs_lote:
                cur.execute("""
                    SELECT DISTINCT p.part_id
                    FROM c3d_paquetes p
                    JOIN c3d_hojas h ON h.codigo_vehiculo = p.codigo_vehiculo AND h.carpeta = p.carpeta
                    WHERE p.part_id = ANY(%s) AND h.ruta_svg <> ''
                """, (subs_lote,))
                planos_set = {rp["part_id"] for rp in cur.fetchall() if rp["part_id"]}

            for p in tarjetas_finales:
                p["foto_url"] = fotos_map.get(p["codigo"], "")
                sub_t = p["subgrupo_codigo"] or p["codigo"]
                if sub_t in planos_set:
                    p["tiene_plano"] = True
                    p["subgrupo_codigo"] = sub_t

    return {
        "respuesta": texto_respuesta or "No encontré coincidencias exactas. ¿Quieres que revisemos por serie BJ o modelo comercial?",
        "modelo": modelo_usado,
        "partes": tarjetas_finales,
        "vins_sugeridos": vins_sugeridos[:6],
        "followups": followups,
        "codigos": [p["codigo"] for p in tarjetas_finales],
    }
