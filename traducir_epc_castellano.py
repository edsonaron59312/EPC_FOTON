"""
traducir_epc_castellano.py — Traducción Estructural Completa de EPC FOTON al Castellano Técnico Automotriz (Perú / Latam).

Fases soportadas:
  python traducir_epc_castellano.py --preparar   # Crea diccionario_epc_es, columnas *_orig de respaldo y audita pendientes
  python traducir_epc_castellano.py --prueba     # Prueba 1 lote real (inglés + chino) y verifica calidad y velocidad
  python traducir_epc_castellano.py --traducir   # Traduce en paralelo con checkpoint en Supabase todos los textos únicos
  python traducir_epc_castellano.py --aplicar    # Actualiza catalogo_partes, c3d_bom, c3d_hojas, vehiculos_maestro y flota_sidebar_cache
"""
import os
import re
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional, Set, Tuple

import psycopg2
from psycopg2.extras import RealDictCursor, execute_values
from dotenv import load_dotenv
from google import genai
from google.genai import types

from epc_catalogo_utils import canonizar_rama

load_dotenv()

DB_URL = (os.environ.get("SUPABASE_DATABASE_URL") or os.environ.get("DATABASE_URL") or "").strip().strip('"')
GEMINI_KEY = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip().strip('"')

MODELOS_TRADUCCION = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_NIVEL_CON_CODIGO = re.compile(r"^(.*?)\(([A-Za-z0-9][A-Za-z0-9._\-]{4,})\)\s*$")
_SOLO_CODIGO_O_NUM = re.compile(r"^[0-9A-Z._\-\s/×*()+]+$")

DIVISIONES_ES: Dict[str, str] = {
    "Heavy Duty Commercial Vehicle": "Vehículos Comerciales Pesados",
    "Light Duty Truck": "Camiones Ligeros y Medianos",
    "Passenger Vehicle": "Pickups y Vans de Pasajeros",
    "Minicar Vehicle": "Minicamiones y Utilitarios",
    "Ouhui Commercial Vehicle": "Buses Comerciales Ouhui",
    "Light Duty Truck / Passenger Vehicle": "Camiones Ligeros / Pasajeros",
    "Minicar Vehicle / Passenger Vehicle": "Utilitarios / Pasajeros",
    "Heavy Duty Commercial Vehicle / Light Duty Truck": "Pesados / Camiones Ligeros",
    "Heavy Duty Commercial Vehicle / Minicar Vehicle / Passenger Vehicle": "Multisegmento Comercial",
    "DIVISIÓN GENERAL": "División General",
}

