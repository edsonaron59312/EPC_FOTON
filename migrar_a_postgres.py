import sqlite3
import psycopg2
from psycopg2.extras import execute_batch

# Configuración
SQLITE_PATH = "resultados_epc/foton_epc_maestro.db"
PG_CONFIG = {
    "host": "localhost",
    "database": "DB_MINIMARKET",  # Nombre de la base de datos abierta en tu captura
    "user": "postgres",           # Tu usuario actual
    "password": "1234",    # La contraseña que configuraste al instalar PostgreSQL
    "port": 5432
}

TABLAS = [
    ("modelos", ["codigo_vehiculo", "marca", "cantidad_ramas", "cantidad_partes", "ultima_actualizacion"]),
    ("vehiculos_vin", ["vin", "codigo_vehiculo", "marca", "modelo_comercial", "modelo_comercial_general", "placa", "ultima_actualizacion"]),
    ("catalogo_partes", ["codigo_vehiculo", "rama", "subgrupo", "codigo_subgrupo", "codigo_parte", "nombre_parte", "sub_subgrupo"]),
    ("fotos_partes_galeria", ["codigo_vehiculo", "codigo_parte", "indice_foto", "rama", "subgrupo", "ruta_foto", "tamano_bytes", "ultima_actualizacion"]),
    ("diagramas_hojas", ["codigo_vehiculo", "codigo_subgrupo", "indice_hoja", "etiqueta_hoja", "carpeta_c3d", "revision", "ruta_svg", "ultima_actualizacion"]),
    ("diagramas_bom", ["codigo_vehiculo", "codigo_subgrupo", "map_number", "codigo_parte", "nombre_parte"]),
    ("c3d_paquetes", ["codigo_vehiculo", "carpeta", "rev", "part_id", "rama", "n_hojas", "n_items", "xml", "ultima_actualizacion"]),
    ("c3d_hojas", ["codigo_vehiculo", "carpeta", "view_id", "indice", "titulo_zh", "titulo_en", "svg", "ruta_svg"])
]

def migrar():
    conn_sq = sqlite3.connect(SQLITE_PATH)
    conn_sq.row_factory = sqlite3.Row
    conn_pg = psycopg2.connect(**PG_CONFIG)
    cur_pg = conn_pg.cursor()

    for tabla, cols in TABLAS:
        print(f"Migrando tabla {tabla}...")
        try:
            filas = conn_sq.execute(f"SELECT {', '.join(cols)} FROM {tabla}").fetchall()
        except sqlite3.OperationalError:
            print(f"  -> La tabla {tabla} no existe en SQLite, omitiendo.")
            continue

        if not filas:
            print(f"  -> {tabla} está vacía.")
            continue

        placeholders = ", ".join(["%s"] * len(cols))
        columnas_str = ", ".join(cols)
        query = f"INSERT INTO {tabla} ({columnas_str}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
        
        datos = [[fila[c] for c in cols] for fila in filas]
        execute_batch(cur_pg, query, datos, page_size=2000)
        conn_pg.commit()
        print(f"  -> {len(datos)} registros migrados en {tabla}.")

    cur_pg.close()
    conn_pg.close()
    conn_sq.close()
    print("Migración completada con éxito.")

if __name__ == "__main__":
    migrar()