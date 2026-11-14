import sqlite3
from pathlib import Path

DB_PATH = Path("resultados_epc/foton_epc_maestro.db")

def reparar():
    if not DB_PATH.exists():
        print("❌ No se encontró la base de datos.")
        return

    conn = sqlite3.connect(DB_PATH)

    # 1. Verificar si falta la columna sub_subgrupo
    columnas = [r[1] for r in conn.execute("PRAGMA table_info(catalogo_partes)").fetchall()]
    
    if "sub_subgrupo" not in columnas:
        print("🔧 Columna 'sub_subgrupo' faltante. Agregándola...")
        conn.execute("ALTER TABLE catalogo_partes ADD COLUMN sub_subgrupo TEXT DEFAULT ''")
        conn.commit()
        print("✅ Columna agregada correctamente.")
    else:
        print("✅ La columna 'sub_subgrupo' ya existe.")

    # 2. Verificar si falta la tabla diagramas_hojas (para los SVG)
    tablas = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    if "diagramas_hojas" not in tablas:
        print("🔧 Tabla 'diagramas_hojas' faltante. Creándola...")
        conn.execute("""
        CREATE TABLE diagramas_hojas (
            codigo_vehiculo TEXT,
            codigo_subgrupo TEXT,
            indice_hoja INTEGER,
            etiqueta_hoja TEXT,
            carpeta_c3d TEXT,
            revision TEXT,
            ruta_svg TEXT,
            ultima_actualizacion TEXT,
            PRIMARY KEY (codigo_vehiculo, codigo_subgrupo, indice_hoja)
        )
        """)
        conn.commit()
        print("✅ Tabla 'diagramas_hojas' creada.")
    else:
        print("✅ La tabla 'diagramas_hojas' ya existe.")

    conn.close()
    print("\n🎉 Reparación completada. Ahora vuelve a ejecutar:")
    print("   python 08_construir_data_maestra.py")
    print("   Y reinicia el servidor web (Ctrl+C y python app.py).")

if __name__ == "__main__":
    reparar()