SISTEMA_PROMPT_TRADUCTOR = """Eres el Ingeniero Jefe de Catalogación de Repuestos de FOTON Perú / Latinoamérica.
Tu única tarea es traducir nombres técnicos de repuestos, subgrupos y planos automotrices (desde inglés y/o chino mandarín) al CASTELLANO TÉCNICO AUTOMOTRIZ usado en Perú y Latinoamérica.

GLOSARIO OBLIGATORIO FOTON PERÚ / LATAM:
- Assy / Assembly / Sub-assy / 总成 / 合件 -> Conjunto de ... (ej. "Clutch Driven Disc Assy." -> "Conjunto de disco de embrague")
- Clutch release bearing / 分离轴承 -> Collarín de embrague
- Clutch pressure plate / 压盘 -> Prensa de embrague
- Master cylinder / 主缸 / 总泵 -> Bomba principal
- Slave cylinder / 工作缸 / 分泵 -> Bombín esclavo
- Oil seal / 油封 -> Retén de aceite | Seal ring / 密封圈 -> Anillo obturador / O-ring
- Gasket / 垫片 / 衬垫 -> Empaquetadura | Washer / 垫圈 -> Arandela | Spring washer / 弹簧垫圈 -> Arandela de presión
- Cylinder head / 气缸盖 -> Culata | Crankshaft / 曲轴 -> Cigüeñal | Camshaft / 凸轮轴 -> Árbol de levas
- Connecting rod / 连杆 -> Biela | Flywheel / 飞轮 -> Volante de motor | Oil pan / 油底壳 -> Cárter de aceite
- Propeller shaft / Drive shaft / 传动轴 -> Árbol cardán | Universal joint / 万向节 / 十字轴 -> Cruceta de cardán
- Leaf spring / 钢板弹簧 -> Muelle de ballesta | Shock absorber / 减振器 -> Amortiguador | Bushing / 衬套 -> Bocina / Buje
- Tie rod end / 横拉杆接头 -> Terminal de dirección | Steering knuckle / 转向节 -> Muñón de dirección
- Wheel hub / 轮毂 -> Bocamaza de rueda | Bearing / 轴承 -> Rodamiento
- Brake pad / 制动块 / 刹车片 -> Pastilla de freno | Brake shoe / 制动蹄 -> Zapata de freno | Brake caliper / 制动钳 -> Mordaza de freno | Brake drum / 制动鼓 -> Tambor de freno
- Bumper / 保险杠 -> Parachoques | Headlamp / 前照灯 -> Faro delantero | Taillamp / 后组合灯 -> Faro posterior
- Rearview mirror / 后视镜 -> Espejo retrovisor | Windshield / 风窗玻璃 -> Parabrisas | Wiper blade / 刮水片 -> Plumilla limpiaparabrisas
- Wiring harness / 线束 -> Ramal eléctrico | Switch / 开关 -> Interruptor | Relay / 继电器 -> Relé
- Hose / 软管 -> Manguera | Pipe / Tube / 管 -> Tubería | Fitting / Connector / Joint / 接头 -> Racor / Conector
- Bracket / Support / 支架 -> Soporte | Bolt / 螺栓 -> Perno | Hexagon flange bolt / 六角法兰面螺栓 -> Perno hexagonal con brida
- Nut / 螺母 -> Tuerca | Screw / 螺钉 -> Tornillo | Stud / 双头螺柱 -> Espárrago | Clip / Clamp / 卡扣 / 管夹 -> Grapa / Abrazadera
- LH / Left / 左 -> Izq. | RH / Right / 右 -> Der. | Front / 前 -> Delantero | Rear / 后 -> Posterior | Upper / 上 -> Superior | Lower / 下 -> Inferior

REGLAS ESTRICTAS DE FORMATO:
1. Recibirás líneas numeradas con formato exacto: ID|Texto original
2. Devuelve ÚNICAMENTE las mismas líneas numeradas con formato exacto: ID|Traducción en castellano
3. NO omitas ningún ID, NO agregues bloques markdown (```), NO agregues explicaciones.
4. Conserva intactas las medidas, roscas, voltajes y siglas técnicas: (M22), (M16-6), M8×25, 12V, 24V, ABS, EBD, ESP, DPF, SCR, EGR, ECU, OBD, GVW.
5. NUNCA dejes caracteres chinos ni palabras en inglés sin traducir. Capitaliza solo la primera letra de la frase (y siglas propias).
"""


def conectar_db():
    conn = psycopg2.connect(
        DB_URL,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=5,
    )
    with conn.cursor() as cur:
        cur.execute("SET statement_timeout = 0;")
    conn.commit()
    return conn


def partir_etiqueta_y_sufijos(texto: str) -> Tuple[str, str, str]:
    """
    Separa 'Brake Line (ABS)(1S51263560009)<nota>' en:
      base_limpia = 'Brake Line (ABS)'
      cod_sufijo  = '(1S51263560009)' (o '')
      tag_extra   = '<nota>' (o '')
    """
    raw = (texto or "").strip()
    if not raw:
        return "", "", ""
    if "<" in raw:
        antes_tag, resto_tag = raw.split("<", 1)
        tag_extra = "<" + resto_tag
    else:
        antes_tag, tag_extra = raw, ""

    antes_tag = antes_tag.strip()
    m = _NIVEL_CON_CODIGO.match(antes_tag)
    if m and any(ch.isdigit() for ch in m.group(2)):
        return m.group(1).strip(), f"({m.group(2)})", tag_extra
    return antes_tag, "", tag_extra


def normalizar_origen(texto: str) -> str:
    """Limpia prefijo chino en cadenas mixtas '中文/English' cuando la derecha ya es texto latino."""
    t = re.sub(r"\s+", " ", (texto or "").strip())
    if "/" in t and _CJK_RE.search(t):
        partes = [p.strip() for p in t.split("/") if p.strip()]
        latinas = [p for p in partes if not _CJK_RE.search(p) and any(c.isalpha() for c in p)]
        if latinas:
            t = " / ".join(latinas)
    return t.strip()


def requiere_traduccion(texto_norm: str) -> bool:
    if not texto_norm:
        return False
    if _CJK_RE.search(texto_norm):
        return True
    if len(texto_norm) < 2:
        return False
    # Si no tiene letras minúsculas y parece código puro (ej. Q1840820, 1S64771300003, M12X1.5)
    letras = [c for c in texto_norm if c.isalpha()]
    if not letras:
        return False
    if _SOLO_CODIGO_O_NUM.match(texto_norm) and len(letras) <= 3 and any(c.isdigit() for c in texto_norm):
        return False
    return True


