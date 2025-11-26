import json
import urllib.parse
import boto3
import os
import time
from sql_methods import *
from configuration import *
from twilio.rest import Client
from utils import TwilioMessageSchema, awslex_process_messages, twilio_send_message, handle_incoming_message
from datetime import datetime, timedelta
import requests
import io
from openai import OpenAI

# Configuración global
PROJECT_NAME = os.getenv('PROJECT_NAME')
TWILIO_ACCOUNT_SID = os.getenv('TWILIO_ACCOUNT_SID')
TWILIO_AUTH_TOKEN = os.getenv('TWILIO_AUTH_TOKEN')
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')

LEX_BOT_ID = os.getenv('LEX_BOT_ID')
LEX_BOT_ALIAS_ID = os.getenv('LEX_BOT_ALIAS_ID')
LEX_LOCALE_ID = os.getenv('LEX_LOCALE_ID')
S3_BUCKET_NAME = os.getenv('S3_BUCKET_NAME')
API_CHATBOT_AI = os.getenv('API_CHATBOT_AI')

MAX_TIME_SESSION_MINUTES = os.getenv('MAX_TIME_SESSION_MINUTES', 8)
MAX_TIME_SESSION_MINUTES = int(MAX_TIME_SESSION_MINUTES)

# Inicializar los clientes de Twilio y Amazon Lex
client_twilio = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
client_lex = boto3.client('lexv2-runtime')
client_s3 = boto3.client('s3')


def extract_user_data(params):
    return {
        'user_id': params.get('From', [None])[0],
        'wa_id': params.get('WaId', [None])[0],
        'profile_name': params.get('ProfileName', [None])[0],
        'addressed_to': params.get('To', [None])[0]
    }

def download_and_upload_to_s3(url, account_sid, auth_token):
    response = requests.get(url, auth=(account_sid, auth_token))
    audio_content = response.content
    file_name = f"audio_{os.urandom(8).hex()}.ogg"
    client_s3.put_object(Bucket=S3_BUCKET_NAME, Key=file_name, Body=audio_content)

    return file_name

def transcribe_audio_from_s3(file_name):
    client = OpenAI(api_key=OPENAI_API_KEY)

    s3_object = client_s3.get_object(Bucket=S3_BUCKET_NAME, Key=file_name)
    file_content = s3_object['Body'].read()

    audio_file = io.BytesIO(file_content)
    audio_file.name = file_name

    transcript = client.audio.transcriptions.create(
        model="whisper-1",
        file=audio_file,
        response_format="text"
    )

    return transcript

