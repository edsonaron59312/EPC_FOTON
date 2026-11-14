from pathlib import Path

BASE = Path(__file__).resolve().parent

# 1. Crear .gitignore y .geminiignore (¡CRÍTICO para que Gemini CLI no colapse la RAM!)
IGNORE_CONTENT = """# Entorno y secretos
.env
venv/
.venv/
__pycache__/
node_modules/

# Datos pesados del EPC (NO escanear en Git ni en Gemini CLI)
capturas/
capturas_epc/
resultados_epc/
backups/
*.zip
*.db
*.sqlite3
*.jsonl
*.xlsx
*.bak
"""

(BASE / ".gitignore").write_text(IGNORE_CONTENT, encoding="utf-8")
(BASE / ".geminiignore").write_text(IGNORE_CONTENT, encoding="utf-8")
print("[OK] .gitignore y .geminiignore actualizados (protección de RAM activada).")

# 2. Crear requirements.txt para producción
REQ_CONTENT = """flask==3.0.3
waitress==3.0.0
psycopg2-binary==2.9.9
python-dotenv==1.0.1
google-genai==0.3.0
"""
(BASE / "requirements.txt").write_text(REQ_CONTENT, encoding="utf-8")
print("[OK] requirements.txt creado.")

# 3. Crear Dockerfile
DOCKERFILE_CONTENT = """FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \\
    libpq-dev gcc && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY templates/ ./templates/
COPY static/ ./static/

EXPOSE 5000

CMD ["python", "app.py"]
"""
(BASE / "Dockerfile").write_text(DOCKERFILE_CONTENT, encoding="utf-8")
print("[OK] Dockerfile creado.")

# 4. Crear docker-compose.yml
COMPOSE_CONTENT = """version: '3.9'

services:
  db:
    image: postgres:16-alpine
    container_name: foton_epc_db
    restart: always
    environment:
      POSTGRES_USER: ${PG_USER:-postgres}
      POSTGRES_PASSWORD: ${PG_PASSWORD:-1234}
      POSTGRES_DB: ${PG_DATABASE:-DB_MINIMARKET}
    volumes:
      - pgdata:/var/lib/postgresql/data
    ports:
      - "5432:5432"

  web:
    build: .
    container_name: foton_epc_web
    restart: always
    depends_on:
      - db
    environment:
      PG_HOST: db
      PG_DATABASE: ${PG_DATABASE:-DB_MINIMARKET}
      PG_USER: ${PG_USER:-postgres}
      PG_PASSWORD: ${PG_PASSWORD:-1234}
      PG_PORT: 5432
      GEMINI_API_KEY: ${GEMINI_API_KEY}
      EPC_PORT: 5000
    volumes:
      - ./resultados_epc:/app/resultados_epc:ro
    ports:
      - "5000:5000"

volumes:
  pgdata:
"""
(BASE / "docker-compose.yml").write_text(COMPOSE_CONTENT, encoding="utf-8")
print("[OK] docker-compose.yml creado.")

