"""
FOTON EPC - Capturador de HOJAS (dropdown) y TABLA DE PARTES
============================================================
Diferencia con el capturador anterior: guarda el cuerpo de TODA respuesta
no estática, sea JSON, XML o texto (el anterior solo guardaba JSON, y la
tabla de partes puede venir como XML). Los .svg solo se registran por URL.

PASOS (hazlos en este orden y anota cuál hiciste en cada momento):
  1. Parts Order -> EPC Preview -> Search option VIN -> pega el VIN -> Search
  2. Clic en la rama "Transmission(171)"            (carga hojas + tabla)
  3. Abre el dropdown y elige 3 hojas distintas      (ej. Front housing, Gear Assembly_1, Shift system)
  4. Desmarca y vuelve a marcar el checkbox 完整表
  5. Clic en un hijo de la rama, ej. "TCU support"
  6. Clic en una fila de la tabla derecha
  7. PARA FOTOS: selecciona la fila del ensamble (ej. Front Bumper Assembly) y abre
     "parts photo inquires" hasta que se vean las fotos (las URL .jpg/.png quedan
     registradas en el resumen, sin descargar el cuerpo)
  8. Cierra el navegador

Salida: capturas_hojas/
  resumen_hojas.json     -> todas las llamadas en orden (url, método, body, status, content-type)
  resp_XXX.txt           -> cuerpo de cada respuesta de texto
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from playwright.async_api import async_playwright

COOKIES_FILE = Path("capturas/cookies.json")
OUT = Path("capturas_hojas")
OUT.mkdir(exist_ok=True)
URL_HOME = "https://globaldms.foton.com.cn/Home.aspx"

EXT_IGNORAR = (".js", ".css", ".ico", ".woff", ".woff2", ".ttf")
EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".gif")
RUIDO_IMAGEN = ("/icons/", "/images/", "/img/", "/skin", "/theme")
MAX_BYTES = 3_000_000

registro: list[dict] = []


async def main():
    if not COOKIES_FILE.exists():
        raise SystemExit(f"[ERROR] No existe {COOKIES_FILE}. Corre 01_capturar_token.py")
    cookies = json.loads(COOKIES_FILE.read_text(encoding="utf-8"))

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context(viewport={"width": 1700, "height": 950}, ignore_https_errors=True)
        await context.add_cookies(cookies)
        page = await context.new_page()

        async def on_response(response):
            url = response.url
            base = url.lower().split("?")[0]
            if base.endswith(EXT_IGNORAR):
                return
            es_imagen = base.endswith(EXT_IMAGEN)
            if es_imagen and any(r in base for r in RUIDO_IMAGEN):
                return  # íconos de la interfaz
            req = response.request
            n = len(registro) + 1
            item = {
                "n": n, "t": datetime.now().strftime("%H:%M:%S"),
                "method": req.method, "url": url, "status": response.status,
                "content_type": response.headers.get("content-type", ""),
                "post_data": req.post_data, "archivo": None,
            }
            if not base.endswith(".svg") and not es_imagen:
                try:
                    cuerpo = await response.body()
                    if len(cuerpo) <= MAX_BYTES:
                        f = OUT / f"resp_{n:03d}.txt"
                        f.write_text(cuerpo.decode("utf-8", errors="replace"), encoding="utf-8")
                        item["archivo"] = f.name
                        item["bytes"] = len(cuerpo)
                except Exception:
                    pass
            registro.append(item)
            print(f"  [{n:03d}] {req.method} {response.status} {url[:110]}")

        page.on("response", on_response)
        # El servidor chino a veces tarda >30 s en cargar: se espera solo al primer byte
        # y, si igual vence, NO se aborta: el navegador queda abierto para que sigas a mano.
        page.set_default_navigation_timeout(180_000)
        try:
            await page.goto(URL_HOME, wait_until="commit", timeout=180_000)
        except Exception as e:
            print(f"  [aviso] la página tardó en cargar ({type(e).__name__}). "
                  f"El navegador sigue abierto: espera, o recarga con F5, y continúa con los pasos.")
        try:
            await page.wait_for_event("close", timeout=900_000)
        except Exception:
            pass
        await browser.close()

    (OUT / "resumen_hojas.json").write_text(json.dumps(registro, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[OK] {len(registro)} llamadas guardadas en {OUT}/")
    print("Comparte resumen_hojas.json y los resp_XXX.txt de las llamadas hechas en los pasos 2 a 6.")


if __name__ == "__main__":
    asyncio.run(main())