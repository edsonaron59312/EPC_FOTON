"""
subir_media_a_supabase.py — Cargador optimizado hacia Supabase Storage (dentro del 1 GB gratis).

Qué hace:
  1. Crea automáticamente el bucket público 'foton-epc' en tu proyecto Supabase.
  2. Convierte y deduplica las ~30,520 fotos únicas a WebP (calidad 80, máx 1280px) -> ~450 MB.
  3. Comprime los 3,404 planos vectoriales SVG de c3d/ con gzip (.svg.gz) -> ~380 MB.
  4. Sube en paralelo con reintentos y checkpoint ('supabase_storage_checkpoint.txt') para reanudar
     sin repetir archivos si se corta internet.

Configuración requerida en .env:
  SUPABASE_URL=https://optegeuofsgchrsqanxz.supabase.co
  SUPABASE_SERVICE_ROLE_KEY=<TU_SERVICE_ROLE_OR_SECRET_KEY>
  SUPABASE_STORAGE_BUCKET=foton-epc
"""
from __future__ import annotations
import base64
import gzip
import io
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from dotenv import load_dotenv
import httpx
from PIL import Image

load_dotenv()

BASE = Path(__file__).resolve().parent
RESULTADOS_DIR = BASE / "resultados_epc"
CHECKPOINT_FILE = BASE / "supabase_storage_checkpoint.txt"

WORKERS = 16
WEBP_QUALITY = 74
MAX_DIM_FOTO = 960
MAX_DIM_SVG_IMG = 1800
SOLO_C3D = "--solo-c3d" in sys.argv
SOLO_FOTOS = "--solo-fotos" in sys.argv

_PAT_B64_IMG = re.compile(r"data:image/(?:png|jpeg|jpg|bmp);base64,([A-Za-z0-9+/=\s]+)", re.I)


