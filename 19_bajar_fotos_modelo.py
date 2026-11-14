from __future__ import annotations
"""
FOTON EPC - Descarga de fotos de piezas, ensambles y subgrupos
================================================================================
HALLAZGO (captura del 11/10, "Parts photo view" de P153100000037):

  1. GET /ImageViewerServlet.do?item_id={codigo}
        -> HTML con la LISTA REAL de fotos de ese código, p. ej.
           ../photo/P153100000037$FP153100000037A1886_1.jpg
           ../photo/P153100000037$FP153100000037A0783_1.jpg
  2. GET /photo/{nombre_de_archivo}

Los nombres NO siempre son {codigo}_{n}.jpg: los ensambles/variantes llevan un
sufijo '$F...A####'. Por eso antes casi todos daban 'sin_foto'. Ahora se consulta
primero el visor; solo si el visor falla se usa el método viejo {codigo}_{n}.jpg.

Códigos que prueba: hojas del árbol, subgrupos, contenedores (código recuperado
del nombre, ej. 'Front Bumper Assembly(P153100000037)') y piezas de c3d_bom.

USO:
  python 19_bajar_fotos_modelo.py <VIN_1,VIN_2,...>
  python 19_bajar_fotos_modelo.py @resultados_epc/vins_representativos_todos.txt
  python 19_bajar_fotos_modelo.py <VIN> --force     # reintenta también los códigos con fotos ya guardadas
"""

import asyncio
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from datetime import datetime

import httpx

GLOBALDMS_COOKIES = Path("capturas/cookies.json")
DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
FOTOS_PARTES_DIR = Path("resultados_epc/fotos_partes")
FOTOS_PARTES_DIR.mkdir(parents=True, exist_ok=True)

USER_ID = "c4a6ede8-5710-e711-80d5-8b9730a300aa"
DEALER_CODE = "null"
LANG_CODE = "EN"

CONCURRENCIA = 6
REINTENTOS_PUENTE = 3
PAUSA_ENTRE_VINS = 1.5
MAX_FOTOS_POR_PIEZA = 6  # tope de seguridad; se corta antes si falla una


def crear_esquema(conn: sqlite3.Connection):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS fotos_partes_galeria (
        codigo_vehiculo TEXT,
        codigo_parte TEXT,
        indice_foto INTEGER,
        rama TEXT,
        subgrupo TEXT,
        ruta_foto TEXT,
        tamano_bytes INTEGER,
        ultima_actualizacion TEXT,
        PRIMARY KEY (codigo_vehiculo, codigo_parte, indice_foto)
    );
    CREATE INDEX IF NOT EXISTS idx_fotos_galeria_modelo ON fotos_partes_galeria(codigo_vehiculo);
    CREATE INDEX IF NOT EXISTS idx_fotos_galeria_parte ON fotos_partes_galeria(codigo_parte);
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


class SesionGlobaldmsVencidaError(Exception):
    pass


async def resolver_marca(globaldms: httpx.AsyncClient, vin: str) -> dict | None:
    payload = {
        "EntityName": "foton_vehicle",
        "Columns": "MaterialNoId,VIN,Brand,WholeVehicleCode",
        "FilterColumns": "MaterialNoId",
        "SearchContent": vin,
        "ItemsPerPage": 15,
        "BizScopeId": None,
    }
    r = await globaldms.post("/api/PartsDemandPic/PartsDemandVINSearch", json=payload)
    if _sesion_vencida(r):
        raise SesionGlobaldmsVencidaError(
            "Sesión de globaldms vencida. Corre: python 01_capturar_token.py"
        )
    r.raise_for_status()
    data = r.json()
    items = ((data.get("Data") or {}).get("SelectionData") or {}).get("CurrentPageData") or []
    return items[0] if items else None


async def abrir_puente_epc(epc: httpx.AsyncClient, vin: str, brand: str) -> bool:
    params = {
        "userName": "aaa", "userPassword": "1111", "item_id": "",
        "LANG_CODE": LANG_CODE, "DEALER_CODE": DEALER_CODE, "BILLTYPE": "ORDER",
        "USER_ID": USER_ID, "type": "Vin", "vin": vin, "brand": brand,
    }
    for intento in range(1, REINTENTOS_PUENTE + 1):
        try:
            await epc.get("/OTDOverseasServlet", params=params)
            ts = str(int(datetime.now().timestamp() * 1000))
            await epc.post("/VinQueryServlet.do", data={"vin": vin, "type": "VinQuery", "timestamp": ts})
            return True
        except (httpx.TransportError, httpx.TimeoutException):
            await asyncio.sleep(3 * intento)
    return False