def preparar_esquema_y_respaldo():
    print("[1/3] Conectando a Supabase y preparando esquema de respaldo...", flush=True)
    conn = conectar_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS diccionario_epc_es (
                    texto_origen TEXT PRIMARY KEY,
                    texto_es TEXT NOT NULL,
                    fuente VARCHAR(30) DEFAULT 'gemini',
                    actualizado_en TIMESTAMPTZ DEFAULT NOW()
                );
            """)
            cur.execute("""
                ALTER TABLE catalogo_partes ADD COLUMN IF NOT EXISTS rama_orig TEXT;
                ALTER TABLE catalogo_partes ADD COLUMN IF NOT EXISTS subgrupo_orig TEXT;
                ALTER TABLE catalogo_partes ADD COLUMN IF NOT EXISTS sub_subgrupo_orig TEXT;
                ALTER TABLE catalogo_partes ADD COLUMN IF NOT EXISTS nombre_parte_orig TEXT;

                ALTER TABLE c3d_bom ADD COLUMN IF NOT EXISTS nombre_en_orig TEXT;
                ALTER TABLE c3d_hojas ADD COLUMN IF NOT EXISTS titulo_en_orig TEXT;
                ALTER TABLE vehiculos_maestro ADD COLUMN IF NOT EXISTS division_orig VARCHAR(150);
            """)
        conn.commit()

        print("[2/3] Guardando respaldo intacto de textos originales de fábrica (*_orig)...", flush=True)
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE catalogo_partes
                SET rama_orig = rama,
                    subgrupo_orig = subgrupo,
                    sub_subgrupo_orig = sub_subgrupo,
                    nombre_parte_orig = nombre_parte
                WHERE nombre_parte_orig IS NULL AND subgrupo_orig IS NULL;
            """)
            print(f"  -> catalogo_partes respaldadas: {cur.rowcount:,} filas nuevas", flush=True)

            cur.execute("""
                UPDATE c3d_bom
                SET nombre_en_orig = nombre_en
                WHERE nombre_en_orig IS NULL;
            """)
            print(f"  -> c3d_bom respaldadas: {cur.rowcount:,} filas nuevas", flush=True)

            cur.execute("""
                UPDATE c3d_hojas
                SET titulo_en_orig = titulo_en
                WHERE titulo_en_orig IS NULL;
            """)
            print(f"  -> c3d_hojas respaldadas: {cur.rowcount:,} filas nuevas", flush=True)

            cur.execute("""
                UPDATE vehiculos_maestro
                SET division_orig = division
                WHERE division_orig IS NULL;
            """)
            print(f"  -> vehiculos_maestro respaldadas: {cur.rowcount:,} filas nuevas", flush=True)

            # Insertar divisiones fijas en diccionario_epc_es
            pares_div = [(k, v, "glosario_fijo") for k, v in DIVISIONES_ES.items()]
            execute_values(
                cur,
                """
                INSERT INTO diccionario_epc_es (texto_origen, texto_es, fuente)
                VALUES %s
                ON CONFLICT (texto_origen) DO UPDATE SET texto_es = EXCLUDED.texto_es
                """,
                pares_div,
            )
        conn.commit()
    finally:
        conn.close()

    unicos, ya_traducidos = recolectar_textos_pendientes()
    pendientes = unicos - ya_traducidos
    con_cjk = sum(1 for x in pendientes if _CJK_RE.search(x))
    print(f"[3/3] Auditoría lista: {len(unicos):,} textos únicos totales | {len(ya_traducidos):,} ya en diccionario | {len(pendientes):,} pendientes ({con_cjk:,} en chino).", flush=True)


