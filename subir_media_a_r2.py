"""
subir_media_a_r2.py — Cargador multihilo resiliente hacia Cloudflare R2 (10 GB gratis, $0 egress).

Características:
  - Sube las 30,520 fotografías ORIGINALES deduplicadas por nombre a 'fotos_unicas/<archivo>'
    (evita subir 40,000+ copias repetidas entre carpetas de modelos, ahorrando ~2.45 GB sin perder calidad).
  - Sube todos los planos vectoriales SVG y XML de 'c3d/<carpeta>/<archivo>' (con compresión gzip HTTP
    sin pérdida para subir 8x más rápido y ahorrar ~3.1 GB en tu cuota de 10 GB; usa --sin-gzip si prefieres crudo).
  - Guarda progreso en tiempo real en 'r2_checkpoint.txt': si se corta internet o cierras la ventana,
    vuelve a ejecutar 'python subir_media_a_r2.py' y retomará exactamente donde quedó.

Configuración requerida en .env:
  R2_ENDPOINT_URL=https://<TU_ACCOUNT_ID>.r2.cloudflarestorage.com
  R2_ACCESS_KEY_ID=<TU_ACCESS_KEY_ID>
  R2_SECRET_ACCESS_KEY=<TU_SECRET_ACCESS_KEY>
  R2_BUCKET_NAME=foton-epc
  # Opcional (recomendado para máxima velocidad CDN sin firmas):
  R2_PUBLIC_URL=https://pub-xxxxxxxxxxxxxxxx.r2.dev
"""
from __future__ import annotations
import gzip
import mimetypes
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import boto3
from botocore.config import Config
from dotenv import load_dotenv

load_dotenv()

BASE = Path(__file__).resolve().parent
RESULTADOS_DIR = BASE / "resultados_epc"
CHECKPOINT_FILE = BASE / "r2_checkpoint.txt"

USAR_GZIP_TEXTO = "--sin-gzip" not in sys.argv
SOLO_C3D = "--solo-c3d" in sys.argv
SOLO_FOTOS = "--solo-fotos" in sys.argv
WORKERS = 24

