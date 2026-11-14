from __future__ import annotations
"""
FOTON EPC - Hojas (dropdown) + BOM COMPLETO desde el paquete C3D
================================================================================
HALLAZGO (capturas del 11/10): al abrir un grupo del árbol (ej. Transmission(171))
el EPC hace:

  1. POST /VinQueryServlet.do?type=LoadPartRev&PartId=171&GroupCode=Four assembly
        -> [{"field1": titulo, "field2": "A", "field3": "C3D_C010324P002_171_0002E1445_A"}]
  2. GET  /epctemp/{carpeta}/{carpeta sin _rev}.interactivity.xml
        -> UN solo XML con las N hojas del dropdown (<views>), los SVG de cada
           hoja (<media src="Untitled-00NN.svg">) y TODA la tabla de piezas
           (<dplist>/<parts>: código, nombre, nivel, cantidad, globo).
  3. GET  /epctemp/{carpeta}/Untitled.svg, Untitled-0001.svg ...   (una por hoja)
  4. POST /CommonLOVServlet.do?LOVType=TRANSLATEC3D  (body = lista JSON de textos
        chinos -> {"data": {chino: inglés}})

En el caso de prueba (Transmission 171) el XML trae 153 códigos de pieza únicos
y el árbol solo 12: ~150 piezas NUNCA aparecían en el scraper del árbol.

Tablas nuevas en la misma SQLite:
  c3d_paquetes (modelo, carpeta, rev, n_hojas, n_items, xml, modelo3d)
  c3d_hojas    (modelo, carpeta, view_id, indice, titulo_zh, titulo_en, svg, ruta_svg)
  c3d_bom      (modelo, carpeta, seq, vistas, globo, codigo_parte, nombre_zh,
                nombre_en, nivel, cantidad, rev)

USO:
  python 24_bajar_hojas_bom.py LVBV4JBB2SY002497
  python 24_bajar_hojas_bom.py @resultados_epc/vins_representativos_todos.txt
  python 24_bajar_hojas_bom.py LVAV2MBB2PC003021 --force      # re-baja TODOS los paquetes ya guardados (corrige SVG/3D)
  python 24_bajar_hojas_bom.py LVAV2MBB2PC003021 --reparar    # re-baja solo los paquetes con hojas sin dibujo
  python 24_bajar_hojas_bom.py LVBV4JBB2SY002497 --profundo   # prueba también cada código de pieza
  python 24_bajar_hojas_bom.py --xml ruta/al.interactivity.xml   # solo prueba el parser, sin red
"""

import argparse
import asyncio
import json
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx

GLOBALDMS_COOKIES = Path("capturas/cookies.json")
DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
C3D_DIR = Path("resultados_epc/c3d")

USER_ID = "c4a6ede8-5710-e711-80d5-8b9730a300aa"
DEALER_CODE = "null"
LANG_CODE = "EN"
CONCURRENCIA = 4
PAUSA_ENTRE_VINS = 1.5
LOTE_TRADUCCION = 250


# ----------------------------------------------------------------------------
# PARSER (probado offline contra el XML real)
# ----------------------------------------------------------------------------
def _valores(md) -> dict:
    return {v.get("name"): (v.text or "").strip() for v in md.findall("value")} if md is not None else {}


