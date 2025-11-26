import os
import json
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime, timedelta, timezone
from pytz import timezone as pytz_timezone

TZ = pytz_timezone('America/Lima')

DB_CONNECT = os.getenv('DB_CONNECT')
db_host, db_user, db_password, db_database, db_schema = DB_CONNECT.split('||')

def create_connection():
    try:
        connection = psycopg2.connect(
            host=db_host,
            user=db_user,
            password=db_password,
            database=db_database
        )
        # Set the schema to facilitobotv3
        cursor = connection.cursor()
        cursor.execute(f"SET search_path TO {db_schema}")
        connection.commit()
        return connection
    except Exception as e:
        print(f"Error al conectar a la base de datos: {e}")
        return None


def register_users(connection, account_sid, profile_name, session_id):
    cursor = connection.cursor()
    cursor.execute(
        "INSERT INTO Users (user_id, profile_name, number) VALUES (%s, %s, %s)",
        (account_sid, profile_name, session_id))
    connection.commit()


def register_sessions(connection, account_sid, date_time_start, date_time_current):
    cursor = connection.cursor()
    cursor.execute(
        "INSERT INTO Sessions (user_id, created_at, updated_at) VALUES (%s, %s, %s) RETURNING session_id",
        (account_sid, date_time_start, date_time_current))
    last_id = cursor.fetchone()[0]
    print(f"El id de la sesión es: {last_id}")
    connection.commit()
    return last_id


def register_messages(connection, session_id, user_id, log_id, question, answer, satisfaction=None):
    now = datetime.now(timezone.utc)
    cursor = connection.cursor()
    cursor.execute(
        "INSERT INTO Messages (session_id, user_id, log_id, question, answer, satisfaction, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING message_id",
        (session_id, user_id, log_id, question, answer, satisfaction, now))
    last_id = cursor.fetchone()[0]
    connection.commit()
    return last_id


def register_logs(connection, 
                  completion_tokens,
                  prompt_tokens,
                  total_cost,
                  total_tokens,
                  metadata,
                  seconds,
                  success=True,
                  error=None):
    cursor = connection.cursor()

    # Convertir metadata a una cadena JSON
    metadata_json = json.dumps(metadata)

    cursor.execute(
        "INSERT INTO Logs (completion_tokens, prompt_tokens, total_cost, total_tokens, metadata, seconds, success, error) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING log_id",
        (completion_tokens, prompt_tokens, total_cost, total_tokens, metadata_json, seconds, success, error))
    last_id = cursor.fetchone()[0]
    connection.commit()
    return last_id


def get_user_with_user_id(connection, account_sid):
    cursor = connection.cursor()
    cursor.execute("SELECT * FROM Users WHERE user_id = %s", (account_sid,))
    result = cursor.fetchone()
    return result


def get_session_with_id(connection, session_id):
    cursor = connection.cursor()
    cursor.execute("SELECT * FROM Sessions WHERE session_id = %s", (session_id,))
    result = cursor.fetchone()
    return result


def update_finished_at_sessions(connection, session_id, date_time_end):
    cursor = connection.cursor()
    cursor.execute("UPDATE Sessions SET finished_at = %s WHERE session_id = %s", (date_time_end, session_id))
    connection.commit()


def update_updated_at_sessions(connection, session_id, date_time_current):
    cursor = connection.cursor()
    cursor.execute("UPDATE Sessions SET updated_at = %s WHERE session_id = %s", (date_time_current, session_id))
    connection.commit()


def get_history_message(connection, session_id, user_id):
    cursor = connection.cursor()
    cursor.execute("SELECT * FROM Messages WHERE session_id = %s AND user_id = %s", (int(session_id), user_id))
    result = cursor.fetchall()
    return result


# def get_last_session(connection, user_id):
#     cursor = connection.cursor()
#     cursor.execute("SELECT * FROM Sessions WHERE user_id = %s ORDER BY created_at DESC LIMIT 1", (user_id,))
#     result = cursor.fetchone()
#     return result


def register_history_with_session_id(connection, session_id, history):
    cursor = connection.cursor()
    cursor.execute("UPDATE Sessions SET history = %s WHERE session_id = %s", (history, session_id))


# def get_business_id(session_id):
#     connection = create_connection()
#     cursor = connection.cursor()
#     cursor.execute("SELECT * FROM Sessions WHERE session_id = %s", (session_id,))
#     result = cursor.fetchone()
#     return result

