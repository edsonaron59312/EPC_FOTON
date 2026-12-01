# FOTON EPC Enterprise — Catálogo de repuestos con visor web e IA

> Descargamos el catálogo electrónico de piezas (EPC) de Foton y lo convertimos en una aplicación web rápida sobre **PostgreSQL + S3 Object Storage**, donde se busca cualquier repuesto por código OEM, nombre, VIN o modelo, con fotos, planos vectoriales de despiece interactivos, tabla BOM, lista de pedido y un asistente técnico con **Gemini**.

---

## 1. ¿Para qué sirve?

El EPC oficial de Foton permite consultar piezas **un VIN a la vez**, con nombres mezclados en chino/inglés, sin buscador cruzado y sin forma de exportar o cotizar. Este sistema resuelve eso:

| Antes (EPC oficial) | Ahora (FOTON EPC Enterprise) |
|---|---|
| Un VIN por consulta, navegando el árbol a mano | Búsqueda instantánea (`pg_trgm`) por **código OEM, nombre, VIN o modelo** |
| Nombres mezclados chino / inglés | Nombres limpios en español/inglés y traductor de jerga de taller con IA |
| Fotos y dibujos en ventanas separadas | **Ficha única**: galería con zoom, plano SVG interactivo con globos y BOM |
| Sin visión global de la flota | **Flota jerárquica de 5 niveles** + **Tabla Maestra (84k+ VINs)** |
| Solo en el portal de Foton | Corre local o en la nube 24/7 (**PostgreSQL / Neon + S3 Object Storage**) |

> Es un sistema de **catálogo técnico y cotización interna**: no incluye precios ni stock en tiempo real.

---

## 2. Arquitectura y flujo de datos

```
  Foton DMS / EPC (web)
          │   1. iniciar sesión (manual, una vez)
          ▼
  [01_capturar_token.py] ─────────► capturas/cookies.json   (sesión temporal)
          │
          │   2. recorrer el árbol de un VIN por cada modelo
          ▼
  [06_epc_scraper.py] ────────────► checkpoint_filas.jsonl  +  epc_maestro_FECHA.xlsx
          │
          │   3. construir / migrar base de datos
          ▼
  [PostgreSQL en Supabase]  ◄──────► [Supabase Storage CDN ('foton-epc')] (o disco local)
   • vehiculos_vin / vehiculos_maestro (84k+ VINs)   • fotos_unicas/*.webp (30,485 fotos optimizadas)
   • catalogo_partes (205k+ filas)                   • c3d/*.svg.gz (3,404 planos vectoriales)
   • c3d_paquetes / c3d_hojas / c3d_bom              • Solo ~503 MB totales (cabe en plan Free 1 GB)
   • buscador_* (índices pg_trgm automáticos)
          │
          ▼
  [app.py (Flask + Waitress + Gemini API) + templates/index.html]
          │
          ▼
  http://localhost:5000  (o despliegue web 24/7)
```

Tres capas de datos, para saber qué **no** borrar:

| Capa | Qué es | ¿Se puede rehacer? |
|---|---|---|
| **Materia prima** | `fotos_partes/`, `c3d/` (XML y SVG), `checkpoint_filas.jsonl`, `cookies.json`, Excel de apoyo | Cuesta sesión y horas. **No borrar.** |
| **Base de datos** | PostgreSQL (local o Neon) con catálogo, fotos, hojas y tabla maestra | Se regenera / migra desde la materia prima |
| **Índice de búsqueda** | Tablas `buscador_modelos`, `buscador_partes`, `buscador_pm` (`pg_trgm`) | Se reconstruyen automáticamente al iniciar `app.py` |

---

## 3. Conceptos clave