def parse_twilio_event(event):
    """Parsea el evento recibido desde Twilio y devuelve los parámetros relevantes."""
    params = urllib.parse.parse_qs(event['body']) if event.get('body') else event
    from_number = params.get('From', [None])[0]
    to_number = params.get('To', [None])[0]
    message_body = params.get('Body', [None])[0]
    session_id = params.get('WaId', [None])[0]
    latitude = params.get('Latitude', [None])[0]
    longitude = params.get('Longitude', [None])[0]
    message_type = params.get('MessageType', ['text'])[0]
    user_data = extract_user_data(params)

    coords = None
    if message_type == 'audio':
        try:
            print('AUDIO:')
            media_url = params.get('MediaUrl0', [None])[0]
            print('media_url:', media_url)

            file_name = download_and_upload_to_s3(media_url, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            print('s3 filename:', file_name)
            # return handle_audio_message(parsed_body)

            body = transcribe_audio_from_s3(file_name)
            print("Transcripción:", body)

            message_body = body
        except Exception as e:
            print(e)
            message_body = "No se pudo procesar el audio."

    else:
        if latitude and longitude:
            location = f"{latitude}:{longitude}"
            message_body = f'_EVAL_|{location}'
            coords = [latitude, longitude]

    return from_number, to_number, message_body, session_id, user_data, coords

def build_session_attributes(latitude, longitude):
    """Construye y devuelve los atributos de sesión si la ubicación está disponible."""
    session_attributes = {}
    if latitude and longitude:
        session_attributes['latitude'] = latitude
        session_attributes['longitude'] = longitude
    return session_attributes

def handle_message_coord(latitude, longitude):
    message_body = None
    if latitude and longitude:
        location = f"{latitude}:{longitude}"
        message_body = f'_EVAL_|{location}'
    return message_body

def check_session_expiration(session_id):
    """
    Verifica si la sesión en Amazon Lex ha expirado.
    
    Args:
        session_id (str): El ID de la sesión que quieres verificar.
        
    Returns:
        bool: True si la sesión ha expirado, False si la sesión sigue activa.
    """
    try:
        # Llamar a GetSession para obtener el estado de la sesión
        response = client_lex.get_session(
            botId=LEX_BOT_ID,
            botAliasId=LEX_BOT_ALIAS_ID,
            localeId=LEX_LOCALE_ID,
            sessionId=session_id
        )
        # Si la sesión existe, la sesión no ha expirado
        return False
    except client_lex.exceptions.ResourceNotFoundException:
        # Si no se encuentra la sesión, significa que ha expirado
        return True
    except Exception as e:
        # Manejar otros errores si es necesario
        print(f"Error al verificar la sesión: {e}")
        raise

def recognize_text_lex(session_id, message_body, session_attributes=None):
    """Envía el texto del usuario a Amazon Lex y obtiene la respuesta."""
    try:
        lex_response = client_lex.recognize_text(
            botId=LEX_BOT_ID,
            botAliasId=LEX_BOT_ALIAS_ID,
            localeId=LEX_LOCALE_ID,
            sessionId=session_id,
            text=message_body,
            # sessionState={'sessionAttributes': session_attributes} if session_attributes else None
        )
        return lex_response
    except Exception as e:
        print(f"Error al comunicarse con Amazon Lex: {e}")
        raise

def recognize_text_lex(session_id, message_body, session_attributes=None):
    """Envía el texto del usuario a Amazon Lex y obtiene la respuesta."""
    try:
        lex_request = {
            'botId': LEX_BOT_ID,
            'botAliasId': LEX_BOT_ALIAS_ID,
            'localeId': LEX_LOCALE_ID,
            'sessionId': session_id,
            'text': message_body
        }
        
        # Solo agrega sessionState si hay sessionAttributes
        if session_attributes:
            lex_request['sessionState'] = {'sessionAttributes': session_attributes}
        
        lex_response = client_lex.recognize_text(**lex_request)
        return lex_response
    except Exception as e:
        print(f"Error al comunicarse con Amazon Lex: {e}")
        raise

def notify_session_expired(to_number, from_number):
    """Envía un mensaje al usuario notificando que la sesión anterior ha expirado."""
    msg_text = "ℹ️ Su sesión anterior ha expirado debido a inactividad. 😊 No se preocupe, hemos iniciado una nueva sesión para usted."
    params = TwilioMessageSchema(
        from_=to_number,
        to=from_number,
        body=msg_text
    )
    try:
        response = twilio_send_message(client_twilio, params, callback_status=False)
        time.sleep(1)  # Esperar antes de enviar el siguiente mensaje para asegurar el orden correcto
    except Exception as e:
        print(f"Error al enviar notificación de sesión expirada a través de Twilio: {e}")
        raise

def send_twilio_message(to_number, from_number, msg_text, msg_media=[]):
    """Envía un mensaje al usuario a través de Twilio."""
    params = TwilioMessageSchema(
        from_=to_number,
        to=from_number,
        body=msg_text,
        media_url=msg_media
    )
    try:
        return twilio_send_message(client_twilio, params)
    except Exception as e:
        print(f"Error al enviar mensaje a través de Twilio: {e}")
        raise

def handle_session(connection, user_id, profile_name=None, number=None):
    """
    Maneja la lógica de sesión para un usuario dado.
    - Verifica si el usuario existe; si no, lo crea.
    - Obtiene la última sesión.
    - Valida el estado y tiempo de la sesión.
    - Crea o reutiliza la sesión según corresponda.
    """

    lex_session_expired = False
    init_session = True
    session_state = {}

    if not user_exists(connection, user_id):
        if profile_name is None or number is None:
            raise ValueError("Se requiere 'profile_name' y 'number' para crear un nuevo usuario.")
        create_user(connection, user_id, profile_name, number)
        # Después de crear el usuario, creamos una nueva sesión.
        print('# Después de crear el usuario, creamos una nueva sesión.')
        new_session_id = create_new_session(connection, user_id)
        return new_session_id, session_state, lex_session_expired, init_session

    last_session = get_last_session(connection, user_id)
    print('LAST SESSION:', last_session)
    if last_session:
        session_id = last_session['session_id']
        state = last_session.get('state')
        updated_at = last_session['updated_at']
        
        updated_at = updated_at.astimezone(TZ)
        print(session_id, state)

        if state == 'OPENED':
            # Validar si la sesión en Lex sigue activa
            lex_session_expired = check_session_expiration(str(session_id))
            if lex_session_expired:
                # La sesión en Lex ha expirado, cerramos la sesión y creamos una nueva
                print('# La sesión en Lex ha expirado, cerramos la sesión y creamos una nueva')
                close_session(connection, session_id)
                new_session_id = create_new_session(connection, user_id)
                return new_session_id, session_state, lex_session_expired, init_session

            # Verificar si la sesión ha expirado por tiempo
            time_diff = datetime.now(tz=TZ) - updated_at
            if time_diff < timedelta(minutes=MAX_TIME_SESSION_MINUTES):
                # Sesión vigente, se reutiliza.
                init_session = False
                session_state = last_session.get('metadata', {}) or {}
                print('# Sesión vigente, se reutiliza.')
                return session_id, session_state, lex_session_expired, init_session
            else:
                # Sesión expirada, se cierra y se crea una nueva.
                print('# Sesión expirada, se cierra y se crea una nueva.')
                close_session(connection, session_id)
                new_session_id = create_new_session(connection, user_id)
                lex_session_expired = True
                return new_session_id, session_state, lex_session_expired, init_session
        else:
            # Sesión cerrada u otro estado, se crea una nueva.
            print('# Sesión cerrada u otro estado, se crea una nueva.')
            new_session_id = create_new_session(connection, user_id)
            return new_session_id, session_state, lex_session_expired, init_session
    else:
        # No existe sesión previa, se crea una nueva.
        print('# No existe sesión previa, se crea una nueva.')
        new_session_id = create_new_session(connection, user_id)
        return new_session_id, session_state, lex_session_expired, init_session


def fetch_api_response(question, user_id, session_id, state):
    """
    Realiza una solicitud POST a la API y devuelve un diccionario con 'content' y 'metadata'.
    
    Args:
        question (str): La pregunta a enviar en el cuerpo de la solicitud.
        user_id (str): El ID del usuario.
        session_id (int): El ID de la sesión.
        state (dict): Estado de la session vigente

    Returns:
        dict: Un diccionario que contiene las claves 'content' y 'metadata' de la respuesta de la API.
    
    Raises:
        requests.exceptions.RequestException: Si ocurre un error al realizar la solicitud HTTP.
        ValueError: Si la respuesta no contiene las claves esperadas.
    """
    url = API_CHATBOT_AI
    headers = {'Content-Type': 'application/json'}
    api_body = {
        "question": question, 
        "metadata": {
            "user_id": user_id, 
            "session_id": session_id
        },
        "session_state":state
    }

    try:
        response = requests.post(url, headers=headers, json=api_body)
        response.raise_for_status()  # Verifica si la solicitud fue exitosa (código de estado 200-299)
        api_response = response.json()

        # Validar que la respuesta contenga las claves 'content' y 'metadata'
        if 'content' in api_response and 'metadata' in api_response:
            return api_response['content'], api_response['metadata']
        else:
            raise ValueError("La respuesta no contiene las claves 'content' y 'metadata'.")

    except requests.exceptions.RequestException as e:
        # Manejo de errores relacionados con la solicitud HTTP
        print(f"Error al realizar la solicitud: {e}")
        raise
    except ValueError as ve:
        # Manejo de errores relacionados con el contenido de la respuesta
        print(f"Error en el procesamiento de la respuesta: {ve}")
        raise



def lambda_handler(event, context):
    
    print(f'---------------------------')
    print(f'PROJECT_NAME: {PROJECT_NAME}')
    print(f'---------------------------')

    # Init Connection Database
    client_db = create_connection()

    # Parsear los datos enviados por Twilio
    from_number, to_number, message_body, _, user_data, coords = parse_twilio_event(event)
    # session_attributes = build_session_attributes(latitude, longitude)
    print("USER DATA:", user_data)
    print("MESSAGE:", message_body)
    print("COORDS:", coords)

    # Manage Session and User
    session_id, session_state, lex_session_expired, init_session = handle_session(client_db, user_data['user_id'], profile_name=user_data.get('profile_name',''), number=user_data.get('wa_id',0))
    session_id_lex = str(session_id)
    print("SESSION:", session_id)
    print("LEX EXPIRED:", lex_session_expired)
    print("INIT SESSION:", init_session)
    print("DB SESSION STATE:", session_state)

    # Notificar al usuario si la sesión ha expirado
    if lex_session_expired:
        notify_session_expired(to_number, from_number)

    # Send Init Message
    if init_session:
        response = send_twilio_message(to_number, from_number, MESSAGE_INIT_CONVERSATION)
        lex_response = recognize_text_lex(session_id_lex, 'hola')
        print("LEX RESPONSE INIT", lex_response)
        # Close Connection Database
        client_db.close()
        return {
            'statusCode': 200,
            'body': 'Mensaje procesado correctamente',
            'message_status': response
        }
    
    # Routing message
    type_bot = handle_incoming_message(message_body, session_state)

    if type_bot == BOT_TYPE_LEX:

        # Procesar la solicitud en Amazon Lex
        lex_response = recognize_text_lex(session_id_lex, message_body)
        print("LEX RESPONSE", lex_response)

        # MANAGE SESSION UPDATE
        # session_attributes = lex_response['sessionState'].get('sessionAttributes', {})
        type_dialog_action = lex_response['sessionState'].get('dialogAction', {}).get('type', None)
        slot_dialog_action = lex_response['sessionState'].get('dialogAction', {}).get('slotToElicit', None)

        if type_dialog_action == 'Close':
            close_session(client_db, session_id)
        else:
            # update_session_timestamp(client_db, session_id)
            update_session(client_db, session_id, {'type': type_bot})


        print("LEX DIALOG TYPE", type_dialog_action)

        # Procesar la respuesta de Lex y enviarla al usuario
        messages = lex_response.get('messages', [])
        print("LEX RESPONSE MESSAGES", messages)

        msg_text, msg_media = awslex_process_messages(messages)
        last_log_id = None

        print(f"msg_text: '{msg_text}'")
        print(f"msg_media: {msg_media}")

        state_bot = {}
    else:
        state_bot = session_state.get('state', {}) or {}
        
        if coords:
            lat, lng = coords
            message_body = f'Mis coordenadas son {lat}, {lng}'

        content, metadata = fetch_api_response(question=message_body, user_id=user_data['user_id'], session_id=session_id, state=state_bot)
        
        print('content:', content)
        print('metadata:', metadata)

        answer = content.get('answer')
        attachments = content.get('attachments', []) or []
        attachments = [media['url'] for media in attachments]
        finish = metadata.get('metadata',{}).get('finish', False)
        fuel_type = metadata.get('metadata',{}).get('schema', {}).get('fuel_type')
        coordinates = metadata.get('metadata',{}).get('schema', {}).get('coordinates')
        # coordinates = content.get('log_metadata',{}).get('coordinates')
        # fuel_type = content.get('log_metadata',{}).get('fuel_type')

        new_state_bot = {}
        if coordinates:
            new_state_bot['coordinates'] = coordinates
        if fuel_type:
            new_state_bot['fuel_type'] = fuel_type

        state_bot = state_bot.update(**new_state_bot)

        if finish:
            close_session(client_db, session_id)
        else:
            # update_session_timestamp(client_db, session_id)
            update_session(client_db, session_id, {'type': type_bot, 'state': state_bot})

        msg_text = answer
        msg_media = attachments
        print(f"msg_text: '{msg_text}'")
        print(f"msg_media: {msg_media}")

        last_log_id = register_logs(client_db, **metadata)

    # Set state session (metadata)
    # if not session_state:
    #     new_session_state = {'type': type_bot, 'state': state_bot}
    #     update_session_metadata(client_db, session_id, metadata=new_session_state)

    # Enviar el mensaje de respuesta
    response = send_twilio_message(to_number, from_number, msg_text, msg_media)

    # Registrar memoria historial
    message_id = register_messages(client_db, session_id, user_data['user_id'], last_log_id, message_body, msg_text)
    print('message_id:', message_id)

    # Close Connection Database
    client_db.close()

    return {
        'statusCode': 200,
        'body': 'Mensaje procesado correctamente',
        'message_status': response
    }
