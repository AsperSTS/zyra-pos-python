import fdb

# 1. Configura la ruta EXACTA a tu copia de la base de datos
# Usa la 'r' antes de la ruta para evitar errores con las barras invertidas en Windows
ruta_db = 'localhost:/Users/asper/Business/Agencia/Saas Tiendas/Zyra - Punto de venta/bd_eleventa/PDVDATA.FDB' 

# 2. Credenciales por defecto de Firebird
usuario = 'SYSDBA'
contrasena = 'masterkey' 

try:
    # 3. Establecer la conexión
    print("Intentando conectar a la base de datos...")
    conexion = fdb.connect(dsn=ruta_db, user=usuario, password=contrasena)
    print("¡Conexión exitosa a Eleventa!\n")

    # 4. Crear un cursor para ejecutar comandos SQL
    cursor = conexion.cursor()

    # Ejemplo: Obtener todas las tablas creadas por el usuario (ignorando las del sistema)
    sql_query = """
        SELECT RDB$RELATION_NAME 
        FROM RDB$RELATIONS 
        WHERE RDB$VIEW_BLK IS NULL AND RDB$SYSTEM_FLAG = 0;
    """
    
    cursor.execute(sql_query)
    tablas = cursor.fetchall()

    print("--- Tablas encontradas en la base de datos ---")
    for tabla in tablas:
        # .strip() elimina espacios en blanco extra al final del nombre
        print(f"- {tabla[0].strip()}")

    # 5. Cerrar la conexión (muy importante)
    conexion.close()

except fdb.DatabaseError as e:
    print(f"Error de base de datos. Verifica la ruta, el usuario o la contraseña.")
    print(f"Detalle del error: {e}")
except Exception as e:
    print(f"Ocurrió un error inesperado: {e}")