ENDPOINT = (os.environ.get("R2_ENDPOINT_URL") or "").strip().strip('"')
ACCESS_KEY = (os.environ.get("R2_ACCESS_KEY_ID") or "").strip().strip('"')
SECRET_KEY = (os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip().strip('"')
BUCKET = (os.environ.get("R2_BUCKET_NAME") or "foton-epc").strip().strip('"')

if not (ENDPOINT and ACCESS_KEY and SECRET_KEY):
    print("=" * 72)
    print("[FALTA CONFIGURAR CLOUDFLARE R2 EN .env]")
    print("Agrega estas líneas en tu archivo .env y vuelve a ejecutar el script:\n")
    print("R2_ENDPOINT_URL=https://<TU_ACCOUNT_ID>.r2.cloudflarestorage.com")
    print("R2_ACCESS_KEY_ID=<TU_R2_ACCESS_KEY_ID>")
    print("R2_SECRET_ACCESS_KEY=<TU_R2_SECRET_ACCESS_KEY>")
    print("R2_BUCKET_NAME=foton-epc")
    print("=" * 72)
    sys.exit(1)

s3 = boto3.client(
    "s3",
    endpoint_url=ENDPOINT,
    aws_access_key_id=ACCESS_KEY,
    aws_secret_access_key=SECRET_KEY,
    region_name="auto",
    config=Config(
        s3={"addressing_style": "path"},
        signature_version="s3v4",
        max_pool_connections=WORKERS + 8,
        retries={"max_attempts": 4, "mode": "standard"},
    ),
)

print(f"[1/3] Verificando conexión con Cloudflare R2 (bucket: '{BUCKET}')...", flush=True)
try:
    s3.head_bucket(Bucket=BUCKET)
    print(f"      Bucket '{BUCKET}' accesible y listo.", flush=True)
except Exception:
    try:
        s3.create_bucket(Bucket=BUCKET)
        print(f"      Bucket '{BUCKET}' creado automáticamente en Cloudflare R2.", flush=True)
    except Exception as err_b:
        print(f"[ERROR] No se pudo acceder ni crear el bucket '{BUCKET}': {err_b}")
        sys.exit(1)

ya_subidos: set[str] = set()
if CHECKPOINT_FILE.exists():
    ya_subidos = {line.strip() for line in CHECKPOINT_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    print(f"      Checkpoint detectado: {len(ya_subidos):,} archivos ya subidos previamente.", flush=True)

print("[2/3] Escaneando y deduplicando archivos locales en resultados_epc/...", flush=True)
tareas: list[tuple[Path, str, bool]] = []  # (ruta_local, s3_key, comprimir_gzip)

# A. Planos vectoriales C3D (.svg y .xml)
if not SOLO_FOTOS and (RESULTADOS_DIR / "c3d").exists():
    for f in (RESULTADOS_DIR / "c3d").rglob("*"):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext in (".svg", ".xml"):
            rel = f.relative_to(RESULTADOS_DIR).as_posix()  # c3d/<carpeta>/<archivo>
            if rel not in ya_subidos:
                tareas.append((f, rel, USAR_GZIP_TEXTO))

# B. Fotografías originales deduplicadas por nombre -> fotos_unicas/<nombre>
if not SOLO_C3D and (RESULTADOS_DIR / "fotos_partes").exists():
    vistas_nombre: set[str] = set()
    for f in (RESULTADOS_DIR / "fotos_partes").rglob("*"):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            if f.name in vistas_nombre:
                continue
            vistas_nombre.add(f.name)
            key = f"fotos_unicas/{f.name}"
            if key not in ya_subidos:
                tareas.append((f, key, False))

if not tareas:
    print("\n¡Todo está al día! No hay archivos pendientes por subir a Cloudflare R2.")
    sys.exit(0)

peso_bruto_mb = sum(t[0].stat().st_size for t in tareas) / (1024 * 1024)
print(f"      Archivos pendientes por subir: {len(tareas):,} ({peso_bruto_mb:,.1f} MB en disco local)", flush=True)
if USAR_GZIP_TEXTO:
    print("      Nota: los archivos .svg/.xml se enviarán con Content-Encoding: gzip (100% sin pérdida, ~8x menos peso).", flush=True)


def content_type_para(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".svg":
        return "image/svg+xml"
    if ext == ".xml":
        return "application/xml"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    if ext == ".bmp":
        return "image/bmp"
    guess, _ = mimetypes.guess_type(path.name)
    return guess or "application/octet-stream"


def subir_item(tarea: tuple[Path, str, bool]) -> tuple[str, int]:
    ruta, key, usar_gz = tarea
    ctype = content_type_para(ruta)
    cache_hdr = "public, max-age=31536000, immutable"

    for intento in range(1, 5):
        try:
            if usar_gz:
                raw = ruta.read_bytes()
                gz_bytes = gzip.compress(raw, compresslevel=6)
                s3.put_object(
                    Bucket=BUCKET,
                    Key=key,
                    Body=gz_bytes,
                    ContentType=ctype,
                    ContentEncoding="gzip",
                    CacheControl=cache_hdr,
                )
                return key, len(gz_bytes)
            else:
                s3.upload_file(
                    str(ruta),
                    BUCKET,
                    key,
                    ExtraArgs={"ContentType": ctype, "CacheControl": cache_hdr},
                )
                return key, ruta.stat().st_size
        except Exception as err:
            if intento == 4:
                raise
            time.sleep(2 * intento)
    return key, 0


print(f"[3/3] Iniciando subida paralela ({WORKERS} hilos) a Cloudflare R2...", flush=True)
lock_chk = threading.Lock()
subidos_ok = 0
errores = 0
bytes_enviados = 0
t0 = time.time()

with open(CHECKPOINT_FILE, "a", encoding="utf-8") as chk_fp, ThreadPoolExecutor(max_workers=WORKERS) as executor:
    futuros = {executor.submit(subir_item, t): t[1] for t in tareas}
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
                        f"({mb_env:,.1f} MB transferidos · {rate:.1f} arch/s · ETA ~{eta_min:.1f} min)",
                        flush=True,
                    )
        except Exception as e:
            errores += 1
            print(f"  [ERROR] {key_actual}: {e}", flush=True)

print("\n" + "=" * 72)
print(f"¡Proceso finalizado! Subidos: {subidos_ok:,} · Errores: {errores} · Peso real en R2: {bytes_enviados / (1024*1024):,.1f} MB")
if errores > 0:
    print("Puedes volver a ejecutar 'python subir_media_a_r2.py' para reintentar únicamente los pendientes.")
print("=" * 72)