def parsear_interactivity(contenido: bytes) -> dict:
    root = ET.fromstring(contenido)
    fig = root.find("figure")

    partes = {}
    for p in root.iter("part"):
        partes[p.get("id")] = _valores(p.find("metadata"))

    medias = {m.get("id"): {"src": m.get("src") or "", "tipo": (m.get("type") or "").lower()}
              for m in fig.findall("media")}
    wrl = next((m["src"] for m in medias.values() if "vrml" in m["tipo"] and m["src"]), "")

    items, orden = {}, []
    for it in fig.find("dplist"):
        md = _valores(it.find("metadata"))
        nombre = ""
        for v in it.iter("value"):
            if v.get("name") == "desc":
                nombre = (v.text or "").strip()
        globo = next((((c.text or "").strip()) for c in it.iter("callout")), "")
        pm = partes.get(it.get("refPart"), {})
        items[it.get("id")] = {
            "seq": int(md.get("$SEQ#") or len(orden)),
            "globo": globo,
            "codigo_parte": pm.get("PARTNUMBER", ""),
            "nombre_zh": nombre or pm.get("Description", ""),
            "nivel": md.get("Indent", ""),
            "cantidad": md.get("Quantity", ""),
            "rev": md.get("rev", ""),
            "vistas": [],
        }
        orden.append(it.get("id"))

    hojas = []
    for i, v in enumerate(fig.find("views")):
        view_id = v.get("id", f"view_{i}")
        svg = ""
        for r in v.findall("refmedia"):
            m = medias.get(r.get("ref"))
            if not m or not m["src"] or "vrml" in m["tipo"]:
                continue  # el .wrl es el modelo 3D, no el dibujo
            svg = m["src"]
            if svg.lower().endswith(".cgm"):  # el navegador pide el .svg homónimo
                svg = svg[:-4] + ".svg"
            break
        refs = [r.get("ref") for r in v.findall("refItem")]
        for r in refs:
            if r in items:
                items[r]["vistas"].append(view_id)
        hojas.append({"view_id": view_id, "indice": i, "titulo_zh": (v.findtext("description") or "").strip(),
                      "svg": svg, "n_items": len(refs)})

    bom = [items[i] for i in orden]
    for b in bom:
        b["vistas"] = ",".join(b["vistas"])
    return {"hojas": hojas, "bom": bom, "wrl": wrl}


# ----------------------------------------------------------------------------
# BD
# ----------------------------------------------------------------------------
def crear_esquema(conn: sqlite3.Connection):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS c3d_paquetes (
        codigo_vehiculo TEXT, carpeta TEXT, rev TEXT, part_id TEXT, rama TEXT,
        n_hojas INTEGER, n_items INTEGER, xml TEXT, modelo3d TEXT DEFAULT '', ultima_actualizacion TEXT,
        PRIMARY KEY (codigo_vehiculo, carpeta)
    );
    CREATE TABLE IF NOT EXISTS c3d_hojas (
        codigo_vehiculo TEXT, carpeta TEXT, view_id TEXT, indice INTEGER,
        titulo_zh TEXT, titulo_en TEXT, svg TEXT, ruta_svg TEXT,
        PRIMARY KEY (codigo_vehiculo, carpeta, view_id)
    );
    CREATE TABLE IF NOT EXISTS c3d_bom (
        codigo_vehiculo TEXT, carpeta TEXT, seq INTEGER, vistas TEXT, globo TEXT,
        codigo_parte TEXT, nombre_zh TEXT, nombre_en TEXT, nivel TEXT, cantidad TEXT, rev TEXT,
        PRIMARY KEY (codigo_vehiculo, carpeta, seq)
    );
    CREATE INDEX IF NOT EXISTS idx_c3d_bom_parte ON c3d_bom(codigo_parte);
    CREATE INDEX IF NOT EXISTS idx_c3d_bom_modelo ON c3d_bom(codigo_vehiculo, carpeta);
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(c3d_paquetes)").fetchall()]
    if "modelo3d" not in cols:
        conn.execute("ALTER TABLE c3d_paquetes ADD COLUMN modelo3d TEXT DEFAULT ''")
    conn.commit()


def abrir_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    for intento in range(1, 6):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=30000")
            break
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() or intento == 5:
                raise
            print(f"  [aviso] DB bloqueada, reintento {intento}/5 (cierra el visor u otros scripts)")
            time.sleep(2)
    crear_esquema(conn)
    return conn


# ----------------------------------------------------------------------------
# RED
# ----------------------------------------------------------------------------
class SesionVencidaError(Exception):
    pass


def leer_cookies() -> dict:
    if not GLOBALDMS_COOKIES.exists():
        sys.exit(f"[ERROR] No existe {GLOBALDMS_COOKIES}. Corre 01_capturar_token.py")
    raw = json.loads(GLOBALDMS_COOKIES.read_text(encoding="utf-8"))
    return {c["name"]: c["value"] for c in raw}


def ts() -> str:
    return str(int(datetime.now().timestamp() * 1000))


