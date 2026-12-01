python -c "from pathlib import Path

# 1. Agregar boto3 a requirements.txt
req = Path('requirements.txt')
if 'boto3' not in req.read_text(encoding='utf-8'):
    req.write_text(req.read_text(encoding='utf-8') + 'boto3==1.35.0\n', encoding='utf-8')

# 2. Crear script subir_media_a_neon.py compatible con forcePathStyle=True y bucket 'assets'
script = '''import mimetypes
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import boto3
from botocore.config import Config
from dotenv import load_dotenv

load_dotenv()

ENDPOINT = (os.environ.get('AWS_ENDPOINT_URL_S3') or os.environ.get('R2_ENDPOINT_URL') or '').strip()
ACCESS_KEY = (os.environ.get('AWS_ACCESS_KEY_ID') or os.environ.get('R2_ACCESS_KEY_ID') or '').strip()
SECRET_KEY = (os.environ.get('AWS_SECRET_ACCESS_KEY') or os.environ.get('R2_SECRET_ACCESS_KEY') or '').strip()
REGION = (os.environ.get('AWS_REGION') or 'us-east-1').strip()
BUCKET = (os.environ.get('S3_BUCKET_NAME') or 'assets').strip()

if not (ENDPOINT and ACCESS_KEY and SECRET_KEY):
    print('[ERROR] Agrega AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID y AWS_SECRET_ACCESS_KEY en tu archivo .env')
    raise SystemExit(1)

s3 = boto3.client(
    's3',
    endpoint_url=ENDPOINT,
    aws_access_key_id=ACCESS_KEY,
    aws_secret_access_key=SECRET_KEY,
    region_name=REGION,
    config=Config(s3={'addressing_style': 'path'}, signature_version='s3v4', max_pool_connections=50, retries={'max_attempts': 3}),
)

BASE_DIR = Path(__file__).resolve().parent / 'resultados_epc'
CHECKPOINT_FILE = Path(__file__).resolve().parent / 'neon_s3_checkpoint.txt'

ya_subidos = set()
if CHECKPOINT_FILE.exists():
    ya_subidos = set(CHECKPOINT_FILE.read_text(encoding='utf-8').splitlines())

archivos = []
for carpeta in ['fotos_partes', 'c3d', 'diagramas']:
    ruta = BASE_DIR / carpeta
    if not ruta.exists():
        continue
    for f in ruta.rglob('*'):
        if f.is_file() and f.suffix.lower() in ('.jpg', '.jpeg', '.png', '.svg', '.webp'):
            key = f.relative_to(BASE_DIR).as_posix()
            if key not in ya_subidos:
                archivos.append((f, key))

total_mb = sum(f.stat().st_size for f, _ in archivos) / (1024 * 1024)
print(f'Archivos por subir a Neon Storage ({BUCKET}): {len(archivos):,} ({total_mb:,.1f} MB)')

def subir_uno(item):
    f, key = item
    ext = f.suffix.lower()
    ctype = 'image/svg+xml' if ext == '.svg' else ('image/jpeg' if ext in ('.jpg', '.jpeg') else 'image/png')
    s3.upload_file(str(f), BUCKET, key, ExtraArgs={'ContentType': ctype})
    return key

if archivos:
    ok = 0
    with open(CHECKPOINT_FILE, 'a', encoding='utf-8') as chk, ThreadPoolExecutor(max_workers=25) as pool:
        futs = {pool.submit(subir_uno, it): it[1] for it in archivos}
        for fut in as_completed(futs):
            k = futs[fut]
            try:
                fut.result()
                chk.write(k + '\\n')
                ok += 1
                if ok % 250 == 0 or ok == len(archivos):
                    print(f'  -> Subidos: {ok:,} / {len(archivos):,}')
            except Exception as e:
                print(f'  [ERROR] {k}: {e}')
print('¡Subida a Neon Object Storage completada!')
'''
Path('subir_media_a_neon.py').write_text(script, encoding='utf-8')
print('[OK] subir_media_a_neon.py creado y listo.')
"