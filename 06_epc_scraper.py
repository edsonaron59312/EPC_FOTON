from __future__ import annotations
"""
FOTON EPC - Scraper recursivo del catálogo electrónico de piezas
==================================================================
Dado uno o varios VIN, arma el árbol completo:

    VIN -> Marca -> Rama (ej. 制动系统) -> Subgrupo (ej. 辅助制动)
        -> [Sub-subgrupo(s), tantos niveles como haga falta]
        -> Parte (código + nombre)

CAMBIO CRÍTICO EN ESTA VERSIÓN (recursión genérica de profundidad
ilimitada, en vez de 2 niveles fijos):
  - La versión anterior asumía que expandir un Subgrupo siempre devolvía
    directamente las Partes finales. Comparando con el visor EPC real
    (Chasis SBOM) se confirmó que esto es FALSO: algunos subgrupos (ej.
    "electronic control system") tienen un nivel más adentro - sus
    "hijos" no son piezas, son otro nodo contenedor que a su vez tiene
    las piezas reales. La versión vieja capturaba ese nodo intermedio
    como si ya fuera una pieza final y perdía TODO lo que había debajo.
  - Ahora, `expandir_nodo_recursivo()` prueba cada hijo devuelto: si el
    hijo mismo tiene hijos, es un contenedor y se sigue bajando (sin
    límite de niveles predefinido, hasta MAX_PROFUNDIDAD_ARBOL como tope
    de seguridad); si no tiene hijos, recién ahí es una pieza real y se
    registra. El camino de contenedores atravesados entre el Subgrupo y
    la Parte se guarda en la nueva columna "Sub-subgrupo".
  - COSTO: esto aproximadamente DUPLICA la cantidad de llamadas a la API
    por VIN, porque cada pieza real también se "prueba" una vez para
    confirmar que no tiene más hijos abajo. Es el precio de no asumir
    una profundidad fija - probado primero con 1 VIN chico antes de
    lanzarlo sobre una lista larga.

(El resto del flujo - resolución VIN->Marca, puente EPC, checkpoint
incremental, manejo de sesión vencida - es idéntico a la versión
anterior, ver comentarios originales más abajo.)
"""

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from datetime import datetime

import httpx
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side

try:
    from deep_translator import GoogleTranslator
    TRADUCTOR_DISPONIBLE = True
except ImportError:
    TRADUCTOR_DISPONIBLE = False

GLOBALDMS_COOKIES = Path("capturas/cookies.json")
OUTPUT_DIR = Path("resultados_epc")
OUTPUT_DIR.mkdir(exist_ok=True)

CHECKPOINT_FILAS = OUTPUT_DIR / "checkpoint_filas.jsonl"
CHECKPOINT_VINS_OK = OUTPUT_DIR / "checkpoint_vins_completados.txt"
CHECKPOINT_VINS_FALLIDOS = OUTPUT_DIR / "checkpoint_vins_fallidos.txt"

MODELOS_XLSX = Path("modelo_Foton.xlsx")
MODELOS_HOJA = "Hoja2"

# Tope de seguridad para la recursión del árbol - un modelo real no
# debería tener más de 6 niveles de contenedores anidados. Esto evita un
# loop infinito si algún nodo raro se referencia a sí mismo.
MAX_PROFUNDIDAD_ARBOL = 6


class SesionGlobaldmsVencidaError(Exception):
    pass


def leer_vins_completados() -> set[str]:
    if not CHECKPOINT_VINS_OK.exists():
        return set()
    return {v.strip() for v in CHECKPOINT_VINS_OK.read_text(encoding="utf-8").splitlines() if v.strip()}


def leer_vins_fallidos() -> dict[str, str]:
    if not CHECKPOINT_VINS_FALLIDOS.exists():
        return {}
    fallidos = {}
    for linea in CHECKPOINT_VINS_FALLIDOS.read_text(encoding="utf-8").splitlines():
        if "\t" in linea:
            vin, motivo = linea.split("\t", 1)
            fallidos[vin.strip()] = motivo.strip()
    return fallidos


def guardar_filas_parciales(filas: list):
    if not filas:
        return
    with open(CHECKPOINT_FILAS, "a", encoding="utf-8") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")


def marcar_vin_completado(vin: str):
    with open(CHECKPOINT_VINS_OK, "a", encoding="utf-8") as f:
        f.write(vin + "\n")