# 5. Parchear app.py (Optimización N+1 en /api/buscar + Compatibilidad hojas.js + Filtro Agente IA)
app_path = BASE / "app.py"
if app_path.exists():
    code = app_path.read_text(encoding="utf-8")

    # 5a. Eliminar consulta N+1 en /api/buscar
    old_loop = """        items = []
        for p in pagina:
            cod = p['codigo']
            cur.execute(\"\"\"
                SELECT pm.codigo_vehiculo, pm.rama, pm.diag, m.comercial, m.n_vins_real
                FROM buscador_pm pm
                LEFT JOIN buscador_modelos m ON m.codigo_vehiculo = pm.codigo_vehiculo
                WHERE pm.codigo = %s
            \"\"\", (cod,))
            filas_pm = cur.fetchall()"""

    new_loop = """        codigos_pag = [p['codigo'] for p in pagina]
        pm_por_codigo = {}
        if codigos_pag:
            cur.execute(\"\"\"
                SELECT pm.codigo, pm.codigo_vehiculo, pm.rama, pm.diag, m.comercial, m.n_vins_real
                FROM buscador_pm pm
                LEFT JOIN buscador_modelos m ON m.codigo_vehiculo = pm.codigo_vehiculo
                WHERE pm.codigo = ANY(%s)
            \"\"\", (codigos_pag,))
            for row_pm in cur.fetchall():
                pm_por_codigo.setdefault(row_pm['codigo'], []).append(row_pm)

        items = []
        for p in pagina:
            cod = p['codigo']
            filas_pm = pm_por_codigo.get(cod, [])"""

    if old_loop in code:
        code = code.replace(old_loop, new_loop)
        print("[OK] app.py: Problema N+1 en /api/buscar optimizado con ANY(%s).")

    # 5b. Normalizar salida de obtener_bom_subgrupo para que hojas.js funcione al 100%
    helper_fn = """def _normalizar_lista_bom(rows_dict: list[dict], con_foto: set[str] | None = None) -> list[dict]:
    salida = []
    for r in rows_dict:
        callout = str(r.get('callout') or r.get('globo') or '')
        cod = r.get('codigo_parte') or r.get('codigo') or ''
        nom = r.get('nombre_parte') or r.get('nombre') or cod
        cant = str(r.get('cantidad') or '1')
        v_raw = r.get('view_id') or r.get('vistas') or 'view_0'
        if isinstance(v_raw, list):
            vistas_list = v_raw
            view_str = ",".join(v_raw)
        else:
            view_str = str(v_raw)
            vistas_list = [x.strip() for x in view_str.split(",") if x.strip()] or ['view_0']
        salida.append({
            'callout': callout,
            'globo': callout,
            'codigo_parte': cod,
            'codigo': cod,
            'nombre_parte': nom,
            'nombre': nom,
            'nombre_en': nom,
            'cantidad': cant,
            'nivel': str(r.get('nivel') or '2'),
            'rev': str(r.get('rev') or 'A'),
            'view_id': view_str,
            'vistas': vistas_list,
            'tiene_foto': bool(con_foto and cod in con_foto),
        })
    return salida


def obtener_bom_subgrupo"""

    if "def _normalizar_lista_bom" not in code and "def obtener_bom_subgrupo" in code:
        code = code.replace("def obtener_bom_subgrupo", helper_fn, 1)
        code = code.replace("return [dict(r) for r in rows]", "return _normalizar_lista_bom([dict(r) for r in rows])")
        code = code.replace("return bom_items", "return _normalizar_lista_bom(bom_items)")
        print("[OK] app.py: Compatibilidad con hojas.js agregada en obtener_bom_subgrupo.")

    # 5c. Usar modelo_comercial en tool_buscar_en_bd
    old_tool = """def tool_buscar_en_bd(termino: str, modelo_comercial: str = "") -> list:
    with get_db() as cur:
        termino_clean = normalizar_codigo(termino)
        cur.execute(\"\"\"
            SELECT p.codigo AS codigo_parte, p.nombre AS nombre_parte, p.rama,
                   COALESCE(pm.codigo_vehiculo, '') AS codigo_vehiculo
            FROM buscador_partes p
            LEFT JOIN buscador_pm pm ON pm.codigo = p.codigo
            WHERE p.norm ILIKE %s || '%%' 
               OR p.nombre ILIKE '%%' || %s || '%%'
               OR similarity(p.norm, %s) > 0.4
            LIMIT 8
        \"\"\", (termino_clean, termino, termino_clean))
        filas = cur.fetchall()
    return [dict(f) for f in filas]"""

    new_tool = """def tool_buscar_en_bd(termino: str, modelo_comercial: str = "") -> list:
    with get_db() as cur:
        termino_clean = normalizar_codigo(termino)
        mc = (modelo_comercial or "").strip()
        cur.execute(\"\"\"
            SELECT DISTINCT p.codigo AS codigo_parte, p.nombre AS nombre_parte, p.rama,
                   COALESCE(pm.codigo_vehiculo, '') AS codigo_vehiculo
            FROM buscador_partes p
            LEFT JOIN buscador_pm pm ON pm.codigo = p.codigo
            LEFT JOIN buscador_modelos bm ON bm.codigo_vehiculo = pm.codigo_vehiculo
            WHERE (p.norm ILIKE %s || '%%' 
               OR p.nombre ILIKE '%%' || %s || '%%'
               OR similarity(p.norm, %s) > 0.4)
              AND (%s = '' OR bm.comercial ILIKE '%%' || %s || '%%' OR bm.modelo_bj ILIKE '%%' || %s || '%%')
            LIMIT 10
        \"\"\", (termino_clean, termino, termino_clean, mc, mc, mc))
        filas = cur.fetchall()
    return [dict(f) for f in filas]"""

    if old_tool in code:
        code = code.replace(old_tool, new_tool)
        print("[OK] app.py: Filtro modelo_comercial activado en tool_buscar_en_bd.")

    app_path.write_text(code, encoding="utf-8")

print("\n¡Todas las mejoras Enterprise se aplicaron con éxito!")