async def resolver_marca(g: httpx.AsyncClient, vin: str) -> dict | None:
    payload = {"EntityName": "foton_vehicle", "Columns": "MaterialNoId,VIN,Brand,WholeVehicleCode",
               "FilterColumns": "MaterialNoId", "SearchContent": vin, "ItemsPerPage": 15, "BizScopeId": None}
    r = await g.post("/api/PartsDemandPic/PartsDemandVINSearch", json=payload)
    if r.status_code in (301, 302, 303, 307, 308) or "Login.aspx" in r.text[:2000]:
        raise SesionVencidaError("Sesión globaldms vencida. Corre 01_capturar_token.py")
    r.raise_for_status()
    items = ((r.json().get("Data") or {}).get("SelectionData") or {}).get("CurrentPageData") or []
    return items[0] if items else None


async def abrir_puente(epc: httpx.AsyncClient, vin: str, brand: str) -> bool:
    params = {"userName": "aaa", "userPassword": "1111", "item_id": "", "LANG_CODE": LANG_CODE,
              "DEALER_CODE": DEALER_CODE, "BILLTYPE": "ORDER", "USER_ID": USER_ID,
              "type": "Vin", "vin": vin, "brand": brand}
    for intento in range(1, 4):
        try:
            await epc.get("/OTDOverseasServlet", params=params)
            await epc.post("/VinQueryServlet.do", data={"vin": vin, "type": "VinQuery", "timestamp": ts()})
            return True
        except (httpx.TransportError, httpx.TimeoutException):
            await asyncio.sleep(3 * intento)
    return False


def objetivos_del_modelo(conn, codigo_vehiculo: str, profundo: bool) -> list[tuple[str, str]]:
    """(PartId, GroupCode=rama). Por defecto solo subgrupos; --profundo agrega cada código de pieza."""
    filas = conn.execute("""SELECT DISTINCT codigo_subgrupo, rama FROM catalogo_partes
                            WHERE codigo_vehiculo=? AND codigo_subgrupo!=''""", (codigo_vehiculo,)).fetchall()
    res = [(r[0], r[1]) for r in filas]
    if profundo:
        filas = conn.execute("""SELECT DISTINCT codigo_parte, rama FROM catalogo_partes
                                WHERE codigo_vehiculo=? AND codigo_parte!=''""", (codigo_vehiculo,)).fetchall()
        res += [(r[0], r[1]) for r in filas]
    return list(dict.fromkeys(res))


async def load_part_rev(epc, sem, part_id: str, rama: str) -> list[dict]:
    async with sem:
        for intento in range(1, 4):
            try:
                r = await epc.post("/VinQueryServlet.do",
                                   params={"type": "LoadPartRev", "PartId": part_id, "GroupCode": rama, "timestamp": ts()},
                                   data={"page": "1", "rows": "10"})
                datos = r.json()
                return [h for h in datos if isinstance(h, dict) and h.get("field3")] if isinstance(datos, list) else []
            except (httpx.TransportError, httpx.TimeoutException):
                await asyncio.sleep(2 * intento)
            except Exception:
                return []
    return []


async def traducir(epc, textos: set[str]) -> dict[str, str]:
    cache: dict[str, str] = {}
    lista = sorted(t for t in textos if t)
    for i in range(0, len(lista), LOTE_TRADUCCION):
        lote = lista[i:i + LOTE_TRADUCCION]
        try:
            r = await epc.post("/CommonLOVServlet.do", params={"LOVType": "TRANSLATEC3D"},
                               content=json.dumps(lote, ensure_ascii=False).encode("utf-8"),
                               headers={"Content-Type": "application/json;charset=UTF-8"})
            cache.update((r.json().get("data") or {}))
        except Exception as e:
            print(f"      [aviso] traducción falló en lote {i // LOTE_TRADUCCION + 1}: {type(e).__name__}")
    return cache