def update_flow_case_with_session_id(connection, session_id, business_id):
    cursor = connection.cursor()
    cursor.execute("UPDATE Sessions SET flow_case = %s WHERE session_id = %s", (business_id, session_id))
    connection.commit()



# -------------------- MANAGER SESSIONS ------------------


def user_exists(connection, user_id):
    """Verifica si un usuario existe en la base de datos."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
        return cursor.fetchone() is not None

def create_user(connection, user_id, profile_name, number):
    """Crea un nuevo usuario en la base de datos."""
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO users (user_id, profile_name, number)
            VALUES (%s, %s, %s)
        """, (user_id, profile_name, number))
        connection.commit()

def get_last_session(connection, user_id):
    """Obtiene la última sesión del usuario."""
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT *
            FROM sessions
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 1
        """, (user_id,))
        return cursor.fetchone()

def close_session(connection, session_id):
    """Cierra una sesión actualizando su estado y tiempo de finalización."""
    # now = datetime.now(tz=TZ)
    now = datetime.now(timezone.utc)
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE sessions
            SET state = 'CLOSED', updated_at = %s, finished_at = %s
            WHERE session_id = %s
        """, (now, now, session_id))
        connection.commit()

def create_new_session(connection, user_id, business_case_id=1):
    """Crea una nueva sesión para el usuario."""
    # now = datetime.now(tz=TZ)
    now = datetime.now(timezone.utc)
    print(now)
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO sessions (user_id, state, created_at, updated_at, business_case_id)
            VALUES (%s, 'OPENED', %s, %s, %s)
            RETURNING session_id
        """, (user_id, now, now, business_case_id))
        session_id = cursor.fetchone()[0]
        connection.commit()
        return session_id

def close_session_update_timestamps(connection, session_id):
    """
    Actualiza la fecha 'updated_at', 'finished_at' y cambia el estado a 'CLOSED' de una sesión específica.
    
    Args:
        connection: La conexión a la base de datos.
        session_id: El ID de la sesión que deseas actualizar.
    """
    now = datetime.now(timezone.utc)  # Usar la hora actual en UTC
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE sessions
            SET updated_at = %s, finished_at = %s, state = 'CLOSED'
            WHERE session_id = %s
        """, (now, now, session_id))
        connection.commit()

def update_session_metadata(connection, session_id, metadata):
    """
    Actualiza el campo 'metadata' de una sesión específica.

    Args:
        connection: La conexión a la base de datos.
        session_id: El ID de la sesión que deseas actualizar.
        user_id: El ID del usuario asociado a la sesión.
        metadata: Un diccionario que contiene los nuevos datos de 'metadata'.
    """
    metadata_json = json.dumps(metadata)
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE sessions
            SET metadata = %s, updated_at = NOW()
            WHERE session_id = %s
        """, (metadata_json, session_id))
        connection.commit()

def update_session_timestamp(connection, session_id):
    """
    Actualiza la fecha 'updated_at' de una sesión específica.
    
    Args:
        connection: La conexión a la base de datos.
        session_id: El ID de la sesión que deseas actualizar.
    """
    now = datetime.now(timezone.utc)  # Usar la hora actual en UTC
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE sessions
            SET updated_at = %s
            WHERE session_id = %s
        """, (now, session_id))
        connection.commit()

def update_session(connection, session_id, metadata=None):
    """
    Actualiza la fecha 'updated_at' de una sesión específica y opcionalmente actualiza 'metadata'.

    Args:
        connection: La conexión a la base de datos.
        session_id: El ID de la sesión que deseas actualizar.
        metadata (opcional): Un diccionario que contiene los nuevos datos de 'metadata'.
    """
    now = datetime.now(timezone.utc)  # Usar la hora actual en UTC

    with connection.cursor() as cursor:
        if metadata is not None:
            metadata_json = json.dumps(metadata)

            # Construir la consulta SQL para actualizar 'updated_at' y 'metadata'
            sql = """
                UPDATE sessions
                SET updated_at = %s,
                    metadata = %s
                WHERE session_id = %s
            """
            params = (now, metadata_json, session_id)
        else:
            # Construir la consulta SQL para actualizar solo 'updated_at'
            sql = """
                UPDATE sessions
                SET updated_at = %s
                WHERE session_id = %s
            """
            params = (now, session_id)

        cursor.execute(sql, params)
        connection.commit()