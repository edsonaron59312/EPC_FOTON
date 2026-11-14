"""
FOTON EPC - AUDITORÍA DE CONSISTENCIA (solo lectura: no modifica ni borra nada)
===============================================================================
Responde "¿qué cuadra y qué no?" antes de decidir si hay que rehacer datos:

  1. Cobertura por modelo: subgrupos con/sin hojas C3D, códigos del árbol vs de las hojas, % con foto.
  2. Archivos: fotos y dibujos que la base cita pero no existen en disco, y archivos huérfanos.
  3. Calidad: HTML dentro de nombres, códigos con nombres distintos, globos repetidos en una hoja,
     filas sin código, hojas sin dibujo, paquetes sin tabla.
  4. Checkpoints: VIN "completados" que no tienen ninguna pieza.
  5. Veredicto: qué conviene rehacer y qué NO tocar.

USO (desde la carpeta del proyecto):
  python 25_auditar_consistencia.py
Deja una copia en resultados_epc/auditoria/consistencia.txt
"""

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
FOTOS_DIR = Path("resultados_epc/fotos_partes")
C3D_DIR = Path("resultados_epc/c3d")
OK_TXT = Path("resultados_epc/checkpoint_vins_completados.txt")
FILAS = Path("resultados_epc/checkpoint_filas.jsonl")
SALIDA = Path("resultados_epc/auditoria/consistencia.txt")
VINS_PENDIENTES = Path("resultados_epc/auditoria/vins_sin_hojas.txt")

L: list[str] = []


def out(t=""):
    print(t)
    L.append(t)


def existe(conn, tabla):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabla,)).fetchone() is not None


def tiene_col(conn, tabla, col):
    return col in [r[1] for r in conn.execute(f"PRAGMA table_info({tabla})").fetchall()]


def escalar(conn, sql, args=()):
    r = conn.execute(sql, args).fetchone()
    return r[0] if r and r[0] is not None else 0


def partes_ruta(ruta: str):
    r = (ruta or "").replace("\\", "/")
    p = r.split("/")
    return (p[-2] if len(p) >= 2 else ""), p[-1]