async def procesar_paquete(epc, conn, sem, codigo_vehiculo, hoja_rev: dict, part_id: str, rama: str, force: bool) -> str:
    carpeta, rev = hoja_rev["field3"], hoja_rev.get("field2", "")
    if not force and conn.execute("SELECT 1 FROM c3d_paquetes WHERE codigo_vehiculo=? AND carpeta=?",
                                  (codigo_vehiculo, carpeta)).fetchone():
        return "ya_estaba"

    base = carpeta[:-(len(rev) + 1)] if rev and carpeta.endswith("_" + rev) else carpeta
    destino = C3D_DIR / carpeta
    destino.mkdir(parents=True, exist_ok=True)
    # nombres posibles del XML (el principal funcionó en 70/82 paquetes)
    sin_ultimo = carpeta.rsplit("_", 1)[0]
    candidatos = list(dict.fromkeys([
        f"{base}.interactivity.xml", f"{carpeta}.interactivity.xml",
        f"{sin_ultimo}.interactivity.xml", "interactivity.xml",
        f"{base}.xml", f"{sin_ultimo}.xml",
    ]))
    r, nombre_ok = None, ""
    async with sem:
        for nombre in candidatos:
            try:
                r = await epc.get(f"/epctemp/{carpeta}/{nombre}")
            except Exception:
                continue
            if r.status_code == 200 and len(r.content) >= 200:
                nombre_ok = nombre
                break
    if not nombre_ok:
        estado = f"xml_{r.status_code if r is not None else 'sin_respuesta'}"
        # Sin XML: se intentan los dibujos {part_id}_{n}.svg (así se vio en la captura) y {part_id}.svg
        hojas_fb = []
        async with sem:
            for n in range(1, 13):
                nombre_svg = f"{part_id}_{n}.svg"
                try:
                    rs = await epc.get(f"/epctemp/{carpeta}/{nombre_svg}")
                except Exception:
                    break
                if rs.status_code != 200 or len(rs.content) <= 100:
                    break
                (destino / nombre_svg).write_bytes(rs.content)
                hojas_fb.append((n - 1, nombre_svg, str(destino / nombre_svg)))
            if not hojas_fb:
                try:
                    rs = await epc.get(f"/epctemp/{carpeta}/{part_id}.svg")
                    if rs.status_code == 200 and len(rs.content) > 100:
                        (destino / f"{part_id}.svg").write_bytes(rs.content)
                        hojas_fb.append((0, f"{part_id}.svg", str(destino / f"{part_id}.svg")))
                except Exception:
                    pass
        if hojas_fb:
            titulo = hoja_rev.get("field1", "") or part_id
            ahora = datetime.now().isoformat(timespec="seconds")
            conn.execute("INSERT OR REPLACE INTO c3d_paquetes (codigo_vehiculo, carpeta, rev, part_id, rama, n_hojas, n_items, xml, modelo3d, ultima_actualizacion) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (codigo_vehiculo, carpeta, rev, part_id, rama, len(hojas_fb), 0, "", "", ahora))
            conn.executemany("INSERT OR REPLACE INTO c3d_hojas VALUES (?,?,?,?,?,?,?,?)",
                             [(codigo_vehiculo, carpeta, f"svg_{i}", i, titulo, titulo, nom, ruta) for i, nom, ruta in hojas_fb])
            conn.commit()
            return f"ok_solo_svg:{carpeta}"
        return f"{estado}:{carpeta}|{part_id}|{rama}"
    ruta_xml = destino / nombre_ok
    ruta_xml.write_bytes(r.content)
    try:
        datos = parsear_interactivity(r.content)
    except ET.ParseError:
        return "xml_invalido"

    textos = {h["titulo_zh"] for h in datos["hojas"]} | {b["nombre_zh"] for b in datos["bom"]}
    tr = await traducir(epc, textos)

    # SVG por hoja
    for h in datos["hojas"]:
        h["ruta_svg"] = ""
        if not h["svg"]:
            continue
        async with sem:
            try:
                rs = await epc.get(f"/epctemp/{carpeta}/{h['svg']}")
                if rs.status_code == 200 and len(rs.content) > 100:
                    ruta = destino / h["svg"]
                    ruta.write_bytes(rs.content)
                    h["ruta_svg"] = str(ruta)
            except Exception:
                pass

    # Modelo 3D (VRML) si el XML lo declara: se intenta bajar por la misma carpeta
    ruta_wrl = ""
    if datos.get("wrl"):
        async with sem:
            try:
                rw = await epc.get(f"/epctemp/{carpeta}/{datos['wrl']}")
                if rw.status_code == 200 and len(rw.content) > 100:
                    (destino / datos["wrl"]).write_bytes(rw.content)
                    ruta_wrl = str(destino / datos["wrl"])
            except Exception:
                pass

    ahora = datetime.now().isoformat(timespec="seconds")
    conn.execute("INSERT OR REPLACE INTO c3d_paquetes (codigo_vehiculo, carpeta, rev, part_id, rama, n_hojas, n_items, xml, modelo3d, ultima_actualizacion) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (codigo_vehiculo, carpeta, rev, part_id, rama, len(datos["hojas"]), len(datos["bom"]), str(ruta_xml), ruta_wrl, ahora))
    conn.executemany("INSERT OR REPLACE INTO c3d_hojas VALUES (?,?,?,?,?,?,?,?)",
                     [(codigo_vehiculo, carpeta, h["view_id"], h["indice"], h["titulo_zh"],
                       tr.get(h["titulo_zh"], h["titulo_zh"]), h["svg"], h["ruta_svg"]) for h in datos["hojas"]])
    conn.executemany("INSERT OR REPLACE INTO c3d_bom VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     [(codigo_vehiculo, carpeta, b["seq"], b["vistas"], b["globo"], b["codigo_parte"], b["nombre_zh"],
                       tr.get(b["nombre_zh"], b["nombre_zh"]), b["nivel"], b["cantidad"], b["rev"]) for b in datos["bom"]])
    conn.commit()
    n_svg = sum(1 for h in datos["hojas"] if h["ruta_svg"])
    return f"ok:{len(datos['hojas'])}hojas/{n_svg}svg/{len(datos['bom'])}items" + ("/3d" if ruta_wrl else "")


