"""
epc_agente_ia.py — Asesor Experto de Ventas, Maestro Catalogador y Escáner Visual IA Multimodal FOTON.
Incluye:
  - Visión IA Multimodal (lectura de Tarjetas de Propiedad / Placas VIN con corrección ISO-3779,
    OCR difuso pg_trgm de etiquetas/códigos grabados, identificación visual de piezas rotas sin código
    y lectura de listas manuscritas de taller desde WhatsApp).
  - Catálogo real de Series BJ, venta cruzada (kits), tarjetas con foto/plano y auto-apertura en pantalla.
"""
import base64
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
_gemini_vision_client = None


def _get_client(con_vision: bool = False):
    global _gemini_client, _gemini_vision_client
    if con_vision:
        if _gemini_vision_client is None:
            _gemini_vision_client = genai.Client(
                api_key=os.environ.get("GEMINI_API_KEY"),
                http_options={"timeout": 35000, "retry_options": {"attempts": 1}},
            )
        return _gemini_vision_client
    if _gemini_client is None:
        _gemini_client = genai.Client(
            api_key=os.environ.get("GEMINI_API_KEY"),
            http_options={"timeout": 20000, "retry_options": {"attempts": 1}},
        )
    return _gemini_client


SYSTEM_PROMPT_EXPERTO = """
Eres el **Asesor Comercial Senior, Maestro Catalogador y Especialista en Visión Automotriz de FOTON**.
Atiendes en mostrador y ventas corporativas toda la línea Foton en castellano técnico automotriz:
- **TUNLAND (`BJ2037`)**: Pickups Tunland E y Tunland S (`2037Y3MDV`, `2037Y3KDV`).
- **TOANO (`BJ5038` / `BJ6608`)**: Vans Toano C, Toano S y Toano T.
- **VIEW (`BJ6549` / `BJ6489`)**: Minibuses View CS2 y View C2.
- **TRUCK MATE / TM (`BJ1030`)**: Minicamiones de reparto TM / Truck Mate T.
- **MILER (`C310` / `C010`)**: Camiones urbanos Miler E y Miler S.
- **AUMARK (`BJ1041`, `BJ1049`, `BJ1061`, `BJ1065`, `BJ1078`, `BJ1108`, `BJ1129`)**: Camiones livianos y medianos Aumark C, E, S y TX.
- **AUMAN (`BJ4269`, `BJ4259`, `BJ3259`, `BJ3319`, `BJ5259`, `BJ5319`, `BJ1126`, `BJ1226`, `BJ1356`, `BJ3253`)**: Pesados, tractos y volquetes Auman EST-A, EST, GTL y ETX.
- **GRATOUR (`BJ6477`, `BJ6457`, `BJ5023`, `BJ1036`, `BJ5036`)** y **FOTON BUS (`BJ6670`, `BJ6730`)**.

REGLA #0 — PROTOCOLO AVANZADO CUANDO EL USUARIO ENVÍA FOTOGRAFÍAS (WHATSAPP / CÁMARA / CTRL+V):
Analiza minuciosamente cada imagen adjunta y actúa según lo que observes:
1. **Tarjeta de Propiedad (SUNARP/TIVe), SOAT, Placa Metálica de Chasis o Placa de Rodaje:**
   - Extrae el **VIN / N° de Serie de 17 caracteres** (ej. `LVAC2ZBB...`, `LVBV...`, `LVAV...`, `LVCP...`; recuerda que en norma ISO-3779 jamás existen las letras `I`, `O`, `Q`, son `1` y `0`) y/o la **Placa de rodaje** (ej. `ABC-123`) y el **Modelo BJ** impreso.
   - Llama INMEDIATAMENTE a **`activar_o_resolver_vin_placa`** pasando el VIN o placa leída y el modelo impreso. Esto abrirá automáticamente el vehículo en la pantalla del EPC.
2. **Etiqueta de Caja/Bolsa Foton, Código Grabado en Metal/Plástico o Sticker Borroso:**
   - Lee todos los códigos alfanuméricos visibles (ej. `H4342051101A0`, `V1161030001A0`, `P1119019001A0`, códigos Cummins/Bosch/Perkins, etc.).
   - Llama a **`inspeccionar_codigo_oem`** con cada código candidato (esta herramienta tiene recuperación OCR difusa `pg_trgm` si hay letras borrosas).
3. **Foto de Pieza Física Vieja / Rota / Desmontada SIN código legible:**
   - Identifica visualmente con ojo de jefe de taller qué componente automotriz es (geometría, bridas, conectores eléctricos, entradas hidráulicas, lado Izq./Der.), indícalo claramente en tu diagnóstico visual y llama a **`buscar_repuestos_epc`** con términos en castellano e inglés para mostrarle las tarjetas con **foto oficial Foton** y confirmar visualmente con el cliente.
4. **Foto de Lista Manuscrita o Captura de Pedido de Taller:**
   - Transcribe todos los repuestos pedidos en la hoja; si menciona modelo/VIN/placa llama primero a `activar_o_resolver_vin_placa`, y luego busca cada ítem con `buscar_repuestos_epc` para entregarle el **Kit Completo listo para cotizar en 1 clic**.

REGLA #1 — CUANDO NO HAY CHASIS ACTIVO O EL USUARIO PIDE ORIENTACIÓN DE MODELOS:
- Si el usuario pide un repuesto SIN tener un VIN activo en pantalla (y no especificó modelo ni envió foto de VIN), llama a `listar_modelos_y_series_bj` para sugerirle las variantes reales con sus códigos BJ.

REGLA #2 — TÉRMINOS DE BÚSQUEDA INTELIGENTES (CASTELLANO + INGLÉS):
El catálogo está 100% en castellano técnico e indexado también en inglés original. Pasa siempre en `terminos_busqueda` palabras raíz cortas en castellano e inglés:
- Bombín / cilindro esclavo -> ["bombin", "esclavo", "collarin", "slave cylinder", "release bearing"]
- Bomba principal embrague -> ["bomba principal", "embrague", "clutch master", "master cylinder"]
- Kit embrague -> ["disco de embrague", "prensa de embrague", "collarin", "clutch"]
- Frenos -> ["pastilla de freno", "zapata", "disco de freno", "mordaza", "brake pad"]
- Filtros -> ["filtro de aceite", "filtro de aire", "filtro de combustible", "separador", "filter"]
- Carrocería / iluminación -> ["parachoques", "faro", "espejo retrovisor", "mascara", "bumper", "headlamp"]
- Dirección / suspensión -> ["terminal de direccion", "amortiguador", "ballesta", "buje", "shock absorber", "tie rod"]

REGLA #3 — MENTALIDAD DE VENDEDOR EXPERTO (VENTA CRUZADA Y KITS):
1. **NUNCA inventes códigos OEM.** Usa únicamente códigos devueltos por tus herramientas.
2. Si encuentras el subgrupo de la pieza solicitada, llama también a `obtener_despiece_subgrupo` cuando convenga para ofrecer **venta cruzada real** (retenes, empaquetaduras, mangueras, abrazaderas o pernos serie `Q`).
3. Estructura tu respuesta clara, ejecutiva y vendedora con encabezados cortos (`###`), viñetas y códigos OEM en **negrita**. Si analizaste una foto, inicia con `### 📸 Diagnóstico Visual IA` resumiendo qué detectaste exactamente en la imagen.
4. Al final de tu respuesta, agrega SIEMPRE una última línea exacta con 3 sugerencias cortas de seguimiento separadas por `|` (máximo 45 caracteres cada una):
`[SUGERENCIAS]: Pregunta corta 1 | Pregunta corta 2 | Pregunta corta 3`
"""


