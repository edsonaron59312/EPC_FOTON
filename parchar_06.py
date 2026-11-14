"""
Parche para 06_epc_scraper.py
=============================
Problema detectado: se tipeó el VIN LVAV2AVB8VE00117 (16 caracteres) en vez de
LVAV2AVB8VE001172 (17). El EPC respondió 'VIN does not exist', el árbol vino vacío
y el script lo dio igual por "completado", así que ese VIN quedaba saltado para siempre.

Qué hace este parche (con copia de seguridad 06_epc_scraper.py.bak):
  1. Un VIN con != 17 caracteres se salta con un aviso claro.
  2. globaldms busca por coincidencia PARCIAL: ahora se exige el VIN EXACTO y, si
     no hay, sugiere "¿Quisiste decir ...?".
  3. Un VIN que termina con 0 filas YA NO se marca como completado (queda como fallido).
  4. Revisa tu checkpoint: lista los VIN marcados como completados que no tienen filas.

USO (desde la carpeta del proyecto):
  python parchar_06.py            # aplica el parche y lista los falsos completados
  python parchar_06.py --limpiar  # además los quita de checkpoint_vins_completados.txt
"""

import json
import shutil
import sys
from pathlib import Path

ARCHIVO = Path("06_epc_scraper.py")
OK_TXT = Path("resultados_epc/checkpoint_vins_completados.txt")
FILAS = Path("resultados_epc/checkpoint_filas.jsonl")

HELPER = '''def _elegir_vin_exacto(items: list, vin: str):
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


class EpcClient:'''

CAMBIOS = [
    # (ancla, reemplazo)
    ("class EpcClient:", HELPER),
    ("        return items[0] if items else None",
     "        return _elegir_vin_exacto(items, vin)"),
    ('    filas_vin = []\n    print(f"  Resolviendo marca para {vin}...")',
     '    filas_vin = []\n'
     '    if len(vin) != 17:\n'
     '        print(f"  [SKIP] {vin}: tiene {len(vin)} caracteres y un VIN tiene 17 (¿falta algún dígito?)")\n'
     '        return 0, filas_vin\n'
     '    print(f"  Resolviendo marca para {vin}...")'),
    ("                marcar_vin_completado(vin)\n                ruta_individual = exportar_excel_individual(vin, filas_vin)",
     "                if filas_vin:\n"
     "                    marcar_vin_completado(vin)\n"
     "                else:\n"
     '                    guardar_vin_fallido(vin, "SIN_FILAS: VIN inexistente en EPC, incompleto o árbol vacío")\n'
     '                    print("  [AVISO] 0 filas: el VIN NO se marcó como completado (revisa que esté completo, 17 caracteres).")\n'
     "                ruta_individual = exportar_excel_individual(vin, filas_vin)"),
]


def aplicar():
    if not ARCHIVO.exists():
        sys.exit(f"[ERROR] No se encontró {ARCHIVO}. Ejecuta esto desde la carpeta del proyecto.")
    texto = ARCHIVO.read_text(encoding="utf-8")
    if "_elegir_vin_exacto" in texto:
        print("06_epc_scraper.py ya estaba parchado.")
        return
    for ancla, nuevo in CAMBIOS:
        if texto.count(ancla) != 1:
            sys.exit(f"[ERROR] No se pudo aplicar el parche: no encontré (o hay varias) esta línea:\n{ancla!r}\n"
                     f"Tu 06 es distinto al esperado; no se modificó nada.")
        texto = texto.replace(ancla, nuevo)
    shutil.copy(ARCHIVO, str(ARCHIVO) + ".bak")
    ARCHIVO.write_text(texto, encoding="utf-8")
    print(f"[OK] Parche aplicado. Copia de seguridad: {ARCHIVO}.bak")


def revisar(limpiar: bool):
    if not OK_TXT.exists():
        print("No hay checkpoint de VIN completados.")
        return
    completados = [v.strip() for v in OK_TXT.read_text(encoding="utf-8").splitlines() if v.strip()]
    con_filas = set()
    if FILAS.exists():
        for linea in FILAS.read_text(encoding="utf-8").splitlines():
            try:
                fila = json.loads(linea)
            except ValueError:
                continue
            if fila.get("Código Parte"):
                con_filas.add(fila.get("VIN", ""))
    falsos = [v for v in completados if v not in con_filas]
    print(f"\nVIN marcados como completados: {len(set(completados))} | sin ninguna pieza: {len(set(falsos))}")
    for v in sorted(set(falsos)):
        print(f"   - {v}  ({len(v)} caracteres)")
    if falsos and limpiar:
        shutil.copy(OK_TXT, str(OK_TXT) + ".bak")
        OK_TXT.write_text("\n".join(v for v in completados if v in con_filas) + "\n", encoding="utf-8")
        print("[OK] Quitados de checkpoint_vins_completados.txt (copia: .bak). Se reintentarán si vuelves a correrlos.")
    elif falsos:
        print("Para quitarlos del checkpoint: python parchar_06.py --limpiar")


if __name__ == "__main__":
    aplicar()
    revisar("--limpiar" in sys.argv)