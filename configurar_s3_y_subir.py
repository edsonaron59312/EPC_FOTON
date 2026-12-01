import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import boto3
from botocore.config import Config
from dotenv import load_dotenv

load_dotenv()

BASE = Path(__file__).resolve().parent

# =========================================================================
# 1. ACTUALIZAR requirements.txt Y app.py PARA NEON CLOUD (DB + S3)
# =========================================================================
req_path = BASE / "requirements.txt"
if req_path.exists():
    req_txt = req_path.read_text(encoding="utf-8")
    if "boto3" not in req_txt:
        req_path.write_text(req_txt.rstrip() + "\nboto3==1.35.0\n", encoding="utf-8")
        print("[OK] boto3 agregado a requirements.txt")

app_path = BASE / "app.py"
if app_path.exists():
    code = app_path.read_text(encoding="utf-8")

    # Conectar pool de PostgreSQL a NEON_DATABASE_URL si existe
    old_pool = "pg_pool = psycopg2.pool.ThreadedConnectionPool(minconn=2, maxconn=25, **PG_CONFIG)"
    new_pool = """_db_url = (os.environ.get("NEON_DATABASE_URL") or os.environ.get("DATABASE_URL") or "").strip().strip('"')
if _db_url:
    _db_url = _db_url.replace("&channel_binding=require", "")
    pg_pool = psycopg2.pool.ThreadedConnectionPool(minconn=1, maxconn=15, dsn=_db_url)
else:
    pg_pool = psycopg2.pool.ThreadedConnectionPool(minconn=2, maxconn=25, **PG_CONFIG)"""

    if old_pool in code:
        code = code.replace(old_pool, new_pool, 1)
        print("[OK] app.py: soporte NEON_DATABASE_URL activado.")

    # Conectar rutas /diagramas, /c3d y /fotos a Neon S3
    s3_block = '''# ============================================================================
# CLIENTE S3 NATIVO PARA NEON OBJECT STORAGE (24/7 SIN PC LOCAL)
# ============================================================================
import boto3
from botocore.config import Config as BotoConfig
from flask import redirect, Response

_s3_client = None
S3_BUCKET = os.environ.get("S3_BUCKET_NAME", "assets").strip().strip('"')

def get_s3_client():
    global _s3_client
    if _s3_client is None:
        ep = os.environ.get("AWS_ENDPOINT_URL_S3", "").strip().strip('"')
        ak = os.environ.get("AWS_ACCESS_KEY_ID", "").strip().strip('"')
        sk = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip().strip('"')
        reg = os.environ.get("AWS_REGION", "us-east-1").strip().strip('"')
        if ep and ak and sk:
            _s3_client = boto3.client(
                "s3",
                endpoint_url=ep,
                aws_access_key_id=ak,
                aws_secret_access_key=sk,
                region_name=reg,
                config=BotoConfig(s3={"addressing_style": "path"}, signature_version="s3v4"),
            )
    return _s3_client


@app.route('/diagramas/<path:subpath>')
def serve_diagrama(subpath):
    target = DIAGRAMAS_DIR / subpath
    if target.exists() and target.is_file():
        return send_from_directory(target.parent, target.name)
    s3 = get_s3_client()
    if s3:
        url = s3.generate_presigned_url("get_object", Params={"Bucket": S3_BUCKET, "Key": f"diagramas/{subpath}"}, ExpiresIn=86400)
        return redirect(url)
    return jsonify({"error": "Diagrama no encontrado", "ruta": subpath}), 404


@app.route('/c3d/<path:subpath>')
def serve_c3d(subpath):
    target = C3D_DIR / subpath
    if target.exists() and target.is_file():
        return send_from_directory(target.parent, target.name)
    s3 = get_s3_client()
    if s3:
        try:
            obj = s3.get_object(Bucket=S3_BUCKET, Key=f"c3d/{subpath}")
            contenido = obj["Body"].read()
            mimetype = "image/svg+xml" if subpath.lower().endswith(".svg") else "application/xml"
            return Response(contenido, mimetype=mimetype, headers={"Cache-Control": "public, max-age=86400"})
        except Exception as e:
            return jsonify({"error": f"Plano C3D no encontrado en Neon Storage: {e}", "ruta": subpath}), 404
    return jsonify({"error": "Plano C3D no encontrado", "ruta": subpath}), 404


@app.route('/fotos/<path:subpath>')
def serve_foto(subpath):
    target = FOTOS_PARTES_DIR / subpath
    if target.exists() and target.is_file():
        return send_from_directory(target.parent, target.name)
    s3 = get_s3_client()
    if s3:
        url = s3.generate_presigned_url("get_object", Params={"Bucket": S3_BUCKET, "Key": f"fotos_partes/{subpath}"}, ExpiresIn=86400)
        return redirect(url)
    if FOTOS_PARTES_DIR.exists():
        nombre_archivo = Path(subpath).name
        coincidencias = list(FOTOS_PARTES_DIR.glob(f"**/{nombre_archivo}"))
        if coincidencias:
            return send_from_directory(coincidencias[0].parent, coincidencias[0].name)
    return jsonify({"error": "Foto no encontrada", "solicitada": subpath}), 404
'''

    inicio_marker = "@app.route('/diagramas/<path:subpath>')"
    fin_marker = "# ============================================================================\n# AGENTE CATALOGADOR FOTON"
    if inicio_marker in code and fin_marker in code and "get_s3_client" not in code:
        idx1 = code.index(inicio_marker)
        idx2 = code.index(fin_marker)
        code = code[:idx1] + s3_block + "\n\n" + code[idx2:]
        print("[OK] app.py: rutas /diagramas, /c3d y /fotos conectadas a Neon S3.")

    app_path.write_text(code, encoding="utf-8")