def _norm_cod(txt: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (txt or "").upper())


def _normalizar_vin_iso3779(raw: str) -> str:
    """Limpia un VIN leído por OCR aplicando la norma ISO-3779 (I->1, O->0, Q->0)."""
    limpio = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    if len(limpio) >= 15:
        limpio = limpio.replace("O", "0").replace("I", "1").replace("Q", "0")
    return limpio


def _variantes_ocr_codigo_oem(cod_norm: str) -> List[str]:
    """Genera variantes comunes de confusión OCR en etiquetas y fundición (ej. AO -> A0, O <-> 0, I <-> 1)."""
    variantes = [cod_norm]
    if not cod_norm:
        return variantes
    # Sufijo Foton clásico: ...A0 / ...B0 leído como ...AO / ...BO
    if len(cod_norm) >= 6 and cod_norm.endswith("O") and cod_norm[-2].isalpha():
        variantes.append(cod_norm[:-1] + "0")
    # Si empieza con 1S / IS
    if cod_norm.startswith("IS") and len(cod_norm) >= 10:
        variantes.append("1S" + cod_norm[2:])
    # Reemplazar O por 0 en posiciones rodeadas de dígitos
    chars = list(cod_norm)
    mod = False
    for idx, ch in enumerate(chars):
        vecino_dig = (idx > 0 and chars[idx - 1].isdigit()) or (idx + 1 < len(chars) and chars[idx + 1].isdigit())
        if ch == "O" and vecino_dig:
            chars[idx] = "0"
            mod = True
        elif ch == "I" and vecino_dig:
            chars[idx] = "1"
            mod = True
    if mod:
        v2 = "".join(chars)
        if v2 not in variantes:
            variantes.append(v2)
    return variantes


