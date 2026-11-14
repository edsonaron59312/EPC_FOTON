# FOTON EPC — Catálogo local de repuestos con visor web

bajamos el catálogo electrónico de piezas (EPC) de Foton a nuestra computadora y lo
> convertimos en una página web rápida donde se busca cualquier repuesto por código, nombre o modelo, y se ve
> su foto, su dibujo de despiece y la tabla de piezas con sus números.

---

## 1. ¿Para qué sirve?

El EPC oficial de Foton permite consultar piezas, pero **un VIN a la vez**, en chino/inglés, sin buscador
cruzado y sin forma de exportar. Este proyecto resuelve eso:

| Antes (EPC oficial) | Ahora (este sistema) |
|---|---|
| Un VIN por consulta, hay que navegar el árbol a mano | Búsqueda instantánea por **código, nombre o modelo** en todo el catálogo |
| Nombres mezclados chino / inglés | Nombres limpios, en el mismo idioma del árbol |
| Fotos y dibujos en ventanas separadas | **Ficha única**: fotos, diagrama, compatibilidad y hojas |
| Sin filtros | Filtros por modelo comercial, código de modelo, rama, con foto, con diagrama |
| Solo en el portal de Foton | Corre en tu red o se comparte con un enlace (ngrok) |

> Es un sistema de **catálogo técnico**: no contiene precios ni stock.

---

## 2. ¿Cómo funciona? (el mapa completo)

```
  Foton DMS / EPC (web)
          │   1. iniciar sesión (manual, una vez)
          ▼
  [01_capturar_token.py] ─────────► capturas/cookies.json   (tu "llave" temporal)
          │
          │   2. recorrer el árbol de un VIN por cada modelo
          ▼
  [06_epc_scraper.py] ────────────► checkpoint_filas.jsonl  +  epc_maestro_FECHA.xlsx
          │
          │   3. convertir el Excel en base de datos
          ▼
  [08_construir_data_maestra.py] ─► resultados_epc/foton_epc_maestro.db   (SQLite)
          │
          ├── 4. [24_bajar_hojas_bom.py] ──► hojas (dibujos SVG) + tabla de piezas por hoja
          └── 5. [19_bajar_fotos_modelo.py] ► fotos de piezas, ensambles y subgrupos
          │
          ▼
  [app.py + templates/index.html + static/*.js]  ──►  http://localhost:5000   (el visor)
```

Tres capas de datos, para entender qué se puede borrar y qué **no**:

| Capa | Qué es | ¿Se puede rehacer? |
|---|---|---|
| **Materia prima** | `fotos_partes/`, `c3d/` (XML y SVG), `checkpoint_filas.jsonl`, `cookies.json`, tus Excel de apoyo | Cuesta sesión y horas. **No borrar.** |
| **Base de datos** | `foton_epc_maestro.db` (tablas de catálogo, fotos, hojas) | Se regenera desde lo anterior |
| **Consulta** | tablas `buscador_*` (índice de búsqueda) | Se reconstruye sola al iniciar la app |

---

## 3. Los conceptos en 1 minuto

- **VIN**: número de serie de 17 caracteres de un vehículo.
- **Código de vehículo** (ej. `2037Y3MDV-00ZA44PL`): el "modelo técnico". Todos los VIN con el mismo código
  comparten catálogo, por eso **basta un VIN por código** para bajar su catálogo.
- **Modelo comercial**: TRUCK MATE, AUMARK, AUMAN, TUNLAND, GRATOUR, LOXA.
- **Árbol**: Rama → Subgrupo → Contenedor (sub-subgrupo) → Pieza.
- **Hoja**: un dibujo de despiece. Cada subgrupo tiene varias (el desplegable «Sheet» del EPC).
- **Globo**: el número del dibujo que se une con la fila de la tabla («Serial number»).
- **Paquete C3D**: lo que el EPC carga al abrir un subgrupo: un XML con todas las hojas y la tabla de piezas.

---

## 4. Qué hay en la carpeta