- **VIN**: número de serie de 17 caracteres de un vehículo.
- **Código de vehículo** (ej. `2037Y3MDV-00ZA44PL`): el "modelo técnico". Todos los VIN con el mismo código comparten catálogo, por eso **basta un VIN por código** para bajar su catálogo.
- **Jerarquía de flota (5 niveles)**: División → Marca → Sub-marca → ID Producto / Modelo BJ → VIN.
- **Árbol EPC**: Rama → Subgrupo → Contenedor (sub-subgrupo) → Pieza.
- **Hoja (Sheet)**: un plano vectorial SVG de despiece. Cada subgrupo puede tener varias hojas.
- **Globo (Callout)**: el número en el plano SVG que enlaza directamente con su fila en la tabla de piezas (BOM).
- **Paquete C3D**: paquete XML + SVGs que carga el EPC al abrir un subgrupo.

---

## 4. Qué hay en la carpeta

| Archivo | Para qué sirve |
|---|---|
| `app.py` | Servidor web Flask/Waitress, API REST, motor de búsqueda PostgreSQL (`pg_trgm`), cliente S3 y Agente IA Gemini |
| `templates/index.html` | Interfaz web principal (flota 5 niveles, árbol EPC, búsqueda, tabla maestra 84k, visor C3D SVG, lista de pedido y chat IA) |
| `static/buscador.js`, `static/hojas.js` | Módulos heredados de la versión anterior del visor (referencia / legado) |
| `01_capturar_token.py` | Abre el navegador para iniciar sesión en Foton DMS y guardar las cookies |
| `05_capturar_epc.py`, `23_capturar_hojas_epc.py` | Capturadores exploratorios de tráfico del EPC (solo desarrollo) |
| `06_epc_scraper.py` | Recorre el árbol del EPC por VIN y genera el Excel maestro |
| `parchar_06.py` | Parche para el `06`: exige VIN de 17 caracteres y evita marcar como completado un VIN vacío |
| `08_construir_data_maestra.py` | Procesa el Excel maestro hacia la base de datos |
| `24_bajar_hojas_bom.py` | Descarga las **hojas** (SVG) y la **tabla BOM** de cada subgrupo |
| `19_bajar_fotos_modelo.py` | Descarga las **fotos** de piezas, ensambles y subgrupos |
| `22_auditar_arbol.py`, `25_auditar_consistencia.py` | Herramientas de diagnóstico y auditoría de consistencia |
| `26_reconciliar_fotos.py` | Ordena fotos huérfanas comparándolas por contenido |
| `ejecutar_plan.py` | Ejecuta el mantenimiento completo en orden con copia de seguridad |
| `DATA_MAESTRA.xlsx`, `modelo_Foton.xlsx` | Archivos Excel de apoyo (VIN ↔ código de modelo ↔ modelo comercial ↔ placa) |

---

## 5. Instalación y configuración

Requisitos: **Python 3.10+**, **PostgreSQL** (local o Neon) y, para actualización de datos, cuenta con acceso al Foton DMS.

```powershell
pip install flask waitress psycopg2-binary python-dotenv boto3 google-genai
# Para los scripts de descarga / mantenimiento:
pip install httpx playwright pandas openpyxl
playwright install chromium
```

### Variables de entorno (`.env`)
Crea un archivo `.env` en la raíz del proyecto (no lo subas a Git):

```env
# Base de datos principal (Supabase Session Pooler)
SUPABASE_DATABASE_URL=postgresql://postgres.<project_ref>:TU_CLAVE@aws-1-us-west-2.pooler.supabase.com:5432/postgres?sslmode=require

# Almacenamiento multimedia 24/7 en Cloudflare R2 (10 GB gratis, S3 compatible)
R2_ENDPOINT_URL=https://<TU_ACCOUNT_ID>.r2.cloudflarestorage.com
R2_ACCESS_KEY_ID=<TU_R2_ACCESS_KEY_ID>
R2_SECRET_ACCESS_KEY=<TU_R2_SECRET_ACCESS_KEY>
R2_BUCKET_NAME=foton-epc
# Opcional (activar Public Development URL r2.dev en el bucket para velocidad CDN directa):
R2_PUBLIC_URL=https://pub-xxxxxxxxxxxxxxxx.r2.dev

# Asistente IA (Especialista FOTON)
GEMINI_API_KEY=tu_api_key_de_gemini
GEMINI_MODEL=gemini-3.8-flash

# Puerto del servidor web (opcional, por defecto 5000)
EPC_PORT=5000
```

