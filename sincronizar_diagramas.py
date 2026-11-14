import sqlite3
from pathlib import Path

DB_PATH = Path("resultados_epc/foton_epc_maestro.db")
DIAGRAMAS_DIR = Path("resultados_epc/diagramas")

def sincronizar():
    conn = sqlite3.connect(DB_PATH)
    
    # 1. Crear la tabla si es que fue eliminada por la actualización
    conn.execute("""
    CREATE TABLE IF NOT EXISTS diagramas_hojas (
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
    
    contador = 0
    print("📂 Escaneando la carpeta de diagramas...")
    
    # 2. Recorrer TODAS las carpetas de modelos en tu disco duro
    for carpeta_modelo in DIAGRAMAS_DIR.iterdir():
        if not carpeta_modelo.is_dir(): continue
        codigo_vehiculo = carpeta_modelo.name
        
        for archivo in carpeta_modelo.glob("*.svg"):
            nombre = archivo.name
            if "__" not in nombre: continue
            
            # Extraer el código del subgrupo y el índice
            partes = nombre.split("__")
            codigo_subgrupo = partes[0]
            try:
                indice_hoja = int(partes[1].replace(".svg", ""))
            except:
                indice_hoja = 0
            
            # Insertar o ignorar en la DB (ON CONFLICT IGNORE evita duplicados)
            conn.execute("""
                INSERT OR IGNORE INTO diagramas_hojas 
                (codigo_vehiculo, codigo_subgrupo, indice_hoja, etiqueta_hoja, carpeta_c3d, revision, ruta_svg, ultima_actualizacion)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (codigo_vehiculo, codigo_subgrupo, indice_hoja, "", "", "", str(archivo), ""))
            contador += 1

    conn.commit()
    conn.close()
    print(f"✅ ¡Hecho! Se registraron {contador} diagramas en la base de datos.")
    print("🔄 Ahora reinicia el servidor web (Ctrl+C y python app.py) y recarga el navegador.")

if __name__ == "__main__":
    sincronizar()