def recolectar_textos_pendientes() -> Tuple[Set[str], Set[str]]:
    conn = conectar_db()
    textos: Set[str] = set()
    ya: Set[str] = set()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT texto_origen FROM diccionario_epc_es")
            ya = {r[0] for r in cur.fetchall() if r[0]}

            # 1) catalogo_partes: nombre_parte_orig
            cur.execute("SELECT DISTINCT COALESCE(nombre_parte_orig, nombre_parte) FROM catalogo_partes WHERE COALESCE(nombre_parte_orig, nombre_parte, '') <> ''")
            for (raw,) in cur.fetchall():
                tn = normalizar_origen(raw)
                if requiere_traduccion(tn):
                    textos.add(tn)

            # 2) catalogo_partes: subgrupo_orig (sin sufijo (CODIGO))
            cur.execute("SELECT DISTINCT COALESCE(subgrupo_orig, subgrupo) FROM catalogo_partes WHERE COALESCE(subgrupo_orig, subgrupo, '') <> ''")
            for (raw,) in cur.fetchall():
                base, _, _ = partir_etiqueta_y_sufijos(raw)
                tn = normalizar_origen(base)
                if requiere_traduccion(tn):
                    textos.add(tn)

            # 3) catalogo_partes: sub_subgrupo_orig (cada nivel separado por ' > ', sin (CODIGO))
            cur.execute("SELECT DISTINCT COALESCE(sub_subgrupo_orig, sub_subgrupo) FROM catalogo_partes WHERE COALESCE(sub_subgrupo_orig, sub_subgrupo, '') <> ''")
            for (raw,) in cur.fetchall():
                for niv in (raw or "").split(" > "):
                    base, _, _ = partir_etiqueta_y_sufijos(niv)
                    tn = normalizar_origen(base)
                    if requiere_traduccion(tn):
                        textos.add(tn)

            # 4) c3d_bom: nombre_en_orig / nombre_zh
            cur.execute("SELECT DISTINCT COALESCE(NULLIF(COALESCE(nombre_en_orig, nombre_en), ''), nombre_zh) FROM c3d_bom")
            for (raw,) in cur.fetchall():
                if raw:
                    tn = normalizar_origen(raw)
                    if requiere_traduccion(tn):
                        textos.add(tn)

            # 5) c3d_hojas: titulo_en_orig / titulo_zh
            cur.execute("SELECT DISTINCT COALESCE(NULLIF(COALESCE(titulo_en_orig, titulo_en), ''), titulo_zh) FROM c3d_hojas")
            for (raw,) in cur.fetchall():
                if raw:
                    tn = normalizar_origen(raw)
                    if requiere_traduccion(tn):
                        textos.add(tn)
    finally:
        conn.close()
    return textos, ya


_tls = threading.local()


def _get_genai_client() -> genai.Client:
    cli = getattr(_tls, "client", None)
    if cli is None:
        cli = genai.Client(
            api_key=GEMINI_KEY,
            http_options={"timeout": 45000, "retry_options": {"attempts": 2}},
        )
        _tls.client = cli
    return cli


def traducir_lote_gemini(lote: List[str], seed_idx: int = 0) -> Dict[str, str]:
    """Traduce un lote de textos únicos rotando modelos de alta cuota y devolviendo {texto_origen: texto_es}."""
    lineas_entrada = [f"{i + 1}|{txt}" for i, txt in enumerate(lote)]
    prompt_usuario = "\n".join(lineas_entrada)

    cli = _get_genai_client()
    ultimo_err = None
    orden_modelos = MODELOS_TRADUCCION[seed_idx % len(MODELOS_TRADUCCION):] + MODELOS_TRADUCCION[:seed_idx % len(MODELOS_TRADUCCION)]

    for modelo in orden_modelos:
        for intento in range(2):
            try:
                if "gemma" in modelo:
                    cfg = types.GenerateContentConfig(temperature=0.1)
                    contenido = SISTEMA_PROMPT_TRADUCTOR + "\n\nTEXTOS A TRADUCIR:\n" + prompt_usuario
                else:
                    cfg = types.GenerateContentConfig(
                        system_instruction=SISTEMA_PROMPT_TRADUCTOR,
                        temperature=0.1,
                        thinking_config=types.ThinkingConfig(thinking_budget=0),
                    )
                    contenido = prompt_usuario

                resp = cli.models.generate_content(
                    model=modelo,
                    contents=contenido,
                    config=cfg,
                )
                partes_txt = []
                if resp.candidates and resp.candidates[0].content and resp.candidates[0].content.parts:
                    for pt in resp.candidates[0].content.parts:
                        if getattr(pt, "text", None):
                            partes_txt.append(pt.text)
                texto_out = "\n".join(partes_txt).strip()
                mapa_idx: Dict[int, str] = {}
                for linea in texto_out.splitlines():
                    linea = linea.strip()
                    if not linea or "|" not in linea:
                        continue
                    idx_s, trad = linea.split("|", 1)
                    idx_s = re.sub(r"[^0-9]", "", idx_s)
                    trad = trad.strip()
                    if idx_s.isdigit() and trad:
                        mapa_idx[int(idx_s)] = trad

                resultado: Dict[str, str] = {}
                for i, orig in enumerate(lote):
                    tr = mapa_idx.get(i + 1)
                    if tr and not _CJK_RE.search(tr):
                        resultado[orig] = tr

                if len(resultado) >= max(1, int(len(lote) * 0.80)):
                    return resultado
            except Exception as e:
                ultimo_err = e
                msg_e = str(e)
                if "PerDay" in msg_e or "per day" in msg_e.lower():
                    break  # Saltar inmediatamente al siguiente modelo si agotó cuota diaria
                time.sleep(2.5 * (intento + 1))

    if ultimo_err:
        raise RuntimeError(f"Fallo lote ({len(lote)} items): {str(ultimo_err)[:160]}")
    return {}


