from pathlib import Path
import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_batch

BASE_DIR = Path(__file__).resolve().parent
ARCHIVO_EXCEL = BASE_DIR / "tabla_maestra.xlsx"

PG_CONFIG = {
    "host": "localhost",
    "database": "DB_MINIMARKET",
    "user": "postgres",
    "password": "1234",  # Reemplaza con tu contraseña de PostgreSQL
    "port": 5432
}

def cargar_excel():
    print(f"Leyendo {ARCHIVO_EXCEL} (hoja 'Tabla maestra')...")
    
    try:
        df = pd.read_excel(ARCHIVO_EXCEL, sheet_name="Tabla maestra", dtype=str)
    except FileNotFoundError:
        print(f"Error: No se encontró el archivo en {ARCHIVO_EXCEL}")
        return
    except Exception as e:
        print(f"Error al leer el archivo Excel: {e}")
        return

    df.columns = df.columns.str.strip()
    
    # Asegurar que la columna numérica sea válida o None
    col_vins_id = 'VINs con el mismo ID de producto'
    if col_vins_id in df.columns:
        df[col_vins_id] = pd.to_numeric(df[col_vins_id], errors='coerce')

    # Convertir celdas vacías y NaN a None (NULL en PostgreSQL)
    df = df.replace({'': None, np.nan: None})
    df = df.where(pd.notnull(df), None)

    print(f"Se encontraron {len(df)} filas. Preparando inserción masiva...")

    columnas_excel = [
        'VIN', 'Estado del VIN', 'ID de producto', 'Parte base del ID', 'Sufijo del ID', 
        'Marca', 'Código de marca', 'Sub-marca', 'Línea de producto', 'Línea de producto (ES)', 
        'Rango GVW (peso bruto)', 'División', 'Modelo oficial (según sistema)', 'Modelo (BJ)', 
        'Origen del modelo', 'Modelo alternativo (si es dudoso)', 'Indicador XFLAG', 
        'Indicador BOM', 'VINs con el mismo ID de producto', 'ID de material (técnico)'
    ]

    datos_a_insertar = df[columnas_excel].values.tolist()

    conn = None
    try:
        conn = psycopg2.connect(**PG_CONFIG)
        cur = conn.cursor()
        
        # Limpiar tabla antes de importar
        print("Vaciando registros anteriores de vehiculos_maestro...")
        cur.execute("TRUNCATE TABLE vehiculos_maestro RESTART IDENTITY;")

        print("Insertando lotes en PostgreSQL...")
        query = """
            INSERT INTO vehiculos_maestro (
                vin, estado_vin, id_producto, parte_base_id, sufijo_id, 
                marca, codigo_marca, sub_marca, linea_producto, linea_producto_es, 
                rango_gvw, division, modelo_oficial, modelo_bj, 
                origen_modelo, modelo_alternativo, indicador_xflag, 
                indicador_bom, vins_mismo_id, id_material
            ) VALUES (
                %s, %s, %s, %s, %s, 
                %s, %s, %s, %s, %s, 
                %s, %s, %s, %s, 
                %s, %s, %s, 
                %s, %s, %s
            );
        """
        
        execute_batch(cur, query, datos_a_insertar, page_size=5000)
        conn.commit()
        print(f"Carga finalizada con éxito: {len(datos_a_insertar)} registros cargados.")
        
    except (Exception, psycopg2.DatabaseError) as error:
        print(f"Error en PostgreSQL: {error}")
        if conn:
            conn.rollback()
    finally:
        if conn:
            cur.close()
            conn.close()

if __name__ == "__main__":
    cargar_excel()