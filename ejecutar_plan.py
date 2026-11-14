"""
FOTON EPC - EJECUTAR EL PLAN COMPLETO EN ORDEN
==============================================
Hace, en una sola orden y con copia de seguridad antes, lo que antes eran 7 comandos sueltos:

  1. Copia de seguridad (base, checkpoints, Excel de apoyo, app)  -> backups/plan_FECHA.zip
  2. Auditoría inicial                                            -> 25_auditar_consistencia.py
  3. Hojas C3D de los modelos pendientes (repara dibujos)         -> 24_bajar_hojas_bom.py @lista --reparar
  4. Fotos de los códigos nuevos                                  -> 19_bajar_fotos_modelo.py @lista
  5. Reconciliar fotos huérfanas (informa, luego pregunta)        -> 26_reconciliar_fotos.py [--aplicar]
  6. Limpiar el checkpoint del scraper del árbol                  -> parchar_06.py --limpiar
  7. Auditoría final y comparación antes/después

USO (desde la carpeta del proyecto, con la app cerrada):
  python ejecutar_plan.py                 # pide confirmación en los pasos delicados
  python ejecutar_plan.py --auto          # sin preguntas (registra las fotos nuevas)
  python ejecutar_plan.py --desde 3       # reanuda desde el paso 3 (p. ej. tras refrescar cookies)

Si la sesión de Foton vence en el paso 3 o 4, el plan se detiene y te dice qué hacer:
  python 01_capturar_token.py   y luego   python ejecutar_plan.py --desde 3   (o --desde 4)
Lo ya descargado se salta solo, no se repite trabajo.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

RES = Path("resultados_epc")
AUD = RES / "auditoria"
LISTA = AUD / "vins_sin_hojas.txt"
COOKIES = Path("capturas/cookies.json")
HORAS_COOKIE_FRESCA = 8

SCRIPTS = ["24_bajar_hojas_bom.py", "19_bajar_fotos_modelo.py", "25_auditar_consistencia.py",
           "26_reconciliar_fotos.py", "parchar_06.py"]


def titulo(n, texto):
    print("\n" + "=" * 78)
    print(f" PASO {n}/7 — {texto}")
    print("=" * 78)


def preguntar(texto, auto):
    if auto:
        print(f"{texto} [s] (--auto)")
        return True
    try:
        return input(f"{texto} [s/N]: ").strip().lower() in ("s", "si", "sí", "y", "yes")
    except EOFError:      # sin consola interactiva: se toma como "no"
        return False


def correr(args):
    """Ejecuta un script mostrando su salida en vivo. Devuelve (código_de_salida, sesión_vencida)."""
    print(f"\n$ python {' '.join(args)}")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.Popen([sys.executable, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", env=env, bufsize=1)
    vencida = False
    for linea in p.stdout:
        print(linea, end="")
        bajo = linea.lower()
        if "vencida" in bajo and ("sesión" in bajo or "sesion" in bajo):
            vencida = True
    return p.wait(), vencida


def cookies_frescas():
    if not COOKIES.exists():
        return False, "no existe capturas/cookies.json"
    horas = (time.time() - COOKIES.stat().st_mtime) / 3600
    return horas <= HORAS_COOKIE_FRESCA, f"las cookies tienen {horas:.1f} h"


def veredicto(ruta):
    if not ruta.exists():
        return []
    lineas, dentro = [], False
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        if linea.startswith("6) VEREDICTO"):
            dentro = True
            continue
        if dentro and linea.strip()[:2].rstrip(".").isdigit():
            lineas.append(linea.strip())
    return lineas


# ----------------------------------------------------------------------------
def paso1_backup():
    titulo(1, "Copia de seguridad")
    carpeta = Path("backups")
    carpeta.mkdir(exist_ok=True)
    destino = carpeta / f"plan_{datetime.now():%Y%m%d_%H%M%S}.zip"
    candidatos = (list(RES.glob("foton_epc_maestro.db*")) + list(RES.glob("checkpoint_*")) +
                  [Path(x) for x in ("DATA_MAESTRA.xlsx", "modelo_Foton.xlsx", "app.py", "buscador.js", "hojas.js")] +
                  list(Path("templates").glob("*.html")) + list(Path("static").glob("*.js")) +
                  [Path(s) for s in SCRIPTS])
    n = 0
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for f in candidatos:
            if f.exists() and f.is_file():
                z.write(f, f.as_posix())
                n += 1
    print(f"  {n} archivos guardados en {destino} ({destino.stat().st_size / 1e6:.1f} MB)")
    print("  (las fotos y la carpeta c3d NO se copian: este plan no las borra)")
    return True


def paso2_auditoria_inicial():
    titulo(2, "Auditoría inicial")
    rc, _ = correr(["25_auditar_consistencia.py"])
    if rc == 0 and (AUD / "consistencia.txt").exists():
        shutil.copy(AUD / "consistencia.txt", AUD / "consistencia_antes.txt")
    return rc == 0


def hay_lista():
    if not LISTA.exists() or not LISTA.read_text(encoding="utf-8").strip():
        print(f"  [AVISO] {LISTA} no existe o está vacía: la auditoría no encontró modelos pendientes.")
        return False
    return True


def paso3_hojas(auto):
    titulo(3, "Hojas C3D de los modelos pendientes (con --reparar)")
    ok, motivo = cookies_frescas()
    print(f"  Sesión: {motivo}")
    if not ok and not preguntar("  Las cookies pueden estar vencidas. ¿Continuar igual?", auto):
        return "detener"
    if not hay_lista():
        return "saltado"
    rc, vencida = correr(["24_bajar_hojas_bom.py", f"@{LISTA.as_posix()}", "--reparar"])
    if vencida:
        return "sesion"
    return "ok" if rc == 0 else "error"


def paso4_fotos():
    titulo(4, "Fotos de los códigos nuevos")
    if not hay_lista():
        return "saltado"
    rc, vencida = correr(["19_bajar_fotos_modelo.py", f"@{LISTA.as_posix()}"])
    if vencida:
        return "sesion"
    return "ok" if rc == 0 else "error"


def paso5_fotos_huerfanas(auto):
    titulo(5, "Reconciliar fotos huérfanas (por contenido)")
    rc, _ = correr(["26_reconciliar_fotos.py"])
    if rc != 0:
        return "error"
    if preguntar("\n  ¿Registrar en la base las fotos NUEVAS? (hace copia de la base antes)", auto):
        rc, _ = correr(["26_reconciliar_fotos.py", "--aplicar"])
        return "ok" if rc == 0 else "error"
    print("  Omitido. Cuando quieras: python 26_reconciliar_fotos.py --aplicar")
    return "saltado"


def paso6_checkpoint():
    titulo(6, "Limpiar el checkpoint del scraper del árbol")
    if not Path("06_epc_scraper.py").exists():
        print("  [AVISO] No encuentro 06_epc_scraper.py en esta carpeta: se omite.")
        return "saltado"
    rc, _ = correr(["parchar_06.py", "--limpiar"])
    return "ok" if rc == 0 else "error"


def paso7_final():
    titulo(7, "Auditoría final y comparación")
    rc, _ = correr(["25_auditar_consistencia.py"])
    antes = veredicto(AUD / "consistencia_antes.txt")
    despues = veredicto(AUD / "consistencia.txt")
    print("\n" + "-" * 78)
    print(f" ANTES : {len(antes)} punto(s) pendiente(s)")
    for x in antes:
        print("   " + x[:160])
    print(f" DESPUÉS: {len(despues)} punto(s) pendiente(s)")
    for x in despues:
        print("   " + x[:160])
    return "ok" if rc == 0 else "error"


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto", action="store_true", help="sin preguntas")
    ap.add_argument("--desde", type=int, default=1, choices=range(1, 8), help="reanudar desde este paso (1-7)")
    args = ap.parse_args()

    faltan = [s for s in SCRIPTS if not Path(s).exists()]
    if faltan:
        sys.exit("[ERROR] Faltan estos archivos en la carpeta del proyecto: " + ", ".join(faltan))
    if not (RES / "foton_epc_maestro.db").exists():
        sys.exit("[ERROR] No encuentro resultados_epc/foton_epc_maestro.db. Ejecuta esto desde la carpeta del proyecto.")

    print("PLAN: 1 copia de seguridad · 2 auditoría · 3 hojas · 4 fotos · 5 reconciliar fotos · 6 checkpoint · 7 auditoría final")
    print("Cierra la app (python app.py) antes de seguir: la base se va a escribir.")
    if args.desde == 1 and not preguntar("¿Empezar?", args.auto):
        sys.exit("Cancelado.")

    resultados = {}
    pasos = [
        (1, lambda: "ok" if paso1_backup() else "error"),
        (2, lambda: "ok" if paso2_auditoria_inicial() else "error"),
        (3, lambda: paso3_hojas(args.auto)),
        (4, paso4_fotos),
        (5, lambda: paso5_fotos_huerfanas(args.auto)),
        (6, paso6_checkpoint),
        (7, paso7_final),
    ]
    for n, fn in pasos:
        if n < args.desde:
            continue
        estado = fn()
        resultados[n] = estado
        if estado == "sesion":
            print("\n" + "!" * 78)
            print(" La sesión de Foton venció. Lo ya descargado queda guardado.")
            print(f"   1) python 01_capturar_token.py     (inicia sesión y cierra el navegador)")
            print(f"   2) python ejecutar_plan.py --desde {n}")
            print("!" * 78)
            sys.exit(2)
        if estado in ("error", "detener"):
            print(f"\n  El paso {n} terminó con error. Revisa el mensaje de arriba.")
            if args.auto or not preguntar("  ¿Continuar con el siguiente paso de todos modos?", False):
                print(f"  Cuando lo corrijas: python ejecutar_plan.py --desde {n}")
                sys.exit(1)

    print("\n" + "=" * 78)
    print(" RESUMEN")
    nombres = {1: "Copia de seguridad", 2: "Auditoría inicial", 3: "Hojas C3D", 4: "Fotos nuevas",
               5: "Reconciliar fotos", 6: "Checkpoint", 7: "Auditoría final"}
    for n, e in resultados.items():
        print(f"   {n}. {nombres[n]:<20} {e}")
    print("=" * 78)
    print(" Siguiente: reinicia la app (python app.py) — el índice de búsqueda se reconstruye solo.")


if __name__ == "__main__":
    main()