def guardar_traducciones_db(pares: List[Tuple[str, str, str]]):
    if not pares:
        return
    conn = conectar_db()
    try:
        with conn.cursor() as cur:
            execute_values(
                cur,
                """
                INSERT INTO diccionario_epc_es (texto_origen, texto_es, fuente)
                VALUES %s
                ON CONFLICT (texto_origen) DO UPDATE
                SET texto_es = EXCLUDED.texto_es,
                    fuente = EXCLUDED.fuente,
                    actualizado_en = NOW()
                """,
                pares,
                page_size=500,
            )
        conn.commit()
    finally:
        conn.close()


def ejecutar_prueba():
    unicos, ya = recolectar_textos_pendientes()
    pend = sorted(unicos - ya)
    con_zh = [x for x in pend if _CJK_RE.search(x)][:15]
    con_en = [x for x in pend if not _CJK_RE.search(x)][:25]
    muestra = con_en + con_zh
    print(f"Probando lote real con {len(muestra)} textos (25 inglés + 15 chino)...", flush=True)
    t0 = time.time()
    res = traducir_lote_gemini(muestra)
    dt = time.time() - t0
    print(f"Traducidos {len(res)}/{len(muestra)} en {dt:.2f}s:", flush=True)
    for k in muestra[:12] + con_zh[:8]:
        print(f"  {k!r}  ==>  {res.get(k)!r}", flush=True)
    guardar_traducciones_db([(k, v, "gemini") for k, v in res.items()])
    print("Guardados en diccionario_epc_es correctamente.", flush=True)


