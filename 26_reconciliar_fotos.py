"""
FOTON EPC - RECONCILIAR FOTOS (por defecto solo informa; no cambia nada)
=========================================================================
Las fotos que están en disco pero no tienen fila en fotos_partes_galeria suelen ser versiones viejas
(ej. {código}_1.jpg reemplazada en la base por {código}$F…_1.jpg). Este script las compara POR CONTENIDO:

  - DUPLICADA : la misma imagen ya está registrada para ese código  -> se ignora (o se borra con --borrar-duplicados)
  - NUEVA     : imagen distinta que la base no conoce               -> se registra como foto adicional (con --aplicar)
  - SIN CÓDIGO: el nombre no permite saber a qué pieza pertenece     -> se informa

USO (desde la carpeta del proyecto, con la app cerrada):
  python 26_reconciliar_fotos.py                       # solo informa y escribe auditoria/fotos_huerfanas.csv
  python 26_reconciliar_fotos.py --aplicar             # registra las NUEVAS (copia de seguridad de la base antes)
  python 26_reconciliar_fotos.py --aplicar --borrar-duplicados
"""

import argparse
import csv
import hashlib
import re
import shutil
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
FOTOS_DIR = Path("resultados_epc/fotos_partes")
CSV_SALIDA = Path("resultados_epc/auditoria/fotos_huerfanas.csv")
EXT = {".jpg", ".jpeg", ".png"}


def codigo_de(nombre: str) -> str:
    """P153100000037$FP153100000037A1886_1.jpg -> P153100000037 ; Q5003225_2.jpg -> Q5003225"""
    base = nombre.rsplit(".", 1)[0]
    if "$" in base:
        return base.split("$", 1)[0]
    m = re.match(r"^(.*)_(\d+)$", base)
    return m.group(1) if m else ""


def md5(ruta: Path) -> str:
    return hashlib.md5(ruta.read_bytes()).hexdigest()


def carpeta_nombre(ruta: str):
    p = (ruta or "").replace("\\", "/").split("/")
    return (p[-2] if len(p) >= 2 else ""), p[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true", help="registrar las fotos NUEVAS en la base")
    ap.add_argument("--borrar-duplicados", action="store_true", help="borrar del disco las duplicadas (misma imagen ya registrada)")
    args = ap.parse_args()

    if not DB_PATH.exists() or not FOTOS_DIR.exists():
        sys.exit("[ERROR] Ejecuta esto desde la carpeta del proyecto (no encuentro la base o la carpeta de fotos).")
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA busy_timeout=30000")

    registrados: set = set()
    por_codigo: dict[str, list[Path]] = defaultdict(list)
    max_idx: dict = defaultdict(int)
    for cv, cod, idx, ruta in conn.execute(
            "SELECT codigo_vehiculo, codigo_parte, indice_foto, ruta_foto FROM fotos_partes_galeria"):
        carpeta, nombre = carpeta_nombre(ruta)
        registrados.add((carpeta, nombre))
        por_codigo[cod].append(FOTOS_DIR / carpeta / nombre)
        max_idx[(cv, cod)] = max(max_idx[(cv, cod)], idx or 0)

    huerfanas = []
    for d in sorted(FOTOS_DIR.iterdir()):
        if d.is_dir():
            for f in sorted(d.iterdir()):
                if f.is_file() and f.suffix.lower() in EXT and (d.name, f.name) not in registrados:
                    huerfanas.append((d.name, f))
    print(f"Fotos huérfanas (en disco, sin fila): {len(huerfanas)}")

    hashes_codigo: dict[str, set] = {}
    estado = []                      # (carpeta, archivo, codigo, estado, ruta)
    nuevas: dict = defaultdict(list)  # (cv, codigo) -> [Path]
    for carpeta, f in huerfanas:
        cod = codigo_de(f.name)
        if not cod:
            estado.append((carpeta, f.name, "", "SIN_CODIGO", f))
            continue
        if cod not in hashes_codigo:
            hashes_codigo[cod] = {md5(p) for p in por_codigo.get(cod, []) if p.exists()}
        h = md5(f)
        if h in hashes_codigo[cod]:
            estado.append((carpeta, f.name, cod, "DUPLICADA", f))
        else:
            hashes_codigo[cod].add(h)   # una segunda copia idéntica de esta nueva será duplicada
            nuevas[(carpeta, cod)].append(f)
            estado.append((carpeta, f.name, cod, "NUEVA", f))

    cuenta = defaultdict(int)
    for e in estado:
        cuenta[e[3]] += 1
    print(f"  DUPLICADAS (la imagen ya está registrada para ese código): {cuenta['DUPLICADA']}")
    print(f"  NUEVAS (imagen que la base no conoce)                    : {cuenta['NUEVA']}")
    print(f"  SIN CÓDIGO (nombre no reconocible)                        : {cuenta['SIN_CODIGO']}")
    for tipo in ("NUEVA", "SIN_CODIGO"):
        for e in [x for x in estado if x[3] == tipo][:4]:
            print(f"     ejemplo {tipo}: {e[0]}/{e[1]}")

    CSV_SALIDA.parent.mkdir(parents=True, exist_ok=True)
    with open(CSV_SALIDA, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["carpeta", "archivo", "codigo", "estado"])
        for c, a, cod, est, _ in estado:
            w.writerow([c, a, cod, est])
    print(f"  Detalle en {CSV_SALIDA}")

    if not args.aplicar and not args.borrar_duplicados:
        print("\n(No se cambió nada. Para registrar las NUEVAS: python 26_reconciliar_fotos.py --aplicar)")
        return

    if args.aplicar:
        respaldo = DB_PATH.with_name(DB_PATH.name + ".bak_fotos_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
        shutil.copy(DB_PATH, respaldo)
        print(f"\nCopia de seguridad de la base: {respaldo}")
        ahora = datetime.now().isoformat(timespec="seconds")
        n = 0
        for (cv, cod), archivos in nuevas.items():
            for f in archivos:
                max_idx[(cv, cod)] += 1
                conn.execute("""INSERT OR IGNORE INTO fotos_partes_galeria
                    (codigo_vehiculo, codigo_parte, indice_foto, rama, subgrupo, ruta_foto, tamano_bytes, ultima_actualizacion)
                    VALUES (?, ?, ?, '', '(reconciliada)', ?, ?, ?)""",
                             (cv, cod, max_idx[(cv, cod)], str(f), f.stat().st_size, ahora))
                n += 1
        conn.commit()
        print(f"[OK] {n} fotos NUEVAS registradas en la base.")

    if args.borrar_duplicados:
        borradas = 0
        for _, _, _, est, ruta in estado:
            if est == "DUPLICADA":
                ruta.unlink()
                borradas += 1
        print(f"[OK] {borradas} fotos duplicadas borradas del disco (su imagen sigue registrada).")
    conn.close()


if __name__ == "__main__":
    main()