async def procesar_vin(g, epc, conn, vin: str, profundo: bool, force: bool, reparar: bool = False):
    info = await resolver_marca(g, vin)
    if not info:
        print(f"[ERROR] {vin} no encontrado en globaldms.\n")
        return
    brand, codigo_vehiculo = info.get("Brand", ""), info.get("WholeVehicleCode", "")
    print(f"  Marca: {brand}  |  Código Vehículo: {codigo_vehiculo}")
    if not await abrir_puente(epc, vin, brand):
        print(f"[ERROR] {vin}: no se pudo abrir el puente EPC.\n")
        return

    objetivos = objetivos_del_modelo(conn, codigo_vehiculo, profundo)
    print(f"  {len(objetivos)} códigos a consultar con LoadPartRev...")
    if not objetivos:
        print("  [AVISO] catalogo_partes vacío para este modelo (¿corriste 08_construir_data_maestra.py?)\n")
        return

    sem = asyncio.Semaphore(CONCURRENCIA)
    respuestas = await asyncio.gather(*[load_part_rev(epc, sem, pid, rama) for pid, rama in objetivos])

    paquetes: dict[str, tuple[dict, str, str]] = {}
    for (pid, rama), hojas in zip(objetivos, respuestas):
        for h in hojas:
            paquetes.setdefault(h["field3"], (h, pid, rama))
    print(f"  {sum(1 for r in respuestas if r)} códigos con diagrama -> {len(paquetes)} paquetes C3D únicos")

    a_reparar: set[str] = set()
    if reparar:  # paquetes ya guardados que tienen alguna hoja sin dibujo: se rehacen solo esos
        a_reparar = {r[0] for r in conn.execute(
            "SELECT DISTINCT carpeta FROM c3d_hojas WHERE codigo_vehiculo=? AND (ruta_svg IS NULL OR ruta_svg='')",
            (codigo_vehiculo,)).fetchall()}
        print(f"  --reparar: {len(a_reparar)} paquete(s) con hojas sin dibujo se vuelven a bajar")
    resultados = await asyncio.gather(*[
        procesar_paquete(epc, conn, sem, codigo_vehiculo, h, pid, rama, force or (h['field3'] in a_reparar))
        for h, pid, rama in paquetes.values()
    ])
    conteo: dict[str, int] = defaultdict(int)
    fallos = []
    for r in resultados:
        conteo[r.split(":")[0]] += 1
        if r.startswith(("xml_", "error_", "xml_invalido")):
            fallos.append(r)
    if fallos:
        ruta_fallos = DB_PATH.parent / "c3d_fallos.txt"
        with open(ruta_fallos, "a", encoding="utf-8") as f:
            for r in fallos:
                f.write(f"{codigo_vehiculo}\t{r}\n")
        print(f"  [AVISO] {len(fallos)} paquete(s) sin XML. Detalle en {ruta_fallos}. Ejemplos:")
        for r in fallos[:5]:
            print(f"     {r}")

    n_cod = conn.execute("SELECT COUNT(DISTINCT codigo_parte) FROM c3d_bom WHERE codigo_vehiculo=?", (codigo_vehiculo,)).fetchone()[0]
    n_arb = conn.execute("SELECT COUNT(DISTINCT codigo_parte) FROM catalogo_partes WHERE codigo_vehiculo=? AND codigo_parte!=''",
                         (codigo_vehiculo,)).fetchone()[0]
    nuevos = conn.execute("""SELECT COUNT(DISTINCT b.codigo_parte) FROM c3d_bom b
                             WHERE b.codigo_vehiculo=? AND b.codigo_parte!='' AND b.codigo_parte NOT IN
                             (SELECT codigo_parte FROM catalogo_partes WHERE codigo_vehiculo=?)""",
                          (codigo_vehiculo, codigo_vehiculo)).fetchone()[0]
    print(f"\n[OK] {codigo_vehiculo} (VIN {vin}): {dict(conteo)}")
    print(f"  Códigos en BOM de hojas: {n_cod}  |  en el árbol: {n_arb}  |  SOLO en las hojas (antes invisibles): {nuevos}\n")