# =========================================================================
# 2. SUBIR PLANOS SVG Y FOTOS A NEON OBJECT STORAGE (BUCKET 'assets')
# =========================================================================
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL_S3", "").strip().strip('"')
ACCESS_KEY = os.environ.get("AWS_ACCESS_KEY_ID", "").strip().strip('"')
SECRET_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip().strip('"')
REGION = os.environ.get("AWS_REGION", "us-east-1").strip().strip('"')
BUCKET = os.environ.get("S3_BUCKET_NAME", "assets").strip().strip('"')

if not (ENDPOINT and ACCESS_KEY and SECRET_KEY):
    print("[ERROR] Faltan AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID o AWS_SECRET_ACCESS_KEY en tu archivo .env")
    raise SystemExit(1)

s3 = boto3.client(
    "s3",
    endpoint_url=ENDPOINT,
    aws_access_key_id=ACCESS_KEY,
    aws_secret_access_key=SECRET_KEY,
    region_name=REGION,
    config=Config(
        s3={"addressing_style": "path"},
        signature_version="s3v4",
        max_pool_connections=50,
        retries={"max_attempts": 3},
    ),
)

BASE_DIR = BASE / "resultados_epc"
CHECKPOINT_FILE = BASE / "neon_s3_checkpoint.txt"

ya_subidos = set()
if CHECKPOINT_FILE.exists():
    ya_subidos = set(CHECKPOINT_FILE.read_text(encoding="utf-8").splitlines())

# Primero subimos c3d y diagramas (planos SVG) y luego fotos_partes
archivos = []
for carpeta in ["c3d", "diagramas"]:
    ruta = BASE_DIR / carpeta
    if not ruta.exists():
        continue
    for f in ruta.rglob("*"):
        if f.is_file() and f.suffix.lower() in (".svg", ".jpg", ".jpeg", ".png", ".webp"):
            key = f.relative_to(BASE_DIR).as_posix()
            if key not in ya_subidos:
                archivos.append((f, key))

total_mb = sum(f.stat().st_size for f, _ in archivos) / (1024 * 1024)
print(f"\nTotal archivos pendientes por subir a Neon Storage ('{BUCKET}'): {len(archivos):,} ({total_mb:,.1f} MB)")


def subir_uno(item):
    f, key = item
    ext = f.suffix.lower()
    ctype = "image/svg+xml" if ext == ".svg" else ("image/jpeg" if ext in (".jpg", ".jpeg") else "image/png")
    s3.upload_file(str(f), BUCKET, key, ExtraArgs={"ContentType": ctype})
    return key


if archivos:
    ok = 0
    with open(CHECKPOINT_FILE, "a", encoding="utf-8") as chk, ThreadPoolExecutor(max_workers=25) as pool:
        futs = {pool.submit(subir_uno, it): it[1] for it in archivos}
        for fut in as_completed(futs):
            k = futs[fut]
            try:
                fut.result()
                chk.write(k + "\n")
                ok += 1
                if ok % 200 == 0 or ok == len(archivos):
                    print(f"  -> Subidos: {ok:,} / {len(archivos):,} ({k})")
            except Exception as e:
                print(f"  [ERROR] {k}: {e}")

print("\n¡Subida a Neon Object Storage completada!")