def main():
    if not DB_PATH.exists():
        sys.exit(f"[ERROR] No existe {DB_PATH}. Ejecuta esto desde la carpeta del proyecto.")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    hay = {t: existe(conn, t) for t in ("catalogo_partes", "vehiculos_vin", "fotos_partes_galeria",
                                          "c3d_paquetes", "c3d_hojas", "c3d_bom")}
    problemas: list[str] = []

    out("=" * 78)
    out("AUDITORÍA DE CONSISTENCIA — FOTON EPC")
    out("=" * 78)
    out("\n1) RESUMEN")
    for t, ok in hay.items():
        n = escalar(conn, f"SELECT COUNT(*) FROM {t}") if ok else "— (no existe)"
        out(f"   {t:<22} {n}")
    if not hay["catalogo_partes"]:
        sys.exit("[ERROR] No hay catalogo_partes: corre 08_construir_data_maestra.py")

    # ---------------- 2) cobertura por modelo ----------------
    out("\n2) COBERTURA POR MODELO (código de vehículo)")
    con_foto = set()
    if hay["fotos_partes_galeria"]:
        con_foto = {r[0] for r in conn.execute("SELECT DISTINCT codigo_parte FROM fotos_partes_galeria")}
    cab = f"   {'modelo':<22}{'subgrupos':>10}{'con hojas':>10}{'sin hojas':>10}{'cód.árbol':>10}{'cód.hojas':>10}{'solo hojas':>11}{'% foto':>8}"
    out(cab)
    sin_hojas_total = 0
    vins_pendientes: list[str] = []
    for (cv,) in conn.execute("SELECT DISTINCT codigo_vehiculo FROM catalogo_partes ORDER BY 1").fetchall():
        arbol = {r[0] for r in conn.execute(
            "SELECT DISTINCT codigo_parte FROM catalogo_partes WHERE codigo_vehiculo=? AND codigo_parte<>''", (cv,))}
        subs = {r[0] for r in conn.execute(
            "SELECT DISTINCT codigo_subgrupo FROM catalogo_partes WHERE codigo_vehiculo=? AND codigo_subgrupo<>''", (cv,))}
        hojas_cod, con_pkg = set(), set()
        if hay["c3d_bom"] and hay["c3d_paquetes"]:
            hojas_cod = {r[0] for r in conn.execute(
                "SELECT DISTINCT codigo_parte FROM c3d_bom WHERE codigo_vehiculo=? AND codigo_parte<>''", (cv,))}
            con_pkg = {r[0] for r in conn.execute(
                "SELECT DISTINCT part_id FROM c3d_paquetes WHERE codigo_vehiculo=?", (cv,))}
        sin = subs - con_pkg
        sin_hojas_total += len(sin)
        if sin:
            r = conn.execute("SELECT MIN(vin) FROM vehiculos_vin WHERE codigo_vehiculo=? AND length(vin)=17", (cv,)).fetchone()
            if r and r[0]:
                vins_pendientes.append(r[0])
        todos = arbol | hojas_cod
        pct = f"{100 * len(todos & con_foto) / len(todos):.0f}%" if todos else "—"
        out(f"   {cv[:21]:<22}{len(subs):>10}{len(subs & con_pkg):>10}{len(sin):>10}{len(arbol):>10}"
            f"{len(hojas_cod):>10}{len(hojas_cod - arbol):>11}{pct:>8}")
    if sin_hojas_total:
        VINS_PENDIENTES.parent.mkdir(parents=True, exist_ok=True)
        VINS_PENDIENTES.write_text("\n".join(vins_pendientes) + "\n", encoding="utf-8")
        modelos_en_cero = [cv for (cv,) in conn.execute("SELECT DISTINCT codigo_vehiculo FROM catalogo_partes").fetchall()
                           if cv and not (hay["c3d_paquetes"] and escalar(conn, "SELECT COUNT(*) FROM c3d_paquetes WHERE codigo_vehiculo=?", (cv,)))]
        problemas.append(f"{sin_hojas_total} subgrupos sin paquete de hojas C3D ({len(modelos_en_cero)} modelos en cero) -> "
                         f"python 24_bajar_hojas_bom.py @{VINS_PENDIENTES}  (un VIN por modelo; lo ya bajado se salta). "
                         f"Los que sigan en 404 usan el formato antiguo (ver c3d_fallos.txt)")

    # ---------------- 3) archivos ----------------
    out("\n3) ARCHIVOS EN DISCO vs BASE DE DATOS")
    if hay["fotos_partes_galeria"]:
        en_db, faltan = set(), []
        for cod, ruta in conn.execute("SELECT codigo_parte, ruta_foto FROM fotos_partes_galeria"):
            carpeta, nombre = partes_ruta(ruta)
            en_db.add((carpeta, nombre))
            if not (FOTOS_DIR / carpeta / nombre).exists():
                faltan.append(f"{carpeta}/{nombre}")
        en_disco = {(d.name, f.name) for d in FOTOS_DIR.glob("*") if d.is_dir() for f in d.iterdir() if f.is_file()} \
            if FOTOS_DIR.exists() else set()
        huerf = en_disco - en_db
        out(f"   Fotos: {len(en_db)} en la base | {len(en_disco)} en disco | citadas y NO encontradas: {len(faltan)} | huérfanas (en disco, sin fila): {len(huerf)}")
        for x in faltan[:3]:
            out(f"      falta: {x}")
        if faltan:
            problemas.append(f"{len(faltan)} fotos citadas en la base no existen en disco")
        if huerf:
            problemas.append(f"{len(huerf)} fotos en disco sin fila en la base -> python 26_reconciliar_fotos.py "
                             f"(compara por contenido: ignora duplicados y registra solo las fotos realmente nuevas)")
    if hay["c3d_hojas"]:
        faltan_svg, sin_svg = 0, 0
        for carpeta, ruta in conn.execute("SELECT carpeta, ruta_svg FROM c3d_hojas"):
            if not ruta:
                sin_svg += 1
                continue
            _, nombre = partes_ruta(ruta)
            if not (C3D_DIR / carpeta / nombre).exists():
                faltan_svg += 1
        out(f"   Hojas: {escalar(conn, 'SELECT COUNT(*) FROM c3d_hojas')} | sin dibujo descargado: {sin_svg} | dibujo citado y NO encontrado: {faltan_svg}")
        if sin_svg or faltan_svg:
            problemas.append(f"{sin_svg + faltan_svg} hojas sin dibujo utilizable -> python 24_bajar_hojas_bom.py @{VINS_PENDIENTES} --reparar "
                         f"(rehace SOLO los paquetes con hojas sin dibujo)")

    # ---------------- 4) calidad ----------------
    out("\n4) CALIDAD DE DATOS")
    if tiene_col(conn, "catalogo_partes", "sub_subgrupo"):
        n = escalar(conn, "SELECT COUNT(*) FROM catalogo_partes WHERE sub_subgrupo LIKE '%<a href%'")
        out(f"   Filas con HTML dentro de sub_subgrupo: {n}  (se limpia al leer; no es un error de datos)")
    n = escalar(conn, """SELECT COUNT(*) FROM (SELECT codigo_parte FROM catalogo_partes WHERE codigo_parte<>''
                          GROUP BY codigo_parte HAVING COUNT(DISTINCT nombre_parte) > 1)""")
    out(f"   Códigos con más de un nombre distinto en el catálogo: {n}")
    if n:
        for cod, nombres in conn.execute("""SELECT codigo_parte, GROUP_CONCAT(DISTINCT nombre_parte) FROM catalogo_partes
                                            WHERE codigo_parte<>'' GROUP BY codigo_parte
                                            HAVING COUNT(DISTINCT nombre_parte) > 1 LIMIT 3""").fetchall():
            out(f"      {cod}: {(nombres or '')[:110]}")
    if hay["c3d_bom"]:
        sin_cod = escalar(conn, "SELECT COUNT(*) FROM c3d_bom WHERE codigo_parte IS NULL OR codigo_parte=''")
        out(f"   Filas de hojas sin código de pieza: {sin_cod}")
        rep = Counter()
        ejemplos = {}
        for cv, car, vistas, globo, cod in conn.execute("SELECT codigo_vehiculo, carpeta, vistas, globo, codigo_parte FROM c3d_bom"):
            if not globo:
                continue
            for v in [x for x in (vistas or "").split(",") if x]:
                rep[(cv, car, v, globo)] += 1
                ejemplos.setdefault((cv, car, v, globo), []).append(cod)
        dup = {k: n for k, n in rep.items() if n > 1}
        out(f"   Globos repetidos dentro de una misma hoja (revisar numeración): {len(dup)}")
        for k in list(dup)[:3]:
            out(f"      {k[1]} / {k[2]} / globo {k[3]}: {', '.join(ejemplos[k][:4])}")
        if dup:
            problemas.append(f"{len(dup)} globos repetidos en una hoja: puede ser legítimo (misma pieza en 2 filas) o un error de lectura; revisar los ejemplos")
        vistas_bom = {(cv, car, v) for cv, car, vs in conn.execute("SELECT codigo_vehiculo, carpeta, vistas FROM c3d_bom")
                      for v in (vs or "").split(",") if v}
        vistas_hoj = {(cv, car, v) for cv, car, v in conn.execute("SELECT codigo_vehiculo, carpeta, view_id FROM c3d_hojas")}
        huerfanas = vistas_bom - vistas_hoj
        out(f"   Filas que apuntan a una hoja que no existe: {len(huerfanas)}")
        if huerfanas:
            problemas.append(f"{len(huerfanas)} hojas citadas en la tabla de piezas no existen en c3d_hojas")
    if hay["c3d_paquetes"]:
        n = escalar(conn, "SELECT COUNT(*) FROM c3d_paquetes WHERE n_items = 0")
        out(f"   Paquetes sin tabla de piezas (solo dibujo, formato antiguo): {n}")
        if n:
            problemas.append(f"{n} paquetes sin tabla de piezas: necesitan capturar el endpoint del formato antiguo (23_capturar_hojas_epc.py)")

    # ---------------- 5) checkpoints ----------------
    out("\n5) CHECKPOINTS DEL SCRAPER DEL ÁRBOL (06)")
    if OK_TXT.exists():
        completados = {v.strip() for v in OK_TXT.read_text(encoding="utf-8").splitlines() if v.strip()}
        con_filas = set()
        if FILAS.exists():
            for linea in FILAS.read_text(encoding="utf-8").splitlines():
                try:
                    fila = json.loads(linea)
                except ValueError:
                    continue
                if fila.get("Código Parte"):
                    con_filas.add(fila.get("VIN", ""))
        falsos = sorted(completados - con_filas)
        out(f"   VIN completados: {len(completados)} | sin ninguna pieza (falsos completados): {len(falsos)}")
        for v in falsos[:5]:
            out(f"      {v} ({len(v)} caracteres)")
        if falsos:
            problemas.append(f"{len(falsos)} VIN marcados como completados sin piezas -> python parchar_06.py --limpiar y volver a correr SOLO esos")
    else:
        out("   No hay checkpoint_vins_completados.txt")

    # ---------------- 6) veredicto ----------------
    out("\n6) VEREDICTO")
    if not problemas:
        out("   Todo cuadra: no hay nada que rehacer. Seguir con los modelos que faltan.")
    else:
        out("   Hay que corregir SOLO esto (no se necesita borrar todo):")
        for i, p in enumerate(problemas, 1):
            out(f"   {i}. {p}")
    out("\n   NO borrar: fotos, carpeta c3d (xml/svg), diagramas, capturas/cookies.json, DATA_MAESTRA.xlsx,")
    out("   modelo_Foton.xlsx y checkpoint_filas.jsonl: son la materia prima y cuestan sesión y tiempo recuperarlos.")

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text("\n".join(L), encoding="utf-8")
    print(f"\n(Copia guardada en {SALIDA})")
    conn.close()


if __name__ == "__main__":
    main()