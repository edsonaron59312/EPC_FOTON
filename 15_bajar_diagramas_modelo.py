from __future__ import annotations
"""
FOTON EPC - Descarga Rápida: Diagramas + BOM (Solo Subgrupos)
================================================================================
Solo prueba códigos de Subgrupo (los conjuntos que tienen diagramas reales).
Además, descarga el archivo XML de la tabla derecha (Map Number -> Código) 
y lo guarda en la DB.
"""

import asyncio
import json
import sqlite3
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime

import httpx

GLOBALDMS_COOKIES = Path("capturas/cookies.json")
DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
DIAGRAMAS_DIR = Path("resultados_epc/diagramas")
DIAGRAMAS_DIR.mkdir(parents=True, exist_ok=True)

USER_ID = "c4a6ede8-5710-e711-80d5-8b9730a300aa"
DEALER_CODE = "null"
LANG_CODE = "EN"

CONCURRENCIA = 4
REINTENTOS_PUENTE = 3
PAUSA_ENTRE_VINS = 1.5


def crear_esquema(conn: sqlite3.Connection):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS diagramas_hojas (
        codigo_vehiculo TEXT,
        codigo_subgrupo TEXT,
        indice_hoja INTEGER,
        etiqueta_hoja TEXT,
        carpeta_c3d TEXT,
        revision TEXT,
        ruta_svg TEXT,
        ultima_actualizacion TEXT,
        PRIMARY KEY (codigo_vehiculo, codigo_subgrupo, indice_hoja)
    );
    
    CREATE TABLE IF NOT EXISTS diagramas_bom (
        codigo_vehiculo TEXT,
        codigo_subgrupo TEXT,
        map_number INTEGER,
        codigo_parte TEXT,
        nombre_parte TEXT,
        PRIMARY KEY (codigo_vehiculo, codigo_subgrupo, map_number)
    );
    CREATE INDEX IF NOT EXISTS idx_diagramas_bom_modelo ON diagramas_bom(codigo_vehiculo, codigo_subgrupo);
    """)
    conn.commit()


def leer_cookies_globaldms() -> dict:
    if not GLOBALDMS_COOKIES.exists():
        print(f"[ERROR] No se encontró {GLOBALDMS_COOKIES}. Corre 01_capturar_token.py primero.")
        sys.exit(1)
    with open(GLOBALDMS_COOKIES, encoding="utf-8") as f:
        raw = json.load(f)
    return {c["name"]: c["value"] for c in raw}


def _sesion_vencida(r: httpx.Response) -> bool:
    if r.status_code in (301, 302, 303, 307, 308):
        return True
    if "Login.aspx" in str(r.headers.get("location", "")):
        return True
    return False


async def resolver_marca(globaldms: httpx.AsyncClient, vin: str) -> dict | None:
    payload = {"EntityName": "foton_vehicle", "Columns": "MaterialNoId,VIN,Brand,WholeVehicleCode", "FilterColumns": "MaterialNoId", "SearchContent": vin, "ItemsPerPage": 15, "BizScopeId": None}
    r = await globaldms.post("/api/PartsDemandPic/PartsDemandVINSearch", json=payload)
    if _sesion_vencida(r):
        print("\n[ERROR] Sesión de globaldms vencida. Corre: python 01_capturar_token.py\n")
        sys.exit(1)
    r.raise_for_status()
    data = r.json()
    items = ((data.get("Data") or {}).get("SelectionData") or {}).get("CurrentPageData") or []
    return items[0] if items else None


async def abrir_puente_epc(epc: httpx.AsyncClient, vin: str, brand: str) -> bool:
    params = {"userName": "aaa", "userPassword": "1111", "item_id": "", "LANG_CODE": LANG_CODE, "DEALER_CODE": DEALER_CODE, "BILLTYPE": "ORDER", "USER_ID": USER_ID, "type": "Vin", "vin": vin, "brand": brand}
    for intento in range(1, REINTENTOS_PUENTE + 1):
        try:
            await epc.get("/OTDOverseasServlet", params=params)
            ts = str(int(datetime.now().timestamp() * 1000))
            await epc.post("/VinQueryServlet.do", data={"vin": vin, "type": "VinQuery", "timestamp": ts})
            return True
        except (httpx.TransportError, httpx.TimeoutException):
            await asyncio.sleep(3 * intento)
    return False


# --- SOLO SUBGRUPOS (Optimización) ---
def subgrupos_del_modelo(conn: sqlite3.Connection, codigo_vehiculo: str) -> list[dict]:
    filas = conn.execute("""
        SELECT DISTINCT rama, subgrupo, codigo_subgrupo
        FROM catalogo_partes
        WHERE codigo_vehiculo = ?
        AND codigo_subgrupo != ''
    """, (codigo_vehiculo,)).fetchall()
    
    return [{"rama": r[0], "subgrupo": r[1], "codigo": r[2]} for r in filas]


async def cargar_datos_hoja(epc: httpx.AsyncClient, part_id: str, rama: str) -> list[dict]:
    ts = str(int(datetime.now().timestamp() * 1000))
    try:
        r = await epc.post("/VinQueryServlet.do", params={"type": "LoadPartRev", "PartId": part_id, "GroupCode": rama, "timestamp": ts})
        datos = r.json()
        return datos if isinstance(datos, list) else []
    except Exception:
        return []


async def descargar_bom_xml(epc, carpeta_c3d, codigo_id):
    # La ruta típica en Foton para el BOM es: C3D_{codigo_id}_T_A/{codigo_id}.xml o interactivity.xml
    rutas_bom = [
        f"/epctemp/{carpeta_c3d}/C3D_{codigo_id}_T_A/{codigo_id}.xml",
        f"/epctemp/{carpeta_c3d}/C3D_{codigo_id}_T_A/interactivity.xml"
    ]
    
    for url_bom in rutas_bom:
        try:
            r = await epc.get(url_bom)
            if r.status_code == 200 and len(r.content) > 50:
                return r.text
        except Exception:
            pass
    return None


def ya_tiene_hoja(conn: sqlite3.Connection, codigo_vehiculo: str, codigo_id: str, archivo_local: Path) -> bool:
    db_existe = conn.execute(
        "SELECT 1 FROM diagramas_hojas WHERE codigo_vehiculo=? AND codigo_subgrupo=? LIMIT 1",
        (codigo_vehiculo, codigo_id)
    ).fetchone() is not None
    return db_existe and archivo_local.exists()


async def procesar_subgrupo(epc, conn, sem, codigo_vehiculo, item, sub_diagramas, force):
    async with sem:
        codigo_id = item["codigo"]
        rama = item["rama"]
        subgrupo = item["subgrupo"]

        archivo_ejemplo = sub_diagramas / f"{codigo_id}__0.svg"
        if not force and ya_tiene_hoja(conn, codigo_vehiculo, codigo_id, archivo_ejemplo):
            return "ya_descargado"

        hojas = await cargar_datos_hoja(epc, codigo_id, rama)
        if not hojas:
            return "sin_diagrama"

        ok_count = 0
        for i, hoja in enumerate(hojas):
            carpeta = hoja.get("field3", "")
            if not carpeta: continue
            try:
                r_svg = await epc.get(f"/epctemp/{carpeta}/{codigo_id}.svg")
                if r_svg.status_code == 200 and len(r_svg.content) > 100:
                    ruta_local = sub_diagramas / f"{codigo_id}__{i}.svg"
                    ruta_local.write_bytes(r_svg.content)
                    ts = datetime.now().isoformat(timespec="seconds")
                    conn.execute("INSERT OR REPLACE INTO diagramas_hojas VALUES (?,?,?,?,?,?,?,?)", 
                                 (codigo_vehiculo, codigo_id, i, hoja.get("field1", f"hoja_{i}"), carpeta, hoja.get("field2", ""), str(ruta_local), ts))
                    
                    # --- Descargar y parsear el XML del BOM ---
                    contenido_xml = await descargar_bom_xml(epc, carpeta, codigo_id)
                    if contenido_xml:
                        try:
                            root = ET.fromstring(contenido_xml)
                            for part in root.findall(".//Part"):
                                map_num = part.get("id") or part.get("num")
                                codigo_parte = part.get("partNumber") or part.get("partno")
                                nombre_parte = part.get("name") or part.get("description")
                                if map_num and codigo_parte:
                                    conn.execute("""
                                        INSERT OR REPLACE INTO diagramas_bom 
                                        (codigo_vehiculo, codigo_subgrupo, map_number, codigo_parte, nombre_parte)
                                        VALUES (?, ?, ?, ?, ?)
                                    """, (codigo_vehiculo, codigo_id, int(map_num), codigo_parte, nombre_parte))
                        except ET.ParseError:
                            pass 

                    ok_count += 1
            except Exception:
                pass
        return f"{ok_count}/{len(hojas)}" if ok_count else "sin_diagrama"


async def procesar_vin(globaldms, epc, conn, vin: str, force: bool):
    info = await resolver_marca(globaldms, vin)
    if not info:
        print(f"[ERROR] {vin} no encontrado en globaldms. Saltando al siguiente...\n")
        return

    brand = info.get("Brand", "")
    codigo_vehiculo = info.get("WholeVehicleCode", "")
    print(f"  Marca: {brand}  |  Código Vehículo: {codigo_vehiculo}")

    if not await abrir_puente_epc(epc, vin, brand):
        print(f"[ERROR] {vin}: no se pudo abrir el puente EPC, se salta este VIN.\n")
        return

    sub_diagramas = DIAGRAMAS_DIR / codigo_vehiculo.replace("/", "_")
    sub_diagramas.mkdir(parents=True, exist_ok=True)
    
    sem = asyncio.Semaphore(CONCURRENCIA)

    items = subgrupos_del_modelo(conn, codigo_vehiculo)
    print(f"  {len(items)} subgrupos únicos a procesar...")
    
    resultados_hojas = await asyncio.gather(*[
        procesar_subgrupo(epc, conn, sem, codigo_vehiculo, item, sub_diagramas, force) for item in items
    ])
    
    conteo_hojas = {}
    for r in resultados_hojas:
        conteo_hojas[r] = conteo_hojas.get(r, 0) + 1

    n_bom = conn.execute("SELECT COUNT(*) FROM diagramas_bom WHERE codigo_vehiculo=?", (codigo_vehiculo,)).fetchone()[0]

    print(f"\n[OK] Terminado para modelo {codigo_vehiculo} (VIN: {vin}):")
    print(f"  Diagramas (SVG): {conteo_hojas}")
    print(f"  Relaciones BOM guardadas (Número -> Código): {n_bom}\n")


async def main():
    import argparse
    parser = argparse.ArgumentParser(description="Descarga de diagramas y BOM Foton EPC")
    parser.add_argument("vins", help="VIN o VINs separados por coma")
    parser.add_argument("--force", action="store_true", help="Ignorar la caché y forzar la redescarga de todos los diagramas")
    args = parser.parse_args()

    lista_vins = [v.strip().upper() for v in args.vins.split(',') if v.strip()]
    cookies = leer_cookies_globaldms()
    conn = sqlite3.connect(DB_PATH)
    crear_esquema(conn)

    globaldms = httpx.AsyncClient(base_url="https://globaldms.foton.com.cn", cookies=cookies, timeout=20.0, verify=False)
    epc = httpx.AsyncClient(base_url="https://epc.foton.com.cn", timeout=30.0, verify=False, follow_redirects=True)

    for i, vin in enumerate(lista_vins):
        print(f"\n========================================================")
        print(f" Procesando VIN: {vin}  ({i+1}/{len(lista_vins)})")
        print(f"========================================================")
        await procesar_vin(globaldms, epc, conn, vin, args.force)
        if i < len(lista_vins) - 1: await asyncio.sleep(PAUSA_ENTRE_VINS)

    await globaldms.aclose(); await epc.aclose(); conn.close()
    print(f"\n{'='*60}")
    print(f"Corrida completa: {len(lista_vins)} VIN procesados.")

if __name__ == "__main__":
    if sys.version_info[0] == 3 and sys.version_info[1] >= 8 and sys.platform.startswith('win'):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())