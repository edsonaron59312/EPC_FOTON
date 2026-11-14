"""
FOTON DMS - Capturador EXPLORATORIO del módulo EPC
====================================================
Captura el tráfico de red mientras navegas en EPC Preview
para mapear los endpoints de diagramas, árbol y piezas.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

COOKIES_FILE = Path("capturas/cookies.json")
OUTPUT_DIR = Path("capturas_epc")
OUTPUT_DIR.mkdir(exist_ok=True)

URL_HOME = "https://globaldms.foton.com.cn/Home.aspx"

# Extensiones estáticas a ignorar en el logger
EXT_IGNORAR = [".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".svg", ".ttf"]

captured_requests = []


def es_estatico(url: str) -> bool:
    url_lower = url.lower().split("?")[0]
    return any(url_lower.endswith(ext) for ext in EXT_IGNORAR)


def leer_cookies() -> list:
    if not COOKIES_FILE.exists():
        print(f"\n  [ERROR] No se encontró {COOKIES_FILE}. Corre primero 01_capturar_token.py\n")
        raise SystemExit(1)
    with open(COOKIES_FILE, encoding="utf-8") as f:
        return json.load(f)


async def main():
    print("=" * 70)
    print("FOTON DMS - Capturador EXPLORATORIO del módulo EPC")
    print("=" * 70)
    print("\n  Instrucciones:")
    print("   1. El navegador abrirá ya logueado con tus cookies.")
    print("   2. Ve a: Parts Order -> EPC Preview.")
    print("   3. Ingresa un VIN y dale Search.")
    print("   4. Expande 2-3 ramas del árbol (ej. 'chassis', 'Four assembly').")
    print("   5. Haz clic en un subgrupo/nodo hoja para cargar el plano/diagrama.")
    print("   6. Si hay puntos/números clicables sobre el plano, haz clic en 2-3.")
    print("   7. Cierra la ventana del navegador cuando termines para guardar el reporte.\n")

    cookies_raw = leer_cookies()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context(
            viewport={"width": 1600, "height": 950},
            ignore_https_errors=True,
        )
        await context.add_cookies(cookies_raw)
        page = await context.new_page()

        async def handle_request(request):
            url = request.url
            method = request.method
            if es_estatico(url) or method not in ("GET", "POST"):
                return
            captured_requests.append({
                "timestamp": datetime.now().isoformat(),
                "method": method,
                "url": url,
                "headers": dict(request.headers),
                "body": request.post_data,
            })
            print(f"  CAPTURADA: {method} {url[:100]}")

        async def handle_response(response):
            url = response.url
            if es_estatico(url):
                return
            try:
                body = await response.body()
                data = json.loads(body)
                idx = len(captured_requests)
                fname = OUTPUT_DIR / f"response_{idx:03d}.json"
                with open(fname, "w", encoding="utf-8") as f:
                    json.dump(
                        {"url": url, "status": response.status, "data": data},
                        f, ensure_ascii=False, indent=2
                    )
            except Exception:
                pass  # Si la respuesta no es JSON (imágenes, xml plano, etc.), se omite

        page.on("request", handle_request)
        page.on("response", handle_response)

        print("  Conectando con el servidor FOTON (esperando respuesta inicial)...")
        try:
            # wait_until='commit' evita el timeout de 30s al no esperar que cargue todo el DOM pesado
            await page.goto(URL_HOME, wait_until="commit", timeout=90_000)
            print("  Conexión establecida. La ventana está lista para navegar.")
        except PlaywrightTimeoutError:
            print("  [AVISO] El servidor tardó más de 90s en responder, pero el navegador continuará abierto.")
            print("          Si la pantalla queda en blanco, recarga manualmente (F5) en la ventana.")
        except Exception as e:
            print(f"  [AVISO de red]: {e}. La sesión continuará activa.")

        try:
            # Mantiene el script esperando hasta que cierres la ventana manualmente
            await page.wait_for_event("close", timeout=900_000)
        except Exception:
            pass

        await browser.close()

    if captured_requests:
        resumen = OUTPUT_DIR / "resumen_epc.json"
        with open(resumen, "w", encoding="utf-8") as f:
            json.dump(captured_requests, f, ensure_ascii=False, indent=2)
        print(f"\n  [OK] {len(captured_requests)} llamadas capturadas con éxito.")
        print(f"  Resumen: {resumen}")
        print(f"  Respuestas JSON individuales guardadas en: {OUTPUT_DIR}/response_XXX.json")
    else:
        print("\n  No se capturó tráfico nuevo. Si la sesión expiró, ejecuta primero: python 01_capturar_token.py")


if __name__ == "__main__":
    asyncio.run(main())