def parsear_vins(args: list[str]) -> list[str]:
    if len(args) == 1 and args[0].startswith("@"):
        p = Path(args[0][1:])
        if not p.exists():
            print(f"[ERROR] No se encontró {p}")
            return []
        args = [p.read_text(encoding="utf-8")]
    return [v.strip().upper() for v in " ".join(args).replace(",", " ").split() if v.strip()]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vins", nargs="*", help="VIN(s) separados por coma/espacio o @archivo.txt")
    ap.add_argument("--profundo", action="store_true", help="probar también cada código de pieza, no solo subgrupos")
    ap.add_argument("--force", action="store_true", help="re-descargar TODOS los paquetes ya guardados")
    ap.add_argument("--reparar", action="store_true", help="re-descargar solo los paquetes que tienen hojas sin dibujo")
    ap.add_argument("--xml", help="solo probar el parser con un interactivity.xml local (sin red)")
    args = ap.parse_args()

    if args.xml:
        d = parsear_interactivity(Path(args.xml).read_bytes())
        print(f"{len(d['hojas'])} hojas | {len(d['bom'])} filas BOM | {len({b['codigo_parte'] for b in d['bom']})} códigos únicos")
        for h in d["hojas"]:
            print(f"  {h['view_id']:8} {h['svg']:18} {h['n_items']:3} items  {h['titulo_zh']}")
        for b in d["bom"][:8]:
            print("  ", b)
        return

    vins = parsear_vins(args.vins)
    if not vins:
        sys.exit("Uso: python 24_bajar_hojas_bom.py <VIN,...> | @archivo.txt | --xml archivo")
    if not DB_PATH.exists():
        sys.exit(f"[ERROR] No existe {DB_PATH}. Corre 08_construir_data_maestra.py")

    conn = abrir_db()
    g = httpx.AsyncClient(base_url="https://globaldms.foton.com.cn", cookies=leer_cookies(), timeout=20.0, verify=False,
                          headers={"Content-Type": "application/json;charset=UTF-8", "X-Requested-With": "XMLHttpRequest",
                                   "Referer": "https://globaldms.foton.com.cn/Home.aspx"})
    epc = httpx.AsyncClient(base_url="https://epc.foton.com.cn", timeout=40.0, verify=False, follow_redirects=True,
                            headers={"Referer": "https://globaldms.foton.com.cn/"})
    for i, vin in enumerate(vins, 1):
        print(f"\n{'=' * 56}\n VIN: {vin}  ({i}/{len(vins)})\n{'=' * 56}")
        try:
            await procesar_vin(g, epc, conn, vin, args.profundo, args.force, args.reparar)
        except SesionVencidaError as e:
            print(f"\n[ERROR] {e}\n  Quedan {len(vins) - i + 1} VIN. Refresca cookies y vuelve a correr: lo ya guardado se salta solo.")
            break
        except Exception as e:
            print(f"[ERROR] {vin}: {type(e).__name__}: {e}\n")
        if i < len(vins):
            await asyncio.sleep(PAUSA_ENTRE_VINS)
    await g.aclose()
    await epc.aclose()
    conn.close()


if __name__ == "__main__":
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())