_PATRON_CODIGO = re.compile(r"\(([A-Za-z0-9][A-Za-z0-9._\-]{4,})\)")


def _codigos_en_texto(texto: str) -> list[str]:
    """Extrae códigos tipo 'Front Bumper Assembly(P153100000037)' de un nombre.
    Se corta el HTML (<a ... openItemChanageQuery(...)>) y se exige al menos un
    dígito para no confundir con '(left)' o '(0)'."""
    limpio = (texto or "").split("<", 1)[0]
    return [c for c in _PATRON_CODIGO.findall(limpio) if any(ch.isdigit() for ch in c)]


def piezas_del_modelo(conn: sqlite3.Connection, codigo_vehiculo: str) -> list[dict]:
    """Códigos a probar en /photo/, sin duplicar:
      1. hojas del árbol (codigo_parte)
      2. subgrupos (codigo_subgrupo)
      3. contenedores / sub-subgrupos: su código vive dentro del NOMBRE
         ('Front Bumper Assembly(P153100000037)') en la columna sub_subgrupo
      4. piezas que solo existen en las hojas C3D (c3d_bom)
    """
    items: list[dict] = []
    vistos: set[str] = set()

    def agregar(codigo: str, rama: str, subgrupo: str):
        codigo = (codigo or "").strip()
        if codigo and codigo not in vistos:
            vistos.add(codigo)
            items.append({"rama": rama or "", "subgrupo": subgrupo, "codigo_parte": codigo})

    cols = [r[1] for r in conn.execute("PRAGMA table_info(catalogo_partes)").fetchall()]
    sel_ss = "sub_subgrupo" if "sub_subgrupo" in cols else "'' AS sub_subgrupo"
    filas = conn.execute(f"""
        SELECT DISTINCT rama, subgrupo, codigo_subgrupo, codigo_parte, {sel_ss}
        FROM catalogo_partes
        WHERE codigo_vehiculo = ?
    """, (codigo_vehiculo,)).fetchall()

    for rama, subgrupo, cod_sub, cod_parte, sub_sub in filas:
        agregar(cod_parte, rama, subgrupo)
    for rama, subgrupo, cod_sub, cod_parte, sub_sub in filas:
        agregar(cod_sub, rama, "(subgrupo)")
        for c in _codigos_en_texto(subgrupo):
            agregar(c, rama, "(subgrupo)")
        for nivel in (sub_sub or "").split(" > "):
            for c in _codigos_en_texto(nivel):
                agregar(c, rama, "(contenedor)")

    hay_c3d = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='c3d_bom'"
    ).fetchone()
    if hay_c3d:
        extra = conn.execute("""
            SELECT DISTINCT b.codigo_parte, p.rama
            FROM c3d_bom b
            JOIN c3d_paquetes p
              ON p.codigo_vehiculo = b.codigo_vehiculo AND p.carpeta = b.carpeta
            WHERE b.codigo_vehiculo = ? AND b.codigo_parte != ''
        """, (codigo_vehiculo,)).fetchall()
        for codigo, rama in extra:
            agregar(codigo, rama, "(hojas C3D)")
    return items


