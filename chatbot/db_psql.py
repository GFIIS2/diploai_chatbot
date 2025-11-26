import os
import json
import psycopg2
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_community.chat_message_histories import ChatMessageHistory
from datetime import datetime, timedelta, timezone as dtzone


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

def get_history_message(connection, session_id, user_id):
    cursor = connection.cursor()
    cursor.execute("SELECT * FROM Messages WHERE session_id = %s AND user_id = %s", (int(session_id), user_id))
    result = cursor.fetchall()
    return result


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

def register_messages(connection, session_id, user_id, log_id, question, answer, satisfaction=None):
    now = datetime.now(dtzone.utc)
    cursor = connection.cursor()
    cursor.execute(
        "INSERT INTO Messages (session_id, user_id, log_id, question, answer, satisfaction, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING message_id",
        (session_id, user_id, log_id, question, answer, satisfaction, now))
    last_id = cursor.fetchone()[0]
    connection.commit()
    return last_id

def load_session_history(session_id: str, user_id:str) -> BaseChatMessageHistory:
    db = create_connection()
    chat_history = ChatMessageHistory()
    
    try:
        chat_sql_history = get_history_message(db, session_id, user_id) or []
        for row in chat_sql_history:
            _, _, _, _, user_text, ai_text, _, _ = row  
            user_text = user_text or ''
            ai_text = ai_text or '' 
            chat_history.add_user_message(user_text)
            chat_history.add_ai_message(ai_text)

    except Exception as e:
        print(e)
        # pass
    finally:
        db.close()

    return chat_history