def _optimizar_svg_con_base64(raw_bytes: bytes) -> bytes:
    """Convierte mapas de bits PNG/BMP gigantes incrustados en base64 dentro del SVG a WebP ligero."""
    texto = raw_bytes.decode("utf-8", errors="ignore")
    if "base64," not in texto:
        return gzip.compress(raw_bytes, compresslevel=6)

    def _reemplazar(m: re.Match) -> str:
        try:
            img_bytes = base64.b64decode(m.group(1))
            with Image.open(io.BytesIO(img_bytes)) as im:
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA")
                if max(im.size) > MAX_DIM_SVG_IMG:
                    im.thumbnail((MAX_DIM_SVG_IMG, MAX_DIM_SVG_IMG), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                im.save(out, format="WEBP", quality=75, method=4)
                return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode("ascii")
        except Exception:
            return m.group(0)

    optimizado = _PAT_B64_IMG.sub(_reemplazar, texto).encode("utf-8")
    return gzip.compress(optimizado, compresslevel=6)


def _detectar_supabase_url() -> str:
    explicit = os.environ.get("SUPABASE_URL", "").strip().strip('"').rstrip("/")
    if explicit:
        return explicit
    supa_db = os.environ.get("SUPABASE_DATABASE_URL", "").strip()
    m = re.search(r"postgres\.([a-z0-9]{15,30})", supa_db)
    if m:
        return f"https://{m.group(1)}.supabase.co"
    return ""


SUPABASE_URL = _detectar_supabase_url()
SERVICE_KEY = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip().strip('"')
BUCKET = (os.environ.get("SUPABASE_STORAGE_BUCKET") or "foton-epc").strip().strip('"')

if not SUPABASE_URL or not SERVICE_KEY:
    print("=" * 74)
    print("[FALTA CONFIGURAR SUPABASE STORAGE EN .env]")
    print("Ve a Supabase -> Project Settings -> API Keys y copia la 'service_role' (o Secret key).")
    print("Agrega estas líneas a tu archivo .env:\n")
    print(f"SUPABASE_URL={SUPABASE_URL or 'https://optegeuofsgchrsqanxz.supabase.co'}")
    print("SUPABASE_SERVICE_ROLE_KEY=eyJhbGciOi...")
    print(f"SUPABASE_STORAGE_BUCKET={BUCKET}")
    print("=" * 74)
    sys.exit(1)

HEADERS = {
    "apikey": SERVICE_KEY,
    "Authorization": f"Bearer {SERVICE_KEY}",
}

client = httpx.Client(
    base_url=f"{SUPABASE_URL}/storage/v1",
    headers=HEADERS,
    timeout=45.0,
    limits=httpx.Limits(max_connections=WORKERS + 8, max_keepalive_connections=WORKERS),
)

print(f"[1/3] Verificando/creando bucket público '{BUCKET}' en Supabase Storage...", flush=True)
r_b = client.get(f"/bucket/{BUCKET}")
if r_b.status_code == 200:
    print(f"      Bucket '{BUCKET}' listo.", flush=True)
else:
    r_cr = client.post("/bucket", json={"id": BUCKET, "name": BUCKET, "public": True})
    if r_cr.status_code in (200, 201):
        print(f"      Bucket '{BUCKET}' creado como público.", flush=True)
    else:
        print(f"[ERROR] No se pudo crear el bucket '{BUCKET}': {r_cr.status_code} {r_cr.text}")
        sys.exit(1)

ya_subidos: set[str] = set()
if CHECKPOINT_FILE.exists():
    ya_subidos = {line.strip() for line in CHECKPOINT_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    print(f"      Checkpoint detectado: {len(ya_subidos):,} archivos ya subidos previamente.", flush=True)

print("[2/3] Escaneando y deduplicando archivos en resultados_epc/...", flush=True)
tareas: list[tuple[Path, str, str]] = []  # (ruta_local, storage_key, modo: 'gzip'|'webp')

if not SOLO_FOTOS and (RESULTADOS_DIR / "c3d").exists():
    for f in (RESULTADOS_DIR / "c3d").rglob("*"):
        if f.is_file() and f.suffix.lower() == ".svg":
            rel = f.relative_to(RESULTADOS_DIR).as_posix() + ".gz"
            if rel not in ya_subidos:
                tareas.append((f, rel, "gzip"))

if not SOLO_C3D and (RESULTADOS_DIR / "fotos_partes").exists():
    vistos_stem: set[str] = set()
    for f in (RESULTADOS_DIR / "fotos_partes").rglob("*"):
        if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            stem = f.stem
            if stem in vistos_stem:
                continue
            vistos_stem.add(stem)
            key = f"fotos_unicas/{stem}.webp"
            if key not in ya_subidos:
                tareas.append((f, key, "webp"))

if not tareas:
    print("\n¡Todo está al día! No hay archivos pendientes por subir a Supabase Storage.")
    sys.exit(0)

print(f"      Archivos pendientes: {len(tareas):,} (SVG.gz + fotos WebP optimizadas)", flush=True)


def procesar_y_subir(tarea: tuple[Path, str, str]) -> tuple[str, int]:
    ruta, key, modo = tarea
    if modo == "gzip":
        payload = _optimizar_svg_con_base64(ruta.read_bytes())
        ctype = "application/gzip"
    else:
        with Image.open(ruta) as img:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            if max(img.size) > MAX_DIM_FOTO:
                img.thumbnail((MAX_DIM_FOTO, MAX_DIM_FOTO), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="WEBP", quality=WEBP_QUALITY, method=4)
            payload = buf.getvalue()
        ctype = "image/webp"

    for intento in range(1, 5):
        try:
            r = client.post(
                f"/object/{BUCKET}/{key}",
                content=payload,
                headers={
                    "Content-Type": ctype,
                    "x-upsert": "true",
                    "Cache-Control": "public, max-age=31536000",
                },
            )
            if r.status_code in (200, 201):
                return key, len(payload)
            if r.status_code == 413 or "quota" in r.text.lower():
                raise RuntimeError(f"Límite de cuota/tamaño ({r.status_code}): {r.text}")
            if intento == 4:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text}")
        except Exception:
            if intento == 4:
                raise
            time.sleep(2 * intento)
    return key, len(payload)


print(f"[3/3] Subiendo en paralelo ({WORKERS} hilos) a Supabase Storage...", flush=True)
lock_chk = threading.Lock()
subidos_ok = 0
errores = 0
bytes_enviados = 0
t0 = time.time()

with open(CHECKPOINT_FILE, "a", encoding="utf-8") as chk_fp, ThreadPoolExecutor(max_workers=WORKERS) as executor:
    futuros = {executor.submit(procesar_y_subir, t): t[1] for t in tareas}
    for fut in as_completed(futuros):
        key_actual = futuros[fut]
        try:
            k, nbytes = fut.result()
            with lock_chk:
                chk_fp.write(k + "\n")
                subidos_ok += 1
                bytes_enviados += nbytes
                if subidos_ok % 250 == 0 or subidos_ok == len(tareas):
                    chk_fp.flush()
                    trans = max(0.1, time.time() - t0)
                    rate = subidos_ok / trans
                    restantes = len(tareas) - subidos_ok
                    eta_min = (restantes / rate) / 60 if rate > 0 else 0
                    mb_env = bytes_enviados / (1024 * 1024)
                    pct = (subidos_ok / len(tareas)) * 100
                    print(
                        f"  -> [{pct:5.1f}%] {subidos_ok:,}/{len(tareas):,} subidos "
                        f"({mb_env:,.1f} MB en Supabase · {rate:.1f} arch/s · ETA ~{eta_min:.1f} min)",
                        flush=True,
                    )
        except Exception as e:
            errores += 1
            print(f"  [ERROR] {key_actual}: {e}", flush=True)

print("\n" + "=" * 74)
print(f"¡Subida finalizada! Subidos: {subidos_ok:,} · Errores: {errores} · Total en Supabase: {bytes_enviados / (1024*1024):,.1f} MB")
print("=" * 74)