| Archivo | Para qué sirve |
|---|---|
| `01_capturar_token.py` | Abre el navegador para que inicies sesión y guarda las cookies |
| `05_capturar_epc.py`, `23_capturar_hojas_epc.py` | Capturadores **exploratorios**: graban el tráfico del EPC para descubrir cómo funciona (solo desarrollo) |
| `06_epc_scraper.py` | Recorre el árbol del EPC por VIN y genera el Excel maestro |
| `parchar_06.py` | Parche para el `06`: exige VIN de 17 caracteres y no da por «completado» un VIN sin piezas |
| `08_construir_data_maestra.py` | Convierte el Excel en la base de datos SQLite |
| `24_bajar_hojas_bom.py` | Baja las **hojas** (dibujos) y la **tabla de piezas** de cada subgrupo |
| `19_bajar_fotos_modelo.py` | Baja las **fotos** de piezas, ensambles y subgrupos |
| `22_auditar_arbol.py` | Compara el árbol completo de un VIN contra la base (diagnóstico) |
| `25_auditar_consistencia.py` | **Auditoría general** (solo lectura): qué cuadra y qué no |
| `26_reconciliar_fotos.py` | Ordena las fotos huérfanas comparándolas por contenido |
| `ejecutar_plan.py` | Ejecuta el mantenimiento completo en orden, con copia de seguridad |
| `app.py` | Servidor web + API + índice de búsqueda |
| `templates/index.html` | Pantalla principal del visor |
| `static/buscador.js` | Buscador avanzado (filtros, resultados, «Ver en árbol») |
| `static/hojas.js` | Visor de hojas: selector, dibujo y tabla de piezas |
| `DATA_MAESTRA.xlsx`, `modelo_Foton.xlsx` | Tus Excel de apoyo (VIN ↔ código de modelo ↔ modelo comercial ↔ placa) |

Carpetas: `capturas/` (cookies), `resultados_epc/` (todo lo descargado y la base), `backups/` (copias del plan).

---

## 5. Instalación (una sola vez)

Requisitos: **Windows**, **Python 3.9+** y una cuenta con acceso al Foton DMS.

```powershell
pip install httpx playwright pandas openpyxl flask waitress
playwright install chromium
# opcional (traducir nombres al español en el 06):  pip install deep-translator
```

---

## 6. Uso rápido

### A. Ver el visor (lo más común)
```powershell
python app.py
```
Abre `http://localhost:5000`. Para modo programador (recarga automática, solo local): `python app.py --dev`.

### B. Poner todo al día (mantenimiento)
```powershell
python 01_capturar_token.py     # 1) renueva la sesión (inicia sesión y cierra el navegador)
python ejecutar_plan.py         # 2) hace copia de seguridad + auditoría + hojas + fotos + limpieza + auditoría final
```
Si la sesión vence a mitad de camino, el plan se detiene y te dice cómo reanudar: `python ejecutar_plan.py --desde 3`.

### C. Agregar un modelo nuevo desde cero
```powershell
python 01_capturar_token.py
python 06_epc_scraper.py LVAV2MBB2PC003021        # un VIN completo (17 caracteres) del modelo
python 08_construir_data_maestra.py
python 24_bajar_hojas_bom.py LVAV2MBB2PC003021
python 19_bajar_fotos_modelo.py LVAV2MBB2PC003021
python app.py
```

### D. Compartirlo con un enlace
```powershell
python app.py              # terminal 1
ngrok http 5000            # terminal 2 → copia la URL https://….ngrok-free.app
```
> El visor **no pide usuario ni contraseña**: quien tenga el enlace ve el catálogo. Cierra ngrok al terminar.

### E. Cómo se usa el visor
1. **Buscar**: escribe un código o parte del nombre. Filtra por modelo comercial, código de modelo, rama,
   «solo con foto», «solo con diagrama».
2. **Ver en el árbol**: abre el VIN y te lleva a la fila exacta.
3. **Ficha de pieza** (panel derecho): fotos, diagrama de despiece, compatibilidad y dónde aparece.
4. **📐 Ver hojas y tabla de piezas**: pantalla completa con el dibujo y la tabla (N.º, código, nombre,
   nivel, cantidad, edición). Cambia de hoja con el desplegable o con ← →; «Tabla completa» muestra todo el paquete;
   al elegir una fila se resalta su globo en el dibujo.

---

## 7. Lo que hemos construido y aprendido

Esto es lo que se descubrió trabajando con el EPC (importante si alguien retoma el proyecto):

1. **El árbol del EPC no lo muestra todo.** Al abrir un subgrupo, el EPC carga un *paquete* con todas sus hojas y
   la tabla completa de piezas. En el modelo Tunland: **2 526 códigos en las hojas** contra 2 299 en el árbol;
   **970 solo existían en las hojas**. Por eso se creó `24_bajar_hojas_bom.py`.