def ejecutar_traduccion_masiva(batch_size: int = 140, workers: int = 8):
    for ronda in range(1, 6):
        unicos, ya = recolectar_textos_pendientes()
        pendientes = sorted(unicos - ya)
        if not pendientes:
            print("¡0 textos pendientes! El 100% está traducido en diccionario_epc_es.", flush=True)
            return

        # En rondas de rescate usamos lotes medianos para máxima precisión línea a línea
        tam_lote = batch_size if ronda == 1 else max(40, batch_size // (2 ** (ronda - 1)))
        lotes = [pendientes[i:i + tam_lote] for i in range(0, len(pendientes), tam_lote)]
        print(f"\n=== RONDA {ronda}: {len(pendientes):,} textos pendientes en {len(lotes)} lotes (tam={tam_lote}, workers={workers}) ===", flush=True)

        t_inicio = time.time()
        completados_lotes = 0
        traducidos_ronda = 0
        buffer_db: List[Tuple[str, str, str]] = []
        lock_buf = threading.Lock()

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futuros = {pool.submit(traducir_lote_gemini, lt, idx): idx for idx, lt in enumerate(lotes)}
            for fut in as_completed(futuros):
                completados_lotes += 1
                try:
                    mapa = fut.result()
                except Exception as e:
                    print(f"  [WARN] Lote falló (se reintentará en siguiente ronda): {e}", flush=True)
                    continue

                nuevos = [(k, v, "gemini") for k, v in mapa.items()]
                traducidos_ronda += len(nuevos)
                a_guardar = None
                with lock_buf:
                    buffer_db.extend(nuevos)
                    if len(buffer_db) >= 350:
                        a_guardar = list(buffer_db)
                        buffer_db.clear()

                if a_guardar:
                    guardar_traducciones_db(a_guardar)

                if completados_lotes % 8 == 0 or completados_lotes == len(lotes):
                    trans = time.time() - t_inicio
                    vel = traducidos_ronda / max(trans, 0.1)
                    print(
                        f"  Progreso Ronda {ronda}: {completados_lotes}/{len(lotes)} lotes | "
                        f"+{traducidos_ronda:,} traducidos ({vel:.0f} txt/s, {trans:.1f}s)",
                        flush=True,
                    )

        if buffer_db:
            guardar_traducciones_db(buffer_db)
            buffer_db.clear()


def aplicar_traducciones_en_tablas():
    print("[APLICAR 1/6] Cargando diccionario completo desde Supabase en RAM...", flush=True)
    conn = conectar_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT texto_origen, texto_es FROM diccionario_epc_es")
            dic: Dict[str, str] = {r[0]: r[1] for r in cur.fetchall() if r[0] and r[1]}
        print(f"  -> {len(dic):,} entradas cargadas en memoria.", flush=True)

        def tr_simple(raw: Optional[str]) -> str:
            if not raw:
                return ""
            tn = normalizar_origen(raw)
            return dic.get(tn, dic.get(raw.strip(), tn))

        def tr_con_codigo(raw: Optional[str]) -> str:
            if not raw:
                return ""
            base, cod_suf, tag_extra = partir_etiqueta_y_sufijos(raw)
            tn = normalizar_origen(base)
            base_es = dic.get(tn, dic.get(base.strip(), tn))
            return f"{base_es}{cod_suf}{tag_extra}"

        def tr_sub_subgrupo(raw: Optional[str]) -> str:
            if not raw:
                return ""
            partes = [tr_con_codigo(p) for p in raw.split(" > ") if p.strip()]
            return " > ".join(partes)

        # 2) Divisiones en vehiculos_maestro y flota_sidebar_cache
        print("[APLICAR 2/6] Traduciendo divisiones de flota (vehiculos_maestro + flota_sidebar_cache)...", flush=True)
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT COALESCE(division_orig, division) FROM vehiculos_maestro WHERE COALESCE(division_orig, division, '') <> ''")
            divs_raw = [r[0] for r in cur.fetchall()]
            pares_div = []
            for d in divs_raw:
                es = DIVISIONES_ES.get(d.strip(), tr_simple(d))
                pares_div.append((d, es))
            cur.execute("CREATE TEMP TABLE _map_div (orig TEXT PRIMARY KEY, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_div (orig, es) VALUES %s ON CONFLICT DO NOTHING", pares_div)
            cur.execute("""
                UPDATE vehiculos_maestro vm
                SET division = md.es
                FROM _map_div md
                WHERE COALESCE(vm.division_orig, vm.division) = md.orig
                  AND vm.division IS DISTINCT FROM md.es;
            """)
            print(f"  -> vehiculos_maestro actualizadas: {cur.rowcount:,}", flush=True)

            cur.execute("""
                UPDATE flota_sidebar_cache f
                SET division = COALESCE(md.es, 'División General')
                FROM vehiculos_maestro vm
                JOIN _map_div md ON COALESCE(vm.division_orig, vm.division) = md.orig
                WHERE f.vin = vm.vin
                  AND f.division IS DISTINCT FROM md.es;
            """)
            cur.execute("""
                UPDATE flota_sidebar_cache
                SET division = 'División General'
                WHERE division = 'DIVISIÓN GENERAL';
            """)
            # También traducir cualquier division directa en flota_sidebar_cache que coincida con _map_div
            cur.execute("""
                UPDATE flota_sidebar_cache f
                SET division = md.es
                FROM _map_div md
                WHERE f.division = md.orig AND f.division IS DISTINCT FROM md.es;
            """)
        conn.commit()

        # 3) c3d_hojas (5,803 filas)
        print("[APLICAR 3/6] Traduciendo títulos de hojas vectoriales (c3d_hojas)...", flush=True)
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT COALESCE(titulo_en_orig, titulo_en, '') AS t_en,
                                COALESCE(titulo_zh, '') AS t_zh
                FROM c3d_hojas
            """)
            combos_hojas = cur.fetchall()
            mapa_hojas = []
            for t_en, t_zh in combos_hojas:
                fuente = t_en.strip() or t_zh.strip()
                if not fuente:
                    continue
                es = tr_simple(fuente)
                mapa_hojas.append((t_en, t_zh, es))
            cur.execute("CREATE TEMP TABLE _map_hojas (t_en TEXT, t_zh TEXT, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_hojas (t_en, t_zh, es) VALUES %s", mapa_hojas, page_size=1000)
            cur.execute("CREATE INDEX ON _map_hojas (t_en, t_zh);")
            cur.execute("""
                UPDATE c3d_hojas h
                SET titulo_en = mh.es
                FROM _map_hojas mh
                WHERE COALESCE(h.titulo_en_orig, h.titulo_en, '') = mh.t_en
                  AND COALESCE(h.titulo_zh, '') = mh.t_zh
                  AND h.titulo_en IS DISTINCT FROM mh.es;
            """)
            print(f"  -> c3d_hojas actualizadas: {cur.rowcount:,}", flush=True)
        conn.commit()

        # 4) c3d_bom (47,765 filas) y c3d_paquetes.rama
        print("[APLICAR 4/6] Traduciendo despieces BOM (c3d_bom) y sistemas de c3d_paquetes...", flush=True)
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT COALESCE(nombre_en_orig, nombre_en, '') AS n_en,
                                COALESCE(nombre_zh, '') AS n_zh
                FROM c3d_bom
            """)
            combos_bom = cur.fetchall()
            mapa_bom = []
            for n_en, n_zh in combos_bom:
                fuente = n_en.strip() or n_zh.strip()
                if not fuente:
                    continue
                es = tr_simple(fuente)
                mapa_bom.append((n_en, n_zh, es))
            cur.execute("CREATE TEMP TABLE _map_bom (n_en TEXT, n_zh TEXT, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_bom (n_en, n_zh, es) VALUES %s", mapa_bom, page_size=1000)
            cur.execute("CREATE INDEX ON _map_bom (n_en, n_zh);")
            cur.execute("""
                UPDATE c3d_bom b
                SET nombre_en = mb.es
                FROM _map_bom mb
                WHERE COALESCE(b.nombre_en_orig, b.nombre_en, '') = mb.n_en
                  AND COALESCE(b.nombre_zh, '') = mb.n_zh
                  AND b.nombre_en IS DISTINCT FROM mb.es;
            """)
            print(f"  -> c3d_bom actualizadas: {cur.rowcount:,}", flush=True)

            cur.execute("SELECT DISTINCT COALESCE(rama, '') FROM c3d_paquetes WHERE COALESCE(rama, '') <> ''")
            ramas_p = [(r[0], canonizar_rama(r[0])[0]) for r in cur.fetchall()]
            if ramas_p:
                cur.execute("CREATE TEMP TABLE _map_rama_p (orig TEXT PRIMARY KEY, es TEXT) ON COMMIT DROP;")
                execute_values(cur, "INSERT INTO _map_rama_p (orig, es) VALUES %s ON CONFLICT DO NOTHING", ramas_p)
                cur.execute("""
                    UPDATE c3d_paquetes p
                    SET rama = mr.es
                    FROM _map_rama_p mr
                    WHERE p.rama = mr.orig AND p.rama IS DISTINCT FROM mr.es;
                """)
                print(f"  -> c3d_paquetes ramas actualizadas: {cur.rowcount:,}", flush=True)
        conn.commit()

        # 5) catalogo_partes (205,313 filas): rama, subgrupo, sub_subgrupo, nombre_parte
        print("[APLICAR 5/6] Traduciendo árbol completo catalogo_partes (205,313 filas)...", flush=True)
        with conn.cursor() as cur:
            # 5a) rama
            cur.execute("SELECT DISTINCT COALESCE(rama_orig, rama, '') FROM catalogo_partes WHERE COALESCE(rama_orig, rama, '') <> ''")
            pares_r = [(r[0], canonizar_rama(r[0])[0]) for r in cur.fetchall()]
            cur.execute("CREATE TEMP TABLE _map_cp_rama (orig TEXT PRIMARY KEY, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_cp_rama (orig, es) VALUES %s ON CONFLICT DO NOTHING", pares_r)

            # 5b) subgrupo (preservando (CODIGO))
            cur.execute("SELECT DISTINCT COALESCE(subgrupo_orig, subgrupo, '') FROM catalogo_partes WHERE COALESCE(subgrupo_orig, subgrupo, '') <> ''")
            pares_sg = [(r[0], tr_con_codigo(r[0])) for r in cur.fetchall()]
            cur.execute("CREATE TEMP TABLE _map_cp_sub (orig TEXT PRIMARY KEY, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_cp_sub (orig, es) VALUES %s ON CONFLICT DO NOTHING", pares_sg, page_size=1000)

            # 5c) sub_subgrupo (preservando cada (CODIGO) en niveles ' > ')
            cur.execute("SELECT DISTINCT COALESCE(sub_subgrupo_orig, sub_subgrupo, '') FROM catalogo_partes WHERE COALESCE(sub_subgrupo_orig, sub_subgrupo, '') <> ''")
            pares_ssg = [(r[0], tr_sub_subgrupo(r[0])) for r in cur.fetchall()]
            cur.execute("CREATE TEMP TABLE _map_cp_ssub (orig TEXT PRIMARY KEY, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_cp_ssub (orig, es) VALUES %s ON CONFLICT DO NOTHING", pares_ssg, page_size=1000)

            # 5d) nombre_parte
            cur.execute("SELECT DISTINCT COALESCE(nombre_parte_orig, nombre_parte, '') FROM catalogo_partes WHERE COALESCE(nombre_parte_orig, nombre_parte, '') <> ''")
            pares_np = [(r[0], tr_simple(r[0])) for r in cur.fetchall()]
            cur.execute("CREATE TEMP TABLE _map_cp_np (orig TEXT PRIMARY KEY, es TEXT) ON COMMIT DROP;")
            execute_values(cur, "INSERT INTO _map_cp_np (orig, es) VALUES %s ON CONFLICT DO NOTHING", pares_np, page_size=1000)

            cur.execute("""
                CREATE TEMP TABLE _cp_nueva ON COMMIT DROP AS
                SELECT DISTINCT ON (
                    cp.codigo_vehiculo,
                    COALESCE(mr.es, cp.rama),
                    COALESCE(ms.es, cp.subgrupo),
                    COALESCE(mss.es, cp.sub_subgrupo),
                    cp.codigo_parte
                )
                    cp.codigo_vehiculo,
                    COALESCE(mr.es, cp.rama) AS rama,
                    COALESCE(ms.es, cp.subgrupo) AS subgrupo,
                    cp.codigo_subgrupo,
                    cp.codigo_parte,
                    COALESCE(mnp.es, cp.nombre_parte) AS nombre_parte,
                    COALESCE(mss.es, cp.sub_subgrupo) AS sub_subgrupo,
                    COALESCE(cp.rama_orig, cp.rama) AS rama_orig,
                    COALESCE(cp.subgrupo_orig, cp.subgrupo) AS subgrupo_orig,
                    COALESCE(cp.sub_subgrupo_orig, cp.sub_subgrupo) AS sub_subgrupo_orig,
                    COALESCE(cp.nombre_parte_orig, cp.nombre_parte) AS nombre_parte_orig
                FROM catalogo_partes cp
                LEFT JOIN _map_cp_rama mr ON mr.orig = COALESCE(cp.rama_orig, cp.rama, '')
                LEFT JOIN _map_cp_sub ms ON ms.orig = COALESCE(cp.subgrupo_orig, cp.subgrupo, '')
                LEFT JOIN _map_cp_ssub mss ON mss.orig = COALESCE(cp.sub_subgrupo_orig, cp.sub_subgrupo, '')
                LEFT JOIN _map_cp_np mnp ON mnp.orig = COALESCE(cp.nombre_parte_orig, cp.nombre_parte, '');

                TRUNCATE catalogo_partes;

                INSERT INTO catalogo_partes (
                    codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte,
                    nombre_parte, sub_subgrupo, rama_orig, subgrupo_orig, sub_subgrupo_orig, nombre_parte_orig
                )
                SELECT
                    codigo_vehiculo, rama, subgrupo, codigo_subgrupo, codigo_parte,
                    nombre_parte, sub_subgrupo, rama_orig, subgrupo_orig, sub_subgrupo_orig, nombre_parte_orig
                FROM _cp_nueva
                ON CONFLICT DO NOTHING;
            """)
            print(f"  -> catalogo_partes reconstruida limpia en castellano: {cur.rowcount:,} filas", flush=True)
        conn.commit()

        print("[APLICAR 6/6] Ejecutando ANALYZE en tablas actualizadas...", flush=True)
        with conn.cursor() as cur:
            cur.execute("ANALYZE vehiculos_maestro; ANALYZE flota_sidebar_cache; ANALYZE c3d_hojas; ANALYZE c3d_bom; ANALYZE catalogo_partes;")
        conn.commit()
        print("¡Aplicación masiva en base de datos completada!", flush=True)
    finally:
        conn.close()


if __name__ == "__main__":
    if "--preparar" in sys.argv:
        preparar_esquema_y_respaldo()
    elif "--prueba" in sys.argv:
        ejecutar_prueba()
    elif "--traducir" in sys.argv:
        ejecutar_traduccion_masiva()
    elif "--aplicar" in sys.argv:
        aplicar_traducciones_en_tablas()
    else:
        print("Uso: python traducir_epc_castellano.py [--preparar | --prueba | --traducir | --aplicar]")