def parece_imagen_real(contenido: bytes, content_type: str) -> bool:
    if len(contenido) < 1500:
        return False
    if contenido[:3] == b"\xff\xd8\xff":
        return True
    if contenido[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    if "image" in content_type:
        return True
    return False


def guardar_foto_galeria(conn, codigo_vehiculo, codigo_parte, indice, rama, subgrupo, ruta_foto, tamano):
    ts = datetime.now().isoformat(timespec="seconds")
    conn.execute("""
        INSERT INTO fotos_partes_galeria
        (codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(codigo_vehiculo, codigo_parte, indice_foto) DO UPDATE SET
            ruta_foto=excluded.ruta_foto, tamano_bytes=excluded.tamano_bytes,
            ultima_actualizacion=excluded.ultima_actualizacion
    """, (codigo_vehiculo, codigo_parte, indice, rama, subgrupo, ruta_foto, tamano, ts))
    conn.commit()


def ya_tiene_galeria(conn, codigo_vehiculo, codigo_parte) -> bool:
    r = conn.execute(
        "SELECT 1 FROM fotos_partes_galeria WHERE codigo_vehiculo=? AND codigo_parte=? LIMIT 1",
        (codigo_vehiculo, codigo_parte),
    ).fetchone()
    return r is not None


FORCE = False
_PATRON_FOTO = re.compile(r'data-original\s*=\s*"([^"]+)"', re.IGNORECASE)
_NO_VALIDO_WIN = re.compile(r'[<>:"/\\|?*]')


def nombres_fotos_desde_viewer(html: str) -> list[str]:
    """Extrae los nombres de archivo de la página ImageViewerServlet."""
    nombres: list[str] = []
    for ruta in _PATRON_FOTO.findall(html or ""):
        nombre = ruta.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if nombre and nombre not in nombres:
            nombres.append(nombre)
    return nombres


async def listar_fotos(epc, codigo: str) -> tuple[list[str], bool]:
    """(nombres, consulta_ok). consulta_ok=False si el visor falló (para usar el método viejo)."""
    try:
        r = await epc.get("/ImageViewerServlet.do", params={"item_id": codigo})
    except Exception:
        return [], False
    if r.status_code != 200:
        return [], False
    return nombres_fotos_desde_viewer(r.text), True


async def bajar_imagen(epc, nombre: str) -> bytes | None:
    try:
        r = await epc.get(f"/photo/{nombre}")
    except Exception:
        return None
    if r.status_code != 200 or not parece_imagen_real(r.content, r.headers.get("content-type", "")):
        return None
    return r.content


async def procesar_pieza(epc, conn, sem, codigo_vehiculo, item, carpeta_destino):
    async with sem:
        codigo_parte = item["codigo_parte"]
        rama = item["rama"]
        subgrupo = item["subgrupo"]

        if not FORCE and ya_tiene_galeria(conn, codigo_vehiculo, codigo_parte):
            return "skip"

        nombres, consulta_ok = await listar_fotos(epc, codigo_parte)

        encontradas = 0
        if consulta_ok:
            for nombre in nombres:
                contenido = await bajar_imagen(epc, nombre)
                if contenido is None:
                    continue
                encontradas += 1
                ruta_local = carpeta_destino / _NO_VALIDO_WIN.sub("_", nombre)
                ruta_local.write_bytes(contenido)
                guardar_foto_galeria(conn, codigo_vehiculo, codigo_parte, encontradas, rama, subgrupo,
                                     str(ruta_local), len(contenido))
        else:
            # El visor no respondió: método viejo {codigo}_{n}.jpg, se corta en la primera que falle
            for n in range(1, MAX_FOTOS_POR_PIEZA + 1):
                nombre = f"{codigo_parte}_{n}.jpg"
                contenido = await bajar_imagen(epc, nombre)
                if contenido is None:
                    break
                ruta_local = carpeta_destino / _NO_VALIDO_WIN.sub("_", nombre)
                ruta_local.write_bytes(contenido)
                guardar_foto_galeria(conn, codigo_vehiculo, codigo_parte, n, rama, subgrupo,
                                     str(ruta_local), len(contenido))
                encontradas += 1
            if not encontradas:
                return "visor_error"

        return f"{encontradas}_fotos" if encontradas else "sin_foto"


async def procesar_vin(globaldms, epc, conn, vin: str):
    info = await resolver_marca(globaldms, vin)
    if not info:
        print(f"[ERROR] {vin} no encontrado en globaldms.\n")
        return

    brand = info.get("Brand", "")
    codigo_vehiculo = info.get("WholeVehicleCode", "")
    print(f"  Marca: {brand}  |  Código Vehículo: {codigo_vehiculo}")

    if not await abrir_puente_epc(epc, vin, brand):
        print(f"[ERROR] {vin}: no se pudo abrir el puente EPC.\n")
        return

    items = piezas_del_modelo(conn, codigo_vehiculo)
    origen = {}
    for i in items:
        k = i["subgrupo"] if i["subgrupo"].startswith("(") else "(hoja del árbol)"
        origen[k] = origen.get(k, 0) + 1
    print(f"  {len(items)} código(s) a probar en /photo/  -> {origen}")
    if not items:
        print(f"  [AVISO] catalogo_partes está vacío para {codigo_vehiculo} - "
              f"¿corriste 08_construir_data_maestra.py con el Excel más nuevo?\n")
        return

    carpeta_destino = FOTOS_PARTES_DIR / codigo_vehiculo.replace("/", "_").replace("\\", "_")
    carpeta_destino.mkdir(parents=True, exist_ok=True)

    sem = asyncio.Semaphore(CONCURRENCIA)
    resultados = await asyncio.gather(*[
        procesar_pieza(epc, conn, sem, codigo_vehiculo, item, carpeta_destino) for item in items
    ])

    conteo = {}
    for r in resultados:
        conteo[r] = conteo.get(r, 0) + 1

    total_fotos = sum(
        int(k.split("_")[0]) * v for k, v in conteo.items() if k.endswith("_fotos")
    )
    print(f"\n[OK] Terminado para modelo {codigo_vehiculo} (VIN: {vin}):")
    print(f"  {total_fotos} foto(s) bajadas en total.")
    print(f"  Detalle: {conteo}\n")


def parsear_vins(argumentos: list[str]) -> list[str]:
    """Soporta una lista pegada (VIN1,VIN2,...) o leer los VIN desde un
    archivo con @ruta/al/archivo.txt."""
    if len(argumentos) == 1 and argumentos[0].startswith("@"):
        ruta = argumentos[0][1:]
        p = Path(ruta)
        if not p.exists():
            print(f"[ERROR] No se encontró el archivo: {ruta}")
            return []
        argumentos = [p.read_text(encoding="utf-8")]

    entrada = " ".join(argumentos).strip()
    if not entrada:
        return []
    return [v.strip().upper() for v in entrada.replace(",", " ").split() if v.strip()]


async def main():
    if len([a for a in sys.argv[1:] if a != "--force"]) < 1:
        print("Uso: python 19_bajar_fotos_modelo.py <VIN o VINs separados por coma>")
        print("     python 19_bajar_fotos_modelo.py @resultados_epc/vins_representativos_todos.txt")
        return

    global FORCE
    FORCE = "--force" in sys.argv
    lista_vins = parsear_vins([a for a in sys.argv[1:] if a != "--force"])
    if not lista_vins:
        print("No se pudo determinar ningún VIN a procesar.")
        return

    if not DB_PATH.exists():
        print(f"[ERROR] No existe {DB_PATH}. Corre 08_construir_data_maestra.py primero.")
        return

    cookies = leer_cookies_globaldms()
    conn = sqlite3.connect(DB_PATH)

    # Activar WAL necesita acceso exclusivo por un instante: si otro proceso
    # (visor, DB Browser, corrida anterior) tiene la base abierta, reintenta.
    for intento in range(1, 6):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=30000")
            break
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() or intento == 5:
                raise
            print(f"  [aviso] DB bloqueada por otro proceso, reintento {intento}/5 en 2s... "
                  f"(cierra el visor u otros scripts que tengan la DB abierta)")
            time.sleep(2)

    crear_esquema(conn)

    globaldms = httpx.AsyncClient(
        base_url="https://globaldms.foton.com.cn", cookies=cookies,
        timeout=20.0, verify=False,
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://globaldms.foton.com.cn/Home.aspx",
        },
    )
    epc = httpx.AsyncClient(
        base_url="https://epc.foton.com.cn", timeout=30.0, verify=False,
        follow_redirects=True,
        headers={"Referer": "https://globaldms.foton.com.cn/"},
    )

    for i, vin in enumerate(lista_vins, 1):
        print(f"\n========================================================")
        print(f" Procesando VIN: {vin}  ({i}/{len(lista_vins)})")
        print(f"========================================================")
        try:
            await procesar_vin(globaldms, epc, conn, vin)
        except SesionGlobaldmsVencidaError as e:
            print(f"\n  [ERROR] {e}")
            print(f"  Se corta la corrida - quedan {len(lista_vins) - i + 1} modelo(s) sin procesar.")
            print(f"  Corre 'python 01_capturar_token.py' y vuelve a correr el mismo comando con la "
                  f"MISMA lista: las piezas ya bajadas se saltan solas.")
            break
        except Exception as e:
            print(f"[ERROR] {vin} falló de forma inesperada: {type(e).__name__}: {e}\n")
        if i < len(lista_vins):
            await asyncio.sleep(PAUSA_ENTRE_VINS)

    await globaldms.aclose()
    await epc.aclose()
    conn.close()
    print(f"\n{'='*60}")
    print(f"Corrida completa: {len(lista_vins)} VIN procesados.")


if __name__ == "__main__":
    if sys.version_info[0] == 3 and sys.version_info[1] >= 8 and sys.platform.startswith('win'):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())