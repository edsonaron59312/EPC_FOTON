"""
FOTON DMS - Capturador de Cookies de Sesión y Explorador de API
==============================================================
Paso 1: Abre el navegador, inicia sesión manualmente y captura las cookies.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from playwright.async_api import async_playwright

URL_LOGIN = "https://globaldms.foton.com.cn/Login.aspx?ReturnUrl=%2fHome.aspx#/Home"
OUTPUT_DIR = Path("capturas")
OUTPUT_DIR.mkdir(exist_ok=True)

KEYWORDS_API = ["parts", "Parts", "search", "Search", "stock", "price", "Price", "part"]
captured_requests = []

def es_llamada_interesante(url: str) -> bool:
    url_lower = url.lower()
    es_api = any(k.lower() in url_lower for k in KEYWORDS_API)
    no_es_estatico = not any(ext in url_lower for ext in [".js", ".css", ".png", ".jpg", ".ico", ".woff", ".svg"])
    return es_api and no_es_estatico

async def main():
    print("=" * 60)
    print("FOTON DMS - Capturador de Cookies y API")
    print("=" * 60)
    print("\n Abriendo navegador...")
    print(" Instrucciones:")
    print("   1. Inicia sesión con tu cuenta PEDB01")
    print("   2. Ve a Parts Order → Parts Search")
    print("   3. Selecciona una División (ej. Heavy Duty Commercial Vehicle)")
    print("   4. Ingresa UN código de parte y haz clic en Search")
    print("   5. Cuando veas los resultados en pantalla, CIERRA el navegador")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, args=["--start-maximized"])
        context = await browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
        page = await context.new_page()

        async def handle_request(request):
            url = request.url
            method = request.method
            if es_llamada_interesante(url) and method in ("GET", "POST"):
                captured_requests.append({
                    "timestamp": datetime.now().isoformat(),
                    "method": method,
                    "url": url,
                    "headers": dict(request.headers),
                    "body": request.post_data
                })
                print(f" CAPTURADA: {method} {url[:90]}")

        async def handle_response(response):
            url = response.url
            if es_llamada_interesante(url):
                try:
                    body = await response.body()
                    data = json.loads(body)
                    fname = OUTPUT_DIR / f"response_{len(captured_requests):03d}.json"
                    with open(fname, "w", encoding="utf-8") as f:
                        json.dump({"url": url, "status": response.status, "data": data}, f, ensure_ascii=False, indent=2)
                except:
                    pass

        page.on("request", handle_request)
        page.on("response", handle_response)

        await page.goto(URL_LOGIN, wait_until="domcontentloaded")

        try:
            # Esperar a que el usuario cierre el navegador de forma manual
            await page.wait_for_event("close", timeout=300_000)
        except:
            pass

        # GUARDAR COOKIES JUSTO ANTES DE DESTRUIR EL CONTEXTO
        cookies = await context.cookies()
        cookies_file = OUTPUT_DIR / "cookies.json"
        with open(cookies_file, "w", encoding="utf-8") as f:
            json.dump(cookies, f, ensure_ascii=False, indent=2)
        print(f"\n COOKIES GUARDADAS en: {cookies_file}")

        await browser.close()

    if captured_requests:
        summary_file = OUTPUT_DIR / "resumen_captura.json"
        with open(summary_file, "w", encoding="utf-8") as f:
            json.dump(captured_requests, f, ensure_ascii=False, indent=2)
        print(f" Resumen guardado en: {summary_file}")
        print("\n  Próximo paso: ejecutar la consulta masiva (Paso 2)")


if __name__ == "__main__":
    asyncio.run(main())