def guardar_vin_fallido(vin: str, motivo: str):
    with open(CHECKPOINT_VINS_FALLIDOS, "a", encoding="utf-8") as f:
        f.write(f"{vin}\t{motivo}\n")


def leer_todas_las_filas_checkpoint() -> list:
    if not CHECKPOINT_FILAS.exists():
        return []
    filas_por_clave = {}
    with open(CHECKPOINT_FILAS, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea:
                continue
            fila = json.loads(linea)
            clave = (
                fila.get("VIN", ""), fila.get("Rama", ""),
                fila.get("Subgrupo", ""), fila.get("Código Parte", ""),
            )
            filas_por_clave[clave] = fila
    return list(filas_por_clave.values())


def cargar_mapa_modelos() -> dict[str, dict]:
    if not MODELOS_XLSX.exists():
        return {}
    try:
        df_modelos = pd.read_excel(MODELOS_XLSX, sheet_name=MODELOS_HOJA)
    except Exception as e:
        print(f"  [AVISO] No se pudo leer {MODELOS_XLSX} para enriquecer con el modelo comercial: {e}")
        return {}
    col_vin = next((c for c in ["SERIE CHASIS", "VIN", "Vin", "vin"] if c in df_modelos.columns), None)
    if not col_vin:
        return {}
    mapa = {}
    for _, row in df_modelos.iterrows():
        vin = str(row[col_vin]).strip().upper()
        mapa[vin] = {
            "Modelo": str(row.get("MODELO", "") or ""),
            "Modelo Comercial": str(row.get("MODELO_COMERCIAL", "") or ""),
            "Modelo Comercial General": str(row.get("MODELO_COMERCIAL_GENERAL", "") or ""),
        }
    print(f"  [INFO] {MODELOS_XLSX} encontrado -> {len(mapa)} VIN con modelo comercial para enriquecer filas y nombres de archivo.")
    return mapa


def _slug(texto: str, largo: int = 40) -> str:
    texto = (texto or "").strip()
    if not texto:
        return "SIN_MODELO"
    limpio = re.sub(r"[^\w\s-]", "", texto).strip().replace(" ", "_")
    return limpio[:largo] if limpio else "SIN_MODELO"


USER_ID = "c4a6ede8-5710-e711-80d5-8b9730a300aa"
DEALER_CODE = "null"
LANG_CODE = "EN"
TRADUCIR_A_ESPANOL = False

_PATRON_CODIGO_FINAL = re.compile(r"^(.*?)(\s*\([^()]*\))?$")


def _partir_nombre_codigo(texto: str) -> tuple[str, str]:
    m = _PATRON_CODIGO_FINAL.match(texto or "")
    if not m:
        return texto, ""
    nombre = m.group(1).strip()
    codigo = (m.group(2) or "").strip()
    return nombre, codigo


def traducir_unicos(textos: set[str]) -> dict[str, str]:
    cache: dict[str, str] = {}
    if not TRADUCIR_A_ESPANOL:
        return cache
    if not TRADUCTOR_DISPONIBLE:
        print("  [AVISO] deep_translator no está instalado -> se omite la traducción.")
        print("          Instálalo con: pip install deep-translator")
        return cache

    translator = GoogleTranslator(source="auto", target="es")
    total = len(textos)
    print(f"  Traduciendo {total} textos únicos al español...")
    fallos = 0
    for i, texto in enumerate(sorted(t for t in textos if t), 1):
        try:
            cache[texto] = translator.translate(texto)
        except Exception:
            cache[texto] = texto
            fallos += 1
        if i % 25 == 0:
            print(f"    ...{i}/{total}")
        time.sleep(0.05)
    if fallos:
        print(f"  [AVISO] {fallos} textos no se pudieron traducir (quedaron en su idioma original).")
    return cache


def leer_cookies_globaldms() -> dict:
    if not GLOBALDMS_COOKIES.exists():
        print(f"  [ERROR] No se encontró {GLOBALDMS_COOKIES}. Corre 01_capturar_token.py primero.")
        sys.exit(1)
    with open(GLOBALDMS_COOKIES, encoding="utf-8") as f:
        raw = json.load(f)
    return {c["name"]: c["value"] for c in raw}


def parsear_vins(argumentos: list[str]) -> list[str]:
    if len(argumentos) == 1 and argumentos[0].startswith("@"):
        ruta = argumentos[0][1:]
        p = Path(ruta)
        if not p.exists():
            print(f"  [ERROR] No se encontró el archivo: {ruta}")
            return []
        argumentos = [p.read_text(encoding="utf-8")]

    entrada = " ".join(argumentos).strip()
    if not entrada:
        return []
    return [v.strip().upper() for v in entrada.replace(",", " ").split() if v.strip()]


def _elegir_vin_exacto(items: list, vin: str):
    """globaldms busca por coincidencia PARCIAL: se exige el VIN exacto."""
    vin = vin.strip().upper()

    def valores(it):
        return [str(v).strip().upper() for v in it.values() if isinstance(v, str)]

    for it in items:
        if vin in valores(it):
            return it
    hay_campo_vin = any(len(v) == 17 and v.isalnum() for it in items for v in valores(it))
    if items and not hay_campo_vin:
        return items[0]  # la respuesta no trae el VIN: se conserva el comportamiento anterior
    parecidos = sorted({v for it in items for v in valores(it) if len(v) == 17 and v.startswith(vin[:12])})
    if parecidos:
        print(f"    [AVISO] ningún VIN igual a {vin}. ¿Quisiste decir: {', '.join(parecidos[:5])}?")
    return None


class EpcClient:
    def __init__(self, globaldms_cookies: dict):
        self.globaldms = httpx.AsyncClient(
            base_url="https://globaldms.foton.com.cn",
            cookies=globaldms_cookies, timeout=20.0, verify=False,
            headers={
                "Content-Type": "application/json;charset=UTF-8",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": "https://globaldms.foton.com.cn/Home.aspx",
            },
        )
        self.epc = httpx.AsyncClient(
            base_url="https://epc.foton.com.cn", timeout=40.0, verify=False,
            headers={"Referer": "https://globaldms.foton.com.cn/"},
            follow_redirects=True,
        )

    def _sesion_vencida(self, r: httpx.Response) -> bool:
        if r.status_code in (301, 302, 303, 307, 308):
            return True
        if "Login.aspx" in str(r.headers.get("location", "")):
            return True
        if "Login.aspx" in r.text[:2000]:
            return True
        return False

    async def resolver_marca(self, vin: str) -> dict | None:
        payload = {
            "EntityName": "foton_vehicle",
            "Columns": "MaterialNoId,VIN,Brand,WholeVehicleCode",
            "FilterColumns": "MaterialNoId",
            "SearchContent": vin,
            "ItemsPerPage": 15,
            "BizScopeId": None,
        }
        r = await self.globaldms.post("/api/PartsDemandPic/PartsDemandVINSearch", json=payload)
        if self._sesion_vencida(r):
            raise SesionGlobaldmsVencidaError(
                "Sesión de globaldms vencida (redirige a Login.aspx). "
                "Corre: python 01_capturar_token.py para refrescar capturas/cookies.json"
            )
        r.raise_for_status()
        data = r.json()
        items = ((data.get("Data") or {}).get("SelectionData") or {}).get("CurrentPageData") or []
        return _elegir_vin_exacto(items, vin)

    async def abrir_sesion_epc(self, vin: str, brand: str):
        params = {
            "userName": "aaa", "userPassword": "1111", "item_id": "",
            "LANG_CODE": LANG_CODE, "DEALER_CODE": DEALER_CODE, "BILLTYPE": "ORDER",
            "USER_ID": USER_ID, "type": "Vin", "vin": vin, "brand": brand,
        }
        r1 = await self.epc.get("/OTDOverseasServlet", params=params)
        print(f"    puente EPC -> status final {r1.status_code}  (URL final: {r1.url})")
        if r1.history:
            print(f"    Cadena de redirects ({len(r1.history)} salto(s)):")
            for i, hist in enumerate(r1.history, 1):
                print(f"      [{i}] {hist.status_code} {hist.url} "
                      f"-> Location: {hist.headers.get('location')}")
        else:
            print("    (sin redirects, respuesta directa)")

        cookies_epc = self.epc.cookies
        print(f"    Cookies en sesión EPC tras el puente: "
              f"{ {c: cookies_epc[c] for c in cookies_epc.keys()} }")

        cuerpo = r1.text[:300].replace("\n", " ")
        print(f"    Primeros 300 chars de la respuesta final: {cuerpo!r}")

        ts = str(int(datetime.now().timestamp() * 1000))
        r2 = await self.epc.post(
            "/VinQueryServlet.do",
            data={"vin": vin, "type": "VinQuery", "timestamp": ts},
        )
        try:
            print(f"    VinQuery -> {r2.json()}")
        except Exception:
            print(f"    VinQuery -> status {r2.status_code} (respuesta no-JSON)")

    async def arbol_completo(self, vin: str) -> list:
        ts = str(int(datetime.now().timestamp() * 1000))
        r = await self.epc.post("/CmmpTreeServlet.do", params={"vin": vin, "timestamp": ts})
        r.raise_for_status()
        return r.json()

    async def expandir_subgrupo(self, vin: str, node_id: str, intentos: int = 3):
        """Devuelve (items, fallo). fallo=True si se agotaron los reintentos
        por timeout/error de red (para distinguirlo de un nodo que
        legítimamente no tiene hijos)."""
        ultimo_error = None
        for intento in range(1, intentos + 1):
            try:
                ts = str(int(datetime.now().timestamp() * 1000))
                r = await self.epc.post(
                    "/CmmpTreeServlet.do",
                    params={"vin": vin, "timestamp": ts},
                    data={"id": node_id},
                )
                r.raise_for_status()
                return r.json(), False
            except (httpx.TimeoutException, httpx.TransportError) as e:
                ultimo_error = e
                espera = 2 * intento
                print(f"      [reintento {intento}/{intentos}] {type(e).__name__} "
                      f"en nodo {node_id}, esperando {espera}s...")
                await asyncio.sleep(espera)
        print(f"      [ERROR] nodo {node_id} falló tras {intentos} intentos "
              f"({type(ultimo_error).__name__}) -> se deja marcado, seguimos con el resto")
        return [], True

    async def expandir_nodo_recursivo(self, vin: str, node_id: str, camino: list[str],
                                       profundidad: int = 0) -> tuple[list[tuple[dict, list[str]]], bool]:
        """Expande un nodo CUALQUIERA sin asumir profundidad fija.

        Cada hijo devuelto se prueba a su vez: si tiene hijos propios, es
        un CONTENEDOR (sub-subgrupo, y así sucesivamente) y se recursiona;
        si no tiene hijos, es una PIEZA REAL y se registra como hoja.

        `camino` acumula los nombres de los niveles de contenedor
        atravesados por debajo del Subgrupo (no incluye Rama ni el propio
        Subgrupo) - se junta con ' > ' más arriba para la columna
        "Sub-subgrupo".

        Devuelve (hojas, hubo_error); cada hoja es (item_dict, camino).
        """
        items, fallo = await self.expandir_subgrupo(vin, node_id)
        if fallo:
            return [], True
        if not items:
            return [], False

        hojas: list[tuple[dict, list[str]]] = []
        hubo_error = False

        for it in items:
            it_id = it.get("id", "")
            it_texto = it.get("text", "")

            if profundidad >= MAX_PROFUNDIDAD_ARBOL:
                hojas.append((it, camino))
                continue

            hijos, sub_fallo = await self.expandir_subgrupo(vin, it_id)
            if sub_fallo:
                hubo_error = True
                hojas.append((it, camino))
                continue

            if hijos:
                sub_hojas, sub_err = await self.expandir_nodo_recursivo(
                    vin, it_id, camino + [it_texto], profundidad + 1,
                )
                hojas.extend(sub_hojas)
                hubo_error = hubo_error or sub_err
            else:
                hojas.append((it, camino))

        return hojas, hubo_error

    async def close(self):
        await self.globaldms.aclose()
        await self.epc.aclose()


async def procesar_vin(client: EpcClient, vin: str, mapa_modelos: dict) -> tuple[int, list]:
    filas_vin = []
    if len(vin) != 17:
        print(f"  [SKIP] {vin}: tiene {len(vin)} caracteres y un VIN tiene 17 (¿falta algún dígito?)")
        return 0, filas_vin
    print(f"  Resolviendo marca para {vin}...")
    info = await client.resolver_marca(vin)
    if not info:
        print(f"  [SKIP] {vin}: no encontrado en globaldms (¿VIN mal tipeado?)")
        return 0, filas_vin

    brand = info.get("Brand", "")
    whole_code = info.get("WholeVehicleCode", "")
    print(f"  Marca detectada: {brand}  |  Código vehículo: {whole_code}")

    modelo_info = mapa_modelos.get(vin, {})

    print(f"  Abriendo sesión EPC...")
    await client.abrir_sesion_epc(vin, brand)

    print(f"  Pidiendo árbol completo...")
    tree = await client.arbol_completo(vin)
    if not tree:
        print(f"  [SKIP] {vin}: árbol vacío -> revisa si el puente EPC realmente abrió sesión")
        return 0, filas_vin

    ramas = tree[0].get("children", [])
    print(f"  {len(ramas)} ramas detectadas, expandiendo subgrupos (recursivo, profundidad variable)...")
    if ramas:
        muestra_sub = (ramas[0].get("children") or [{}])[0].get("text", "")
        print(f"    [muestra idioma] Rama: '{ramas[0].get('text','')}'  |  Subgrupo: '{muestra_sub}'")

    subgrupos_fallidos = []
    base_fila = {
        "VIN": vin, "Marca": brand, "Código Vehículo": whole_code,
        "Modelo Comercial": modelo_info.get("Modelo Comercial", ""),
        "Modelo Comercial General": modelo_info.get("Modelo Comercial General", ""),
    }

    for idx_rama, rama in enumerate(ramas, 1):
        rama_nombre = rama.get("text", "")
        filas_de_esta_rama = []

        for subgrupo in rama.get("children", []):
            sub_texto = subgrupo.get("text", "")
            sub_id = subgrupo.get("id", "")
            sub_item_id = (subgrupo.get("attribute") or {}).get("item_id", "")

            hojas, fallo = await client.expandir_nodo_recursivo(vin, sub_id, camino=[])

            if fallo:
                subgrupos_fallidos.append((rama_nombre, sub_texto, sub_id))

            if not hojas:
                filas_de_esta_rama.append({
                    **base_fila,
                    "Rama": rama_nombre, "Subgrupo": sub_texto,
                    "Sub-subgrupo": "",
                    "Código Subgrupo": sub_item_id,
                    "Código Parte": "", "Nombre Parte": "",
                    "Estado": "ERROR_TIMEOUT" if fallo else "",
                })
                continue

            for it, camino in hojas:
                attr = it.get("attribute") or {}
                filas_de_esta_rama.append({
                    **base_fila,
                    "Rama": rama_nombre, "Subgrupo": sub_texto,
                    "Sub-subgrupo": " > ".join(camino),
                    "Código Subgrupo": sub_item_id,
                    "Código Parte": attr.get("item_id", ""),
                    "Nombre Parte": attr.get("item_name", ""),
                    "Estado": "",
                })
            await asyncio.sleep(0.3)

        guardar_filas_parciales(filas_de_esta_rama)
        filas_vin.extend(filas_de_esta_rama)
        print(f"    [checkpoint parcial] rama {idx_rama}/{len(ramas)} "
              f"('{rama_nombre}') guardada: {len(filas_de_esta_rama)} filas")

    print(f"  [OK] {vin}: {len(filas_vin)} filas generadas")
    if subgrupos_fallidos:
        print(f"  [AVISO] {len(subgrupos_fallidos)} subgrupo(s) quedaron marcados "
              f"como ERROR_TIMEOUT (revisar y re-correr esos puntualmente si hace falta):")
        for rama_n, sub_n, sub_i in subgrupos_fallidos:
            print(f"      - Rama: {rama_n}  |  Subgrupo: {sub_n}  |  id: {sub_i}")
    return len(filas_vin), filas_vin


def _dar_formato_hoja(ws, df: pd.DataFrame):
    thin = Side(style="thin", color="B0B0B0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="1F3864")
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.border = border
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for i, col in enumerate(df.columns, 1):
        width = max(12, min(45, int(df[col].astype(str).map(len).max()) + 2))
        ws.column_dimensions[ws.cell(1, i).column_letter].width = width


def exportar_excel(filas: list) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = OUTPUT_DIR / f"epc_maestro_{ts}.xlsx"
    df = pd.DataFrame(filas)
    df.to_excel(path, index=False, sheet_name="EPC Maestro")
    wb = load_workbook(path)
    _dar_formato_hoja(wb.active, df)
    wb.save(path)
    return str(path)


def exportar_excel_individual(vin: str, filas_vin: list) -> str | None:
    if not filas_vin:
        return None
    carpeta = OUTPUT_DIR / "por_vin"
    carpeta.mkdir(exist_ok=True)

    df = pd.DataFrame(filas_vin)
    modelo = df["Modelo Comercial"].iloc[0] if "Modelo Comercial" in df.columns else ""
    nombre = f"epc_{vin}_{_slug(modelo)}.xlsx"
    ruta = carpeta / nombre
    df.to_excel(ruta, index=False, sheet_name="EPC")
    wb = load_workbook(ruta)
    _dar_formato_hoja(wb.active, df)
    wb.save(ruta)
    return str(ruta)


def exportar_excel_por_vin(filas: list) -> tuple[str, int]:
    carpeta = OUTPUT_DIR / "por_vin"
    carpeta.mkdir(exist_ok=True)

    df = pd.DataFrame(filas)
    generados = 0
    for vin, sub_df in df.groupby("VIN"):
        modelo = sub_df["Modelo Comercial"].iloc[0] if "Modelo Comercial" in sub_df.columns else ""
        nombre = f"epc_{vin}_{_slug(modelo)}.xlsx"
        ruta = carpeta / nombre
        sub_df.to_excel(ruta, index=False, sheet_name="EPC")
        wb = load_workbook(ruta)
        _dar_formato_hoja(wb.active, sub_df)
        wb.save(ruta)
        generados += 1
    return str(carpeta), generados


def generar_reporte(vins_solicitados: list, todas_filas: list) -> str:
    completados = leer_vins_completados()
    fallidos = leer_vins_fallidos()

    df_filas = pd.DataFrame(todas_filas) if todas_filas else pd.DataFrame(columns=["VIN", "Estado"])

    filas_reporte = []
    for vin in vins_solicitados:
        sub = df_filas[df_filas.get("VIN", pd.Series(dtype=str)) == vin] if not df_filas.empty else df_filas
        if vin in completados:
            estado = "OK"
            n_filas = len(sub)
            n_errores_sub = int((sub["Estado"] == "ERROR_TIMEOUT").sum()) if "Estado" in sub.columns else 0
            modelo = sub["Modelo Comercial"].iloc[0] if not sub.empty and "Modelo Comercial" in sub.columns else ""
            detalle = ""
        elif vin in fallidos:
            estado = "ERROR"
            n_filas = len(sub)
            n_errores_sub = 0
            modelo = ""
            detalle = fallidos[vin]
        else:
            estado = "PENDIENTE"
            n_filas = 0
            n_errores_sub = 0
            modelo = ""
            detalle = "No llegó a procesarse en esta corrida"

        filas_reporte.append({
            "VIN": vin, "Estado": estado, "Filas generadas": n_filas,
            "Subgrupos con timeout": n_errores_sub,
            "Modelo Comercial": modelo, "Detalle": detalle,
        })

    df_rep = pd.DataFrame(filas_reporte)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = OUTPUT_DIR / f"reporte_ejecucion_{ts}.xlsx"
    df_rep.to_excel(path, index=False, sheet_name="Reporte")
    wb = load_workbook(path)
    ws = wb.active
    _dar_formato_hoja(ws, df_rep)
    verde = PatternFill("solid", fgColor="E2EFDA")
    rojo = PatternFill("solid", fgColor="F4CCCC")
    amarillo = PatternFill("solid", fgColor="FFF2CC")
    for row_idx, estado in enumerate(df_rep["Estado"], start=2):
        color = {"OK": verde, "ERROR": rojo, "PENDIENTE": amarillo}.get(estado)
        if color:
            for cell in ws[row_idx]:
                cell.fill = color
    wb.save(path)

    print(f"\n  Resumen: {(df_rep['Estado']=='OK').sum()} OK  |  "
          f"{(df_rep['Estado']=='ERROR').sum()} con error  |  "
          f"{(df_rep['Estado']=='PENDIENTE').sum()} pendientes  (de {len(df_rep)} solicitados)")
    return str(path)


async def main():
    vins = parsear_vins(sys.argv[1:])
    if not vins:
        entrada = input("Ingresa el/los VIN separados por coma: ")
        vins = parsear_vins([entrada])
    if not vins:
        print("No se ingresó ningún VIN.")
        return

    cookies = leer_cookies_globaldms()
    client = EpcClient(cookies)
    mapa_modelos = cargar_mapa_modelos()

    ya_completados = leer_vins_completados()
    if ya_completados:
        print(f"\n  [CHECKPOINT] {len(ya_completados)} VIN ya procesados en una corrida anterior "
              f"({CHECKPOINT_VINS_OK}) -> se van a saltar.")

    pendientes = [v for v in vins if v not in ya_completados]
    saltados = len(vins) - len(pendientes)
    if saltados:
        print(f"  [CHECKPOINT] Saltando {saltados} VIN ya completados, quedan {len(pendientes)} por procesar.")

    sesion_vencida = False
    try:
        for i, vin in enumerate(pendientes, 1):
            print(f"\n--- Procesando {vin}  ({i}/{len(pendientes)}) ---")
            try:
                _, filas_vin = await procesar_vin(client, vin, mapa_modelos)
                if filas_vin:
                    marcar_vin_completado(vin)
                else:
                    guardar_vin_fallido(vin, "SIN_FILAS: VIN inexistente en EPC, incompleto o árbol vacío")
                    print("  [AVISO] 0 filas: el VIN NO se marcó como completado (revisa que esté completo, 17 caracteres).")
                ruta_individual = exportar_excel_individual(vin, filas_vin)
                if ruta_individual:
                    print(f"    [Excel individual] {ruta_individual}")
            except SesionGlobaldmsVencidaError as e:
                print(f"\n  [ERROR] {e}")
                print(f"  Se corta el procesamiento de los {len(pendientes) - i + 1} VIN "
                      f"restantes (todos fallarían igual con la sesión vencida).")
                print(f"  Corre 'python 01_capturar_token.py' y vuelve a correr este mismo "
                      f"comando para continuar con los pendientes.")
                guardar_vin_fallido(vin, "SesionGlobaldmsVencidaError: cookies vencidas a mitad de la corrida")
                sesion_vencida = True
                break
            except Exception as e:
                print(f"  [ERROR] {vin} falló con {type(e).__name__}: {e}")
                print(f"  No se marcó como completado -> se reintentará si vuelves a correr el script.")
                print(f"  Se continúa con el resto de los VIN (si hay más).")
                guardar_vin_fallido(vin, f"{type(e).__name__}: {e}")
    finally:
        await client.close()

    todas_filas = leer_todas_las_filas_checkpoint()

    if todas_filas:
        if TRADUCIR_A_ESPANOL:
            ramas_unicas = {f["Rama"] for f in todas_filas}
            nombres_subgrupo = {_partir_nombre_codigo(f["Subgrupo"])[0] for f in todas_filas}
            partes_unicas = {f["Nombre Parte"] for f in todas_filas}
            cache = traducir_unicos(ramas_unicas | nombres_subgrupo | partes_unicas)

            for f in todas_filas:
                nombre_sub, codigo_sub = _partir_nombre_codigo(f["Subgrupo"])
                f["Rama (ES)"] = cache.get(f["Rama"], f["Rama"])
                sub_traducido = cache.get(nombre_sub, nombre_sub)
                f["Subgrupo (ES)"] = f"{sub_traducido} {codigo_sub}".strip()
                f["Nombre Parte (ES)"] = cache.get(f["Nombre Parte"], f["Nombre Parte"])

        path = exportar_excel(todas_filas)
        print(f"\n[OK] Excel maestro generado: {path}")

        carpeta_vin, n_generados = exportar_excel_por_vin(todas_filas)
        print(f"[OK] {n_generados} Excel individuales confirmados/regenerados en: {carpeta_vin}")
    else:
        print("\nNo se generó ninguna fila de esta corrida (puede que todo ya estuviera en el checkpoint).")

    ruta_reporte = generar_reporte(vins, todas_filas)
    print(f"[OK] Reporte de ejecución: {ruta_reporte}")

    if sesion_vencida:
        print("\n[AVISO] La corrida se cortó por sesión vencida. Refresca las cookies y "
              "vuelve a correr el mismo comando para seguir con los VIN pendientes.")


if __name__ == "__main__":
    asyncio.run(main())