### Subir fotos y planos SVG a Supabase Storage
```powershell
python subir_media_a_supabase.py
```
Deduplica y convierte las fotos únicas a WebP y optimiza los planos SVG (`.svg.gz`), reduciendo ~9.9 GB locales a **~503 MB** en el bucket público `foton-epc` de Supabase Storage (con reanudación en `supabase_storage_checkpoint.txt`).

---

## 6. Uso rápido

### A. Iniciar el visor web
```powershell
python app.py
```
Abre `http://localhost:5000`. Para modo desarrollo con recarga automática: `python app.py --dev`.

### B. Funciones principales del visor
1. **Flota FOTON (panel izquierdo)**: navega por División → Marca → Sub-marca → Producto/BJ → VIN, o filtra al instante.
2. **Árbol EPC / Lista por VIN**: explora ramas, subgrupos y piezas con indicadores de foto y diagrama.
3. **Búsqueda avanzada**: filtra por marca/comercial, rama, «Con Diagrama» y «Con Foto».
4. **Tabla Maestra (84k)**: consulta y filtra el padrón completo de VINs por división o serie BJ.
5. **Visor C3D de despiece**: planos SVG con zoom/pan, selector de hojas (`Sheet`) y tabla BOM sincronizada con los globos.
6. **Lista de Pedido**: agrega códigos OEM durante la consulta para armar cotizaciones.
7. **🤖 Especialista FOTON (Gemini)**: traduce jerga de taller, consulta PostgreSQL en vivo y sugiere códigos OEM y ferretería asociada.

### C. Mantenimiento y alta de modelos nuevos
```powershell
python 01_capturar_token.py                    # 1) renovar cookies de sesión
python 06_epc_scraper.py <VIN_17_CARACTERES>   # 2) descargar árbol del modelo
python 08_construir_data_maestra.py            # 3) consolidar datos
python 24_bajar_hojas_bom.py <VIN>             # 4) descargar hojas SVG y BOM
python 19_bajar_fotos_modelo.py <VIN>          # 5) descargar fotos
```
Para mantenimiento general programado: `python ejecutar_plan.py` (si vence la sesión, reanudar con `python ejecutar_plan.py --desde 3`).

---

## 7. Problemas comunes

| Síntoma | Causa | Solución |
|---|---|---|
| `VIN does not exist` / árbol vacío | VIN incompleto o mal escrito | Usa el VIN completo de **17 caracteres** |
| «Sesión vencida» | Las cookies caducaron | Ejecuta `python 01_capturar_token.py` y repite |
| Error de conexión a PostgreSQL | Credenciales o `.env` faltante | Verifica `NEON_DATABASE_URL` o `PG_*` en `.env` |
| No cargan fotos o planos SVG | Falta carpeta `resultados_epc/` o S3 | Verifica `resultados_epc/` local o credenciales `AWS_*` en `.env` |
| Error en el Asistente IA | Falta `GEMINI_API_KEY` o modelo inválido | Revisa `GEMINI_API_KEY` y `GEMINI_MODEL` en `.env` |
| `ModuleNotFoundError` | Falta una librería | Repite el `pip install` de la sección 5 |

---

## 8. Seguridad y buenas prácticas

- **Nunca subas a Git** el archivo `.env` ni `capturas/cookies.json`.
- El visor **no tiene autenticación integrada**: si lo publicas en internet, protégelo detrás de un proxy con login o restringe el acceso a `/api/agente/consultar` para evitar consumo no autorizado de tu `GEMINI_API_KEY`.
- Haz copia de seguridad antes de procesos masivos y **no borres** `fotos_partes/`, `c3d/` ni `checkpoint_filas.jsonl`.

---

*Manual detallado con la referencia de scripts históricos y estructura de tablas: ver `Manual_FOTON_EPC.docx`.*
