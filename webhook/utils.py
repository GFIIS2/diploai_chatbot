import time
from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException
from dataclasses import dataclass
from configuration import MAP_KIND_FUEL_TYPES, BOT_TYPE_LEX, BOT_TYPE_AI

@dataclass
class TwilioMessageSchema:
    from_: str
    to: str
    body: str
    media_url: list = None

def awslex_process_messages(messages:list):
    """
    Procesa una lista de mensajes y extrae el contenido de texto y las URLs de imágenes.

    Args:
        data (list): Lista de diccionarios con mensajes.

    Returns:
        tuple: Una tupla con dos elementos:
            - text_content (str): Todos los contenidos de texto concatenados.
            - url_list (list): Lista de URLs extraídas de los mensajes.
    """
    text_content = []
    url_list = []

    for message in messages:
        content_type = message.get('contentType')
        
        if content_type == 'PlainText':
            # Agregar el contenido al texto
            content = message.get('content', '')
            text_content.append(content)
        
        elif content_type == 'CustomPayload':
            # Procesar CustomPayload (asumiendo que 'content' es texto)
            content = message.get('content', '')
            text_content.append(content)
        
        elif content_type == 'ImageResponseCard':
            # Procesar ImageResponseCard
            image_response_card = message.get('imageResponseCard', {})
            # Extraer título y agregarlo al texto si existe
            title = image_response_card.get('title', '')
            if title:
                text_content.append(title)
            # Extraer subtítulo y agregarlo al texto si existe
            subtitle = image_response_card.get('subtitle', '')
            if subtitle:
                text_content.append(subtitle)
            # Extraer la URL de la imagen y agregarla a la lista de URLs
            image_url = image_response_card.get('imageUrl', '')
            if image_url:
                url_list.append(image_url)
            # Si hay botones u otros elementos, puedes procesarlos aquí si es necesario
        else:
            # Manejar otros tipos de contenido si es necesario
            pass

    # Concatenar todos los contenidos de texto en una sola cadena
    text_content = '\n'.join(text_content).strip()

    return text_content, url_list

def twilio_send_message(client:Client, params_twilio:TwilioMessageSchema, callback_status:bool=True):
    
    params = params_twilio.__dict__
    
    message_sid = None
    error_code = None
    error_message = None
    message_status = None
    
    try:
        message = client.messages.create(**params)
        message_sid = message.sid
        print(f'Mensaje enviado con SID: {message_sid}')
    except TwilioRestException as e:
        print(f'Error al enviar el mensaje: {e}')
        print(f'Código de error: {e.code}')
        print(f'Mensaje de error: {e.msg}')
        # Lógica adicional según el código de error
        raise(e)

    if callback_status:
        # Esperar un momento antes de consultar el estado
        time.sleep(5)

        # Obtener el estado actualizado del mensaje
        message_status = client.messages(message.sid).fetch().status
        print(f'El estado actual del mensaje es: {message_status}')

        if message_status in ['delivered', 'sent']:
            print('El mensaje fue enviado exitosamente.')
        elif message_status in ['undelivered', 'failed']:
            print('El mensaje no pudo ser entregado.')
            # Puedes obtener más detalles sobre el error
            error_code = client.messages(message.sid).fetch().error_code
            error_message = client.messages(message.sid).fetch().error_message
            print(f'Código de error: {error_code}')
            print(f'Mensaje de error: {error_message}')
            # Lógica adicional según el código de error
        else:
            print('El mensaje está en proceso de envío.')

    return {
        "message_sid": message_sid,
        "message_status": message_status,
        "error_code": error_code,
        "error_message": error_message, 
    }


import re

def normalize_text(text):
    """Normaliza el texto eliminando acentos y caracteres especiales, y convirtiéndolo a minúsculas."""
    # Convertir a minúsculas
    text = text.lower()
    # Reemplazar caracteres acentuados por sus equivalentes sin acento
    text = re.sub(
        r'[áàäâã]', 'a',
        re.sub(r'[éèëê]', 'e',
        re.sub(r'[íìïî]', 'i',
        re.sub(r'[óòöôõ]', 'o',
        re.sub(r'[úùüû]', 'u',
        re.sub(r'ñ', 'n', text))))))
    # Eliminar caracteres especiales y espacios extra
    text = re.sub(r'[^a-z0-9\s-]', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def create_option_mapping(slot_type_values):
    """Crea un mapeo de textos normalizados a sus claves de opción."""
    option_mapping = {}
    for key, values in slot_type_values.items():
        for value in values:
            normalized_value = normalize_text(value)
            option_mapping[normalized_value] = key
    return option_mapping

# Crear el mapeo una sola vez al inicio
# option_mapping = create_option_mapping(slot_type_values)

def handle_incoming_message(message, session_state={}):
    """Procesa el mensaje recibido y decide si manejarlo localmente o enviarlo a Amazon Lex."""

    if session_state and 'type' in session_state and session_state['type'] in (BOT_TYPE_LEX, BOT_TYPE_AI):
        print(f"Tipo de sesión ya definido: {session_state['type']}")
        return session_state['type']

    normalized_message = normalize_text(message)
    option = MAP_KIND_FUEL_TYPES.get(normalized_message)
    if option:
        # El mensaje coincide con una opción predefinida
        print(f"El mensaje coincide con la opción '{option}', llamar a amazon lex.")
        return BOT_TYPE_LEX
    else:
        # El mensaje no coincide, llamar a Amazon Lex
        print("El mensaje no coincide con ninguna opción, llamando a AI.")
        return BOT_TYPE_AI