def _decodificar_imagenes_adjuntas(imagenes_raw: list) -> List[types.Part]:
    """Convierte hasta 3 imágenes base64 del frontend en Parts multimodales seguros para Gemini."""
    partes_img: List[types.Part] = []
    tipos_validos = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
    for item in (imagenes_raw or [])[:3]:
        if isinstance(item, dict):
            b64 = (item.get("data_base64") or item.get("data") or "").strip()
            mime = (item.get("mime_type") or item.get("mimeType") or "image/jpeg").strip().lower()
        elif isinstance(item, str):
            b64 = item.strip()
            mime = "image/jpeg"
        else:
            continue

        if b64.startswith("data:"):
            encabezado, _, cuerpo = b64.partition(",")
            b64 = cuerpo.strip()
            m_mime = re.search(r"data:([a-zA-Z0-9/+.-]+);base64", encabezado)
            if m_mime:
                mime = m_mime.group(1).lower()

        if mime == "image/jpg":
            mime = "image/jpeg"
        if mime not in tipos_validos or not b64:
            continue

        try:
            raw_bytes = base64.b64decode(b64, validate=False)
            if 64 <= len(raw_bytes) <= 4 * 1024 * 1024:
                partes_img.append(types.Part.from_bytes(data=raw_bytes, mime_type=mime))
        except Exception:
            continue
    return partes_img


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
    imagenes: list = None,
) -> dict:
    candidatos_partes: dict = {}
    vins_sugeridos: list = []
    accion_automatica: dict = {}
    escaneo_ia: dict = {}

    partes_imagen = _decodificar_imagenes_adjuntas(imagenes or [])
    tiene_imagenes = len(partes_imagen) > 0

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

    def _fijar_chasis_detectado(v_obj: dict, metodo: str, nota_extra: str = "") -> dict:
        nonlocal veh_activo, cv_activo, vin_contexto
        vin_sel = v_obj["vin"]
        vin_contexto = vin_sel
        veh_activo = v_obj
        cv_activo = v_obj.get("codigo_vehiculo") or ""
        etiqueta = f"{v_obj.get('sub_marca') or v_obj.get('modelo_comercial') or 'FOTON'} {('· ' + v_obj['modelo_bj']) if v_obj.get('modelo_bj') else ''}".strip()
        sug = {
            "vin": vin_sel,
            "placa": v_obj.get("placa") or "",
            "modelo_comercial": etiqueta,
            "modelo_bj": v_obj.get("modelo_bj") or "",
            "codigo_vehiculo": cv_activo,
        }
        if not any(x["vin"] == vin_sel for x in vins_sugeridos):
            vins_sugeridos.insert(0, sug)
        accion_automatica.clear()
        accion_automatica.update({
            "tipo": "seleccionar_vin",
            "vin": vin_sel,
            "modelo_comercial": etiqueta,
            "modelo_bj": v_obj.get("modelo_bj") or "",
            "metodo": metodo,
        })
        escaneo_ia.update({
            "icono": "🚛",
            "titulo": "Chasis identificado automáticamente",
            "detalle": f"{etiqueta} · {vin_sel}" + (f" ({nota_extra})" if nota_extra else ""),
        })
        return {
            "activado_en_pantalla": True,
            "metodo_resolucion": metodo,
            "vin_catalogo_activo": vin_sel,
            "placa": v_obj.get("placa") or "",
            "modelo_comercial": etiqueta,
            "modelo_bj": v_obj.get("modelo_bj") or "",
            "codigo_vehiculo": cv_activo,
            "nota": nota_extra,
        }

    # ----------------- HERRAMIENTAS PARA GEMINI -----------------
    def activar_o_resolver_vin_placa(vin_o_placa_leida: str, modelo_impreso_opcional: str = "") -> dict:
        """Resuelve y activa automáticamente un vehículo leído desde una foto de tarjeta de propiedad,
        placa metálica de chasis o placa de rodaje. Aplica corrección OCR ISO-3779 (O->0, I->1, Q->0),
        búsqueda exacta, distancia Hamming OCR en flota activa, cruce con Tabla Maestra (84k) y prefijo WMI/VDS."""
        raw = (vin_o_placa_leida or "").strip().upper()
        mod_hint = (modelo_impreso_opcional or "").strip().upper()
        if len(raw) < 3 and not mod_hint:
            return {"encontrado": False, "motivo": "Texto demasiado corto"}

        vin_norm = _normalizar_vin_iso3779(raw)
        placa_norm = re.sub(r"[^A-Z0-9]", "", raw)

        # 1) Coincidencia exacta por VIN o por Placa en los 7,737 VINs con catálogo completo
        if vin_norm in mapa_vin:
            return _fijar_chasis_detectado(mapa_vin[vin_norm], "vin_exacto")

        for v in mapa_vin.values():
            pl_v = re.sub(r"[^A-Z0-9]", "", (v.get("placa") or "").upper())
            if placa_norm and len(placa_norm) >= 5 and pl_v == placa_norm:
                return _fijar_chasis_detectado(v, "placa_exacta", f"Placa {v.get('placa')}")

        # 2) Recuperación OCR difusa (1 o 2 caracteres borrosos en VIN de 17 dígitos sobre mapa_vin)
        if len(vin_norm) == 17:
            mejor_v, mejor_dist = None, 99
            for k_vin, v in mapa_vin.items():
                if len(k_vin) != 17 or k_vin[:4] != vin_norm[:4]:
                    continue
                dist = sum(1 for a, b in zip(k_vin, vin_norm) if a != b)
                if dist <= 2 and dist < mejor_dist:
                    mejor_dist = dist
                    mejor_v = v
            if mejor_v is not None:
                return _fijar_chasis_detectado(mejor_v, "vin_ocr_corregido", f"Corregido OCR desde {vin_norm}")

        # 3) Cruce con Tabla Maestra de 84,013 vehículos -> homologar a plataforma gemela en catálogo
        with get_db_fn(readonly=True) as cur:
            fila_m = None
            if len(vin_norm) >= 11:
                cur.execute("""
                    SELECT vin, id_producto, marca, sub_marca, modelo_bj, modelo_oficial, division
                    FROM vehiculos_maestro
                    WHERE UPPER(TRIM(vin)) = %s OR UPPER(TRIM(vin)) LIKE %s
                    LIMIT 1
                """, (vin_norm, f"%{vin_norm[-8:]}"))
                fila_m = cur.fetchone()

            if fila_m:
                id_prod = (fila_m["id_producto"] or "").strip().upper()
                bj_m = (fila_m["modelo_bj"] or "").strip().upper()
                sub_m = (fila_m["sub_marca"] or fila_m["marca"] or "").strip().upper()
                # Buscar gemelo exacto por id_producto o codigo_vehiculo o modelo_bj en mapa_vin
                for v in mapa_vin.values():
                    if id_prod and (
                        (v.get("id_producto") or "").upper() == id_prod
                        or (v.get("codigo_vehiculo") or "").upper() == id_prod
                    ):
                        return _fijar_chasis_detectado(
                            v,
                            "homologado_tabla_maestra_84k",
                            f"VIN {fila_m['vin']} homologado por plataforma {id_prod}",
                        )
                for v in mapa_vin.values():
                    if bj_m and (v.get("modelo_bj") or "").upper() == bj_m:
                        return _fijar_chasis_detectado(
                            v,
                            "homologado_serie_bj_84k",
                            f"VIN {fila_m['vin']} homologado a serie {bj_m}",
                        )

        # 4) Decodificación por prefijo de estructura Foton (WMI + VDS primeros 8 caracteres del VIN) o modelo_impreso
        if len(vin_norm) >= 8:
            pref8 = vin_norm[:8]
            candidatos_pref = [v for k, v in mapa_vin.items() if k.startswith(pref8)]
            if not candidatos_pref and len(vin_norm) >= 6:
                candidatos_pref = [v for k, v in mapa_vin.items() if k.startswith(vin_norm[:6])]
            if candidatos_pref:
                elegido = candidatos_pref[0]
                return _fijar_chasis_detectado(
                    elegido,
                    "prefijo_wmi_vds",
                    f"VIN externo {vin_norm} -> misma familia estructural {vin_norm[:8]}",
                )

        if mod_hint:
            m_bj = re.search(r"BJ\d{4}", mod_hint)
            clave_m = m_bj.group(0) if m_bj else mod_hint[:10]
            for v in mapa_vin.values():
                blob = f"{v.get('sub_marca','')} {v.get('modelo_comercial','')} {v.get('modelo_bj','')}".upper()
                if clave_m in blob:
                    return _fijar_chasis_detectado(v, "modelo_en_documento", f"Detectado por modelo {clave_m}")

        return {
            "encontrado": False,
            "texto_evaluado": vin_norm or raw,
            "sugerencia": "Usa listar_modelos_y_series_bj para mostrar las familias disponibles.",
        }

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

    _SINONIMOS_TECNICOS = {
        "collarin": ["cojinete de desembrague", "rodamiento de desembrague", "release bearing"],
        "prensa": ["plato de presion", "cubierta de embrague", "pressure plate"],
        "bombin": ["cilindro esclavo", "cilindro auxiliar", "slave cylinder"],
        "reten": ["sello de aceite", "retenedor", "oil seal"],
        "retenedor": ["sello de aceite", "reten", "oil seal"],
        "empaque": ["empaquetadura", "junta", "gasket"],
        "empaquetadura": ["junta", "empaque", "gasket"],
        "faro": ["farol", "lampara", "headlamp"],
        "pastillas": ["pastilla de freno", "brake pad"],
        "zapatas": ["zapata de freno", "brake shoe"],
        "radiador": ["radiator", "nucleo de radiador"],
        "culata": ["cabezote", "tapa de cilindros", "cylinder head"],
        "cardan": ["arbol de transmision", "eje cardan", "propeller shaft"],
        "amortiguador": ["shock absorber", "amortiguador"],
        "parachoques": ["parachoque", "defensa", "bumper"],
        "parachoque": ["parachoques", "defensa", "bumper"],
    }

    def buscar_repuestos_epc(terminos_busqueda: List[str], solo_vehiculo_activo: bool = True) -> list:
        """Busca repuestos en el catálogo PostgreSQL usando una lista de términos en español e inglés (o códigos OEM),
        con ranking por relevancia, expansión de sinónimos técnicos y consulta de stock/precio.
        Si solo_vehiculo_activo es True y hay un VIN activo, filtra estrictamente para el chasis actual."""
        try:
            terminos_base = [str(t).strip() for t in (terminos_busqueda or []) if t and len(str(t).strip()) >= 2][:6]
            if not terminos_base:
                return []

            terminos = list(terminos_base)
            for tb in terminos_base:
                tl = tb.lower()
                for clave_s, syns in _SINONIMOS_TECNICOS.items():
                    if clave_s in tl:
                        for sy in syns:
                            if sy not in terminos and len(terminos) < 12:
                                terminos.append(sy)

            pide_ferreteria = any(
                w in " ".join(terminos_base).lower()
                for w in ("perno", "tuerca", "arandela", "tornillo", "abrazadera", "seguro", "pasador", "grapa")
            )

            if tiene_imagenes and not escaneo_ia:
                escaneo_ia.update({
                    "icono": "🔍",
                    "titulo": "Identificación visual de repuesto",
                    "detalle": "Contrastado contra galería fotográfica y planos Foton",
                })

            def _puntuar_candidato(cod: str, nom: str, es_bom: bool) -> int:
                cod_up = (cod or "").upper()
                nom_low = (nom or "").lower()
                score = 80 if es_bom else 0
                for tb in terminos_base:
                    tb_low = tb.lower()
                    tb_norm = _norm_cod(tb)
                    if tb_norm and cod_up == tb_norm:
                        score += 1000
                    elif tb_norm and tb_norm in cod_up:
                        score += 350
                    if tb_low in nom_low:
                        score += 140
                    else:
                        palabras = [p for p in tb_low.split() if len(p) >= 3]
                        hits = sum(1 for p in palabras if p in nom_low)
                        score += hits * 45
                for t_ex in terminos:
                    if t_ex.lower() in nom_low:
                        score += 55
                if not pide_ferreteria:
                    if re.match(r"^[QSL][0-9]", cod_up):
                        score -= 160
                    elif any(fw in nom_low for fw in ("perno ", "tuerca ", "arandela ", "tornillo ")):
                        score -= 120
                return score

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
                        LIMIT 60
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
                        LIMIT 45
                    """, params_bom)
                    filas_bom = cur.fetchall()

                    candidatos_map = {}
                    for r in filas_bom:
                        cod = r["codigo_parte"]
                        sc = _puntuar_candidato(cod, r["nombre_parte"], True)
                        if cod not in candidatos_map or sc > candidatos_map[cod]["_score"]:
                            rama_es, _ = canonizar_rama(r["rama"] or "")
                            candidatos_map[cod] = {
                                "_score": sc,
                                "codigo_oem": cod,
                                "nombre": r["nombre_parte"],
                                "sistema": rama_es,
                                "rama_raw": r["rama"] or "",
                                "codigo_subgrupo": r["codigo_subgrupo"] or "",
                                "globo_plano": r["globo"] or "",
                                "cantidad_sugerida": r["cantidad"] or "1",
                                "compatible_chasis_activo": True,
                            }

                    for r in filas:
                        cod = r["codigo_parte"]
                        sc = _puntuar_candidato(cod, r["nombre_parte"], False)
                        if cod in candidatos_map:
                            continue
                        sub_c = (r["codigo_subgrupo"] or "").strip()
                        if not sub_c and "(" in (r["subgrupo"] or ""):
                            m = re.search(r"\(([A-Za-z0-9._\-]{5,})\)\s*$", r["subgrupo"] or "")
                            if m:
                                sub_c = m.group(1)
                        rama_es, _ = canonizar_rama(r["rama"] or "")
                        candidatos_map[cod] = {
                            "_score": sc,
                            "codigo_oem": cod,
                            "nombre": r["nombre_parte"],
                            "sistema": rama_es,
                            "rama_raw": r["rama"] or "",
                            "subgrupo_nombre": r["subgrupo"] or "",
                            "codigo_subgrupo": sub_c,
                            "globo_plano": "",
                            "cantidad_sugerida": "1",
                            "compatible_chasis_activo": True,
                        }

                    ordenados = sorted(candidatos_map.values(), key=lambda x: (-x["_score"], x["codigo_oem"]))[:18]
                    for item in ordenados:
                        _registrar_candidato(
                            item["codigo_oem"], item["nombre"], item.pop("rama_raw", ""),
                            item["codigo_subgrupo"], item.get("globo_plano", ""), item.get("cantidad_sugerida", "1")
                        )
                        item.pop("_score", None)
                        resultados.append(item)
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
            import traceback
            traceback.print_exc()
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
        """Consulta el detalle exacto, compatibilidad entre modelos y subgrupo de un código OEM (incluye
        recuperación difusa pg_trgm para etiquetas manchadas o códigos grabados parcialmente borrosos en fotos)."""
        try:
            cod_norm = _norm_cod(codigo_oem)
            if len(cod_norm) < 4:
                return {"encontrado": False}
            variantes = _variantes_ocr_codigo_oem(cod_norm)

            with get_db_fn(readonly=True) as cur:
                # 1) Búsqueda exacta sobre las 44,073 entradas de buscador_partes (incluye c3d_bom y contenedores)
                cur.execute("""
                    SELECT codigo, nombre, tipo, rama, tiene_foto
                    FROM buscador_partes
                    WHERE norm = ANY(%s)
                    ORDER BY (norm = %s) DESC, tiene_foto DESC
                    LIMIT 3
                """, (variantes, cod_norm))
                coincidencias = cur.fetchall()
                metodo_cod = "exacto"

                # 2) Prefijo / Subcadena si la etiqueta estaba cortada (ej. falta sufijo A0)
                if not coincidencias and len(cod_norm) >= 6:
                    cur.execute("""
                        SELECT codigo, nombre, tipo, rama, tiene_foto
                        FROM buscador_partes
                        WHERE norm LIKE %s OR norm LIKE %s
                        ORDER BY tiene_foto DESC, LENGTH(norm) ASC
                        LIMIT 4
                    """, (f"{cod_norm}%", f"%{cod_norm}%"))
                    coincidencias = cur.fetchall()
                    metodo_cod = "parcial_prefijo"

                # 3) Recuperación difusa OCR por trigramas (pg_trgm SIMILARITY)
                if not coincidencias and len(cod_norm) >= 6:
                    cur.execute("""
                        SELECT codigo, nombre, tipo, rama, tiene_foto, SIMILARITY(norm, %s) AS sim
                        FROM buscador_partes
                        WHERE norm %% %s OR SIMILARITY(norm, %s) >= 0.58
                        ORDER BY SIMILARITY(norm, %s) DESC, tiene_foto DESC
                        LIMIT 4
                    """, (cod_norm, cod_norm, cod_norm, cod_norm))
                    coincidencias = cur.fetchall()
                    metodo_cod = "ocr_difuso_trgm"

                if not coincidencias:
                    return {"encontrado": False, "codigo_consultado": codigo_oem}

                principal = coincidencias[0]
                cod_real = principal["codigo"]

                # Resolver subgrupo y globo si existe en catalogo_partes o c3d_bom
                cur.execute("""
                    SELECT codigo_subgrupo, subgrupo
                    FROM catalogo_partes
                    WHERE codigo_parte = %s
                    ORDER BY (codigo_vehiculo = %s) DESC
                    LIMIT 1
                """, (cod_real, cv_activo))
                rcp = cur.fetchone()
                sub_c = (rcp["codigo_subgrupo"] if rcp else "") or ""
                if not sub_c and rcp and "(" in (rcp["subgrupo"] or ""):
                    m_s = re.search(r"\(([A-Za-z0-9._\-]{5,})\)\s*$", rcp["subgrupo"] or "")
                    if m_s:
                        sub_c = m_s.group(1)

                globo_c = ""
                if not sub_c:
                    cur.execute("""
                        SELECT p.part_id, b.globo
                        FROM c3d_bom b
                        JOIN c3d_paquetes p ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
                        WHERE b.codigo_parte = %s
                        ORDER BY (b.codigo_vehiculo = %s) DESC
                        LIMIT 1
                    """, (cod_real, cv_activo))
                    rbm = cur.fetchone()
                    if rbm:
                        sub_c = rbm["part_id"] or ""
                        globo_c = rbm["globo"] or ""

                _registrar_candidato(cod_real, principal["nombre"], principal["rama"], sub_c, globo_c)

                cur.execute("""
                    SELECT DISTINCT bm.comercial, bm.modelo_bj, pm.codigo_vehiculo
                    FROM buscador_pm pm
                    JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
                    WHERE pm.codigo = %s
                    LIMIT 12
                """, (cod_real,))
                filas_mods = cur.fetchall()
                mods = sorted({f"{m['comercial']} {m['modelo_bj']}".strip() for m in filas_mods})
                compatible_activo = any(m["codigo_vehiculo"] == cv_activo for m in filas_mods) if cv_activo else None

                if tiene_imagenes:
                    escaneo_ia.update({
                        "icono": "🏷️",
                        "titulo": "Código OEM reconocido por Visión IA",
                        "detalle": f"{cod_real} · {principal['nombre']}" + (f" (leído de '{codigo_oem}')" if cod_real.upper() != codigo_oem.strip().upper() else ""),
                    })
                    if not accion_automatica:
                        accion_automatica.update({
                            "tipo": "mostrar_parte",
                            "codigo": cod_real,
                            "metodo": metodo_cod,
                        })

                alternativas = [
                    {"codigo_oem": c["codigo"], "nombre": c["nombre"]}
                    for c in coincidencias[1:4]
                ]
                return {
                    "encontrado": True,
                    "metodo_coincidencia": metodo_cod,
                    "codigo_leido": codigo_oem,
                    "codigo_oem_oficial": cod_real,
                    "nombre": principal["nombre"],
                    "sistema": canonizar_rama(principal["rama"] or "")[0],
                    "codigo_subgrupo": sub_c,
                    "globo_plano": globo_c,
                    "compatible_con_vehiculo_activo": compatible_activo,
                    "modelos_compatibles": mods[:8],
                    "otras_similares_ocr": alternativas,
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
            "Si la foto contiene un VIN, tarjeta de propiedad o placa, llama a `activar_o_resolver_vin_placa`. "
            "Si pide repuestos sin indicar modelo, usa `listar_modelos_y_series_bj`."
        )

    if parte_contexto:
        bloques_ctx.append(f"[PIEZA ABIERTA EN FICHA DERECHA]: Código OEM={parte_contexto}.")

    if tiene_imagenes:
        bloques_ctx.append(
            f"[MODO ESCÁNER MULTIMODAL ACTIVO]: El usuario adjuntó {len(partes_imagen)} imagen(es) de WhatsApp/Cámara. "
            "Examina texto impreso, códigos grabados en relieve, placas VIN o la forma física del repuesto."
        )

    contents = []
    for turno in (historial or [])[-6:]:
        rol = "user" if turno.get("role") == "user" else "model"
        txt_h = (turno.get("text") or "").strip()
        if txt_h:
            contents.append(types.Content(role=rol, parts=[types.Part.from_text(text=txt_h)]))

    texto_consulta = pregunta.strip() if pregunta else (
        "Analiza la(s) fotografía(s) adjunta(s): si es tarjeta de propiedad o placa VIN, activa el vehículo; "
        "si tiene código OEM o etiqueta, búscalo en el catálogo; si es una pieza física o lista manuscrita, "
        "identifícala y muéstrame los repuestos exactos con foto y plano."
    )
    mensaje_actual = "\n".join(bloques_ctx) + "\n\n[CONSULTA EN MOSTRADOR]: " + texto_consulta
    partes_usuario = list(partes_imagen) + [types.Part.from_text(text=mensaje_actual)]
    contents.append(types.Content(role="user", parts=partes_usuario))

    cli = _get_client(con_vision=tiene_imagenes)
    ultimo_error = None
    texto_respuesta = ""
    modelo_usado = ""

    vistos_m = set()
    lista_modelos = []
    for m in MODELOS_FALLBACK:
        if m and m not in vistos_m:
            vistos_m.add(m)
            lista_modelos.append(m)

    max_calls = 6 if tiene_imagenes else 4
    budget_think = 384 if tiene_imagenes else 256

    for nombre_modelo in lista_modelos:
        try:
            resp = cli.models.generate_content(
                model=nombre_modelo,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT_EXPERTO,
                    tools=[
                        activar_o_resolver_vin_placa,
                        listar_modelos_y_series_bj,
                        buscar_repuestos_epc,
                        obtener_despiece_subgrupo,
                        inspeccionar_codigo_oem,
                        buscar_vehiculo_flota,
                    ],
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=max_calls),
                    thinking_config=types.ThinkingConfig(thinking_budget=budget_think),
                    temperature=0.15,
                ),
            )
            partes_txt = []
            if resp.candidates and resp.candidates[0].content and resp.candidates[0].content.parts:
                for pt in resp.candidates[0].content.parts:
                    if getattr(pt, "text", None):
                        partes_txt.append(pt.text)
            texto_respuesta = "\n".join(partes_txt).strip() or (resp.text or "").strip()
            modelo_usado = nombre_modelo
            break
        except Exception as err:
            ultimo_error = err
            continue

    if not texto_respuesta and ultimo_error:
        raise ultimo_error

    if tiene_imagenes and not escaneo_ia:
        escaneo_ia = {
            "icono": "📸",
            "titulo": "Análisis Visual IA completado",
            "detalle": f"{len(partes_imagen)} imagen(es) procesada(s)",
        }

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
        "accion_automatica": accion_automatica or None,
        "escaneo_ia": escaneo_ia or None,
    }