2. **Las fotos no están en una ruta fija.** Se piden a `ImageViewerServlet.do?item_id=…`, que devuelve nombres como
   `P153100000037$FP153100000037A1886_1.jpg`. Al usar ese visor la descarga pasó de 10 a **1 478 fotos** en la
   misma prueba.
3. **Los ensambles tienen su código dentro del nombre** (`Front Bumper Assembly(P153100000037)`), no en una
   columna. El sistema lo extrae para poder buscarlos y mostrar sus fotos.
4. **Los nombres vienen mezclados** (`转向器…/Steering gear…`). El visor muestra el nombre del catálogo y,
   si no existe, solo la parte en inglés.
5. **Un VIN incompleto** (16 caracteres) devolvía «VIN does not exist» y el scraper lo daba por completado con
   0 piezas. Se corrigió con `parchar_06.py`.
6. **Un buscador propio** (SQLite FTS5) con ranking (código exacto primero), códigos normalizados, paginación y filtros.
7. **Auditoría y mantenimiento automáticos**: `25_`, `26_` y `ejecutar_plan.py` miden qué cuadra y lo corrigen sin borrar datos.

---

## 8. Problemas comunes

| Síntoma | Causa | Solución |
|---|---|---|
| `VIN does not exist` / árbol vacío | VIN incompleto o mal escrito | Usa el VIN completo de **17 caracteres** |
| «Sesión vencida» | Las cookies caducaron | `python 01_capturar_token.py` y repite (lo ya bajado se salta) |
| `database is locked` | La app u otro script tiene la base abierta | Ciérralos; no guardes la base dentro de OneDrive |
| El visor no muestra lo nuevo | Índice de búsqueda anterior | Reinicia la app o `python app.py --reindexar` |
| Error en la búsqueda del visor | `index.html` no carga `buscador.js` | Verifica `<script src="/static/buscador.js">` al final del HTML |
| Hoja sin dibujo | Descarga fallida o versión antigua | `python 24_bajar_hojas_bom.py <VIN> --reparar` |
| `xml_404` en el `24` | Paquete en formato antiguo | Capturar con `23_capturar_hojas_epc.py` (pendiente, ver §9) |
| `ModuleNotFoundError` | Falta una librería | Repite el `pip install` de la sección 5 |
| `script.py no se reconoce` (PowerShell) | Falta `python` delante | `python script.py` |
| `ngrok` no se reconoce / sesión | No instalado o sin token | `winget install ngrok.ngrok` y `ngrok config add-authtoken TU_TOKEN` |

---

## 9. Estado actual y pendientes

Foto del sistema (octubre 2026): **7 714 VIN reales · 6 modelos comerciales · 11 códigos de modelo** con catálogo ·
21 638 filas de catálogo · 490 paquetes de hojas · 1 059 hojas · 20 681 filas de tabla de piezas · 17 447 fotos registradas.

Pendiente (la auditoría `25_` lo mide):
- **5 códigos de modelo sin hojas** (≈ 494 subgrupos): correr `ejecutar_plan.py`.
- **135 hojas sin dibujo**: se reparan con `--reparar`.
- **4 094 fotos huérfanas** en disco: `26_reconciliar_fotos.py` las compara por contenido.
- **38 paquetes en formato antiguo** (solo dibujo, sin tabla): hay que capturar su endpoint.
- **Modelo 3D (`.wrl`)**: el sistema intenta bajarlo; falta confirmar en qué paquetes existe.
- **Ideas**: exportar la tabla de una hoja a Excel · cruzar con ventas/rotación · traducir al español los nombres que solo existen en las hojas.

---

## 10. Seguridad y buenas prácticas

- `capturas/cookies.json` **es tu sesión**: no la compartas ni la subas a ningún repositorio.
- El código contiene parámetros copiados del tráfico del portal (incluido un identificador de usuario fijo):
  trata el proyecto como **privado**.
- Úsalo con **tus propias credenciales**, solo para uso interno, y sin saturar el portal (los scripts ya hacen pausas).
- Haz copia de seguridad antes de procesos largos (`ejecutar_plan.py` la hace sola) y **no borres** las fotos,
  `c3d/` ni `checkpoint_filas.jsonl`.

---

*Manual completo, con la referencia de cada script, la base de datos y la API: ver `Manual_FOTON_EPC.docx`.*