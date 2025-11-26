from chains import *
from prompts import PARTIAL_VARIABLES
import re
import os, sys
from langchain_community.callbacks import get_openai_callback
from datetime import datetime
from pytz import timezone
import time
TZ = timezone('America/Lima')

URL_IMAGE_COORDS="https://osinergmintest.s3.amazonaws.com/Twilio-Osinergmin.jpeg"
PATTERN_IMAGE_MAP = r'\b(compartir|proporcionarme|brindar|compartas|necesito)[^.;\n]*(ubicación|coordenadas)[^.;\n]*(actual|geográficas)'

def validate_reg_exp(pattern, text):
    match = re.search(pattern, text, re.IGNORECASE)    
    return True if match else False

def process_output_response(meta:dict):
    new_log = {}
    try:
        aux = meta['schema'].dict()
        _ = aux.pop('ai_message', None)
        new_log.update(aux)
    except:
        pass

    try:
        new_log['rephrase'] = meta['rephrase']
    except:
        pass

    try:
        new_log['answer'] = meta['answer']
    except:
        pass
    
    return new_log

def generate_log(pricing=None, seconds=0, success=True, error=None, extra={}):
    try:
        data = {
            "total_tokens": pricing.total_tokens,
            "prompt_tokens": pricing.prompt_tokens,
            "completion_tokens": pricing.completion_tokens,
            "total_cost": pricing.total_cost   
        }
        print(f'Total Tokens: {pricing.total_tokens}')
        print(f'Total Cost: {pricing.total_cost}')
    except Exception:
        data = {
            "total_tokens": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_cost": 0   
        }
        
    data['success'] = success
    data['seconds'] = seconds
    data['error'] = error
    data['metadata'] = extra
    return data

def process_chain_simple(params:dict, config:dict):
    print('[SIMPLE]')
    chain_simple = create_chain_qa_simple()    
    output = chain_simple.invoke(params, config={"configurable": config})
    return output

def process_chain_support(params:dict, config:dict, params_chain:dict={}):
    print('[RAG:SUPPORT]')
    chain_rag_support = create_chain_rag(**params_chain)
    output = chain_rag_support.invoke(params, config={"configurable": config})
    return output

def process_chain_fuel(params:dict, config:dict, params_chain:dict={}):
    print('[RAG:FUEL]')
    chain_ext_fuel = create_chain_extractor(**params_chain)
    _output_ = chain_ext_fuel.invoke(params, config={"configurable": config})
    output = process_extractor_response(_output_['schema'].dict())  
    attachment = []

    answer = output.get('answer')
    fuel_type = output.get('fuel_type')
    current_step = output.get('current_step')
    next_step = output.get('next_step')
    coordinates = output.get('coordinates')

    if (current_step == 2 or next_step == 2) and validate_reg_exp(PATTERN_IMAGE_MAP, answer):
        attachment = [{
            "url": URL_IMAGE_COORDS,
            "type": "image"
        }]

    if (current_step == 3 or next_step == 3 or answer == 'API') and coordinates and len(coordinates)==2:
        print('Llamar api osinergmin')
        fuel_type_code = FUEL_TYPE_CODES.get(fuel_type)
        params_coords = { 'lat': coordinates[0], 'lng': coordinates[1], 'type': fuel_type_code}
        output['answer'] = MESSAGE_API_COORD.format_map(params_coords)
        attachment = []

    return output, attachment

def process_chain_fuel_ubigeo(params:dict, config:dict, place:str, collection_name:str, params_chain:dict={}):
    print('[RAG:FUEL_UBIGEO]')
    vectorstore_ubigeo = get_vectorstore(collection_name)
    chain_ext_fuel_ubigeo = create_chain_extractor(**params_chain)

    _output_ = chain_ext_fuel_ubigeo.invoke(params, config={"configurable": config})
    output = process_extractor_response(_output_['schema'].dict())  

    answer = output.get('answer')
    fuel_type = output.get('fuel_type')
    current_step = output.get('current_step')
    next_step = output.get('next_step')
    ubigeo = None
    
    if (current_step == 2 or next_step == 2 or answer == 'API') and (fuel_type and fuel_type != 'NONE'): # Nuevo
        print('Llamar api osinergmin ubigeo')
        print(fuel_type)
        ubigeo = get_ubigeo(place, vectorstore=vectorstore_ubigeo)
        ubigeo = ubigeo[0].metadata
        text_place = f"{ubigeo['dep']} / {ubigeo['prov']} / {ubigeo['dist']}"
        fuel_type_code = FUEL_TYPE_CODES.get(fuel_type)                

        print(fuel_type_code)
        url_maps = generate_url_maps_by_ubigeo(code=fuel_type_code, distance='1C', ubigeo=ubigeo['ubigeo'])

        params = { 'ubigeo': ubigeo['ubigeo'], 'place': text_place, 'type': fuel_type, 'url': url_maps}
        output['answer'] = MESSAGE_API_COORD_UBIGEO.format_map(params)
    
    return output, ubigeo

def process_chain_fuel_ubigeo_best_price(params:dict, config:dict, place:str, collection_name:str, params_chain:dict={}):
    print('[RAG:FUEL_UBIGEO_BEST_PRICE]')
    vectorstore_ubigeo = get_vectorstore(collection_name)
    chain_ext_fuel_ubigeo_best_price = create_chain_extractor(**params_chain)

    _output_ = chain_ext_fuel_ubigeo_best_price.invoke(params, config={"configurable": config})
    output = process_extractor_response(_output_['schema'].dict())  

    answer = output.get('answer')
    fuel_type = output.get('fuel_type')
    current_step = output.get('current_step')
    next_step = output.get('next_step')
    ubigeo = None
    
    if current_step == 2 or next_step == 2 or answer == 'API':
        print('Llamar api osinergmin ubigeo best price')
        ubigeo = get_ubigeo(place, vectorstore=vectorstore_ubigeo)
        ubigeo = ubigeo[0].metadata
        fuel_type_code = FUEL_TYPE_CODES.get(fuel_type)                        
        output['answer']  = generate_url_maps_by_ubigeo_best_price(fuel_type_code, '35k', ubigeo['ubigeo']) # Nuevo
        # log_metadata['ubigeo'] = ubigeo 
        # log_metadata['fuel_type_code'] = fuel_type_code 
    
    return output, ubigeo


def process_citations(citations:list=None):
    citations_list = []
    if citations:
        for _ in citations:
            r_meta = _.metadata
            r_content = _.page_content    
            citations_list.append({'content': r_content, 'metadata':r_meta})
    return citations_list

def chain_run(
    question:str, 
    k_top:int=3,
    partial_variables:dict={},
    session_state:dict={},
    config:dict={}):
        
    time_local = datetime.now(tz=TZ)
    time_local = time_local.strftime('%d/%m/%Y %H:%M:%S')
    attachment = []
    output = {}
    
    chain_analyze = create_chain_analyze()
    
    # STEP 1: Analyze Conversation
    output_analyze = chain_analyze.invoke({"input": question}, config={"configurable": config})
    metadata = process_analyze_response(output_analyze['schema'].dict())    
    condense = metadata['rephrase']
    intent = metadata['intent']
    place = metadata['place']
    
    # STEP 2: State Conversation
    state_fuel_type = ''
    state_coords = ''
    if session_state:
        state_fuel_type = session_state.get('fuel_type', '')
        state_lat = session_state.get('latitude', '')
        state_lng = session_state.get('longitude', '')
        state_coords = f'{state_lat}, {state_lng}' if state_lat and state_lng else ''

    # Respuesta de la AI
    if (not metadata.get("retrieval") and intent == IntentType.SUPPORT.name) or metadata.get("finish") or metadata.get("transfer"):
        # [Respuestas simple y cortas]
        params = {**partial_variables, "datetime": time_local, "input": question}
        output = process_chain_simple(params, config=config)
        
    else:
        if intent == IntentType.SUPPORT.name:
            # [Respuestas de soporte con RAG]
            params_chain = {"collection_name": QDRANT_COLLECTION_DB, "k_top": k_top, "with_rephrase": False}
            params = {**partial_variables, "datetime": time_local, "input": question, "condense": condense}
            output = process_chain_support(params, config=config, params_chain=params_chain)
 
        elif intent == IntentType.FUEL.name:
            # [Respuestas sobre combustibles + coordenadas]
            params_chain = {"custom_prompt": PROMPT_CUSTOM_FUEL, "custom_schema": FuelSchema}
            params = {"input": question, "state_fuel_type": state_fuel_type, "state_coords": state_coords}
            output, attachment = process_chain_fuel(params, config=config, params_chain=params_chain)
            metadata['schema'] = output.copy()
            _ = metadata['schema'].pop('answer', None)
                
        elif intent == IntentType.FUEL_UBIGEO.name:
            # [Respuestas sobre combustibles + ubigeo]
            params_chain = {"custom_prompt": PROMPT_CUSTOM_FUEL_UBIGEO, "custom_schema": FuelSchemaUbigeo}
            params = {"input": question}
            output, ubigeo = process_chain_fuel_ubigeo(params, config=config, place=place ,collection_name=QDRANT_COLLECTION_DB_UBIGEO, params_chain=params_chain)
            metadata['schema'] = output.copy()
            metadata['schema']['ubigeo'] = ubigeo
            _ = metadata['schema'].pop('answer', None)
            
        elif intent == IntentType.FUEL_UBIGEO_BEST_PRICE.name:
            # [Respuestas sobre combustibles + ubigeo + mejor precio]
            params_chain = {"custom_prompt": PROMPT_CUSTOM_FUEL_UBIGEO_BEST_PRICE, "custom_schema": FuelSchemaUbigeo}
            params = {"input": question}
            output, ubigeo = process_chain_fuel_ubigeo_best_price(params, config=config, place=place ,collection_name=QDRANT_COLLECTION_DB_UBIGEO, params_chain=params_chain)
            metadata['schema'] = output.copy()
            metadata['schema']['ubigeo'] = ubigeo
            _ = metadata['schema'].pop('answer', None)
            
    print('RESPONSE:', output)
    print('METADATA:', metadata)
        
    answer = output['answer']
    aux_meta = process_output_response(output)
    response = {
        'question': question, 
        'answer': answer, 
        'citations': process_citations(output.get('context')), 
        'satisfaction': metadata.get('satisfaction', None)
    }   
    metadata.update({**aux_meta, **response})
    _ = metadata.pop('citations', None)
    _ = metadata.pop('sentiments', None)
    _ = metadata.pop('answer', None)
    _ = metadata.pop('question', None)
    
    return response, metadata, attachment

def invoke(question:str, metadata:dict, session_state:dict={}):
    
    print("Starting process...")
    started_time = time.time()
    
    # Metadata
    # --------
    # collection_name = metadata.get('chatbotId')
    # collection_name = QDRANT_COLLECTION_DB
    
    configuration = {
        "user_id": metadata.get('user_id'),
        "session_id": metadata.get('session_id'),
        "max_tokens_memory": 600,
        "model_name": GPT_MODEL
    }
    
    # Get Configuration Metadata
    # --------------------------
    partial_variables_prompt = PARTIAL_VARIABLES.copy()
    _business_case_ = partial_variables_prompt.get('business_case', BUSINESS_CASE)
    _k_top_ = partial_variables_prompt.get('k_top_retrieval', 3)
    _k_top_ = min(_k_top_, 5)
    
    # Invoke chatbot
    # --------------
    with get_openai_callback() as cb:
        try:
            out, meta, attachments = chain_run(
                question=question,
                k_top=_k_top_,
                partial_variables=partial_variables_prompt,
                session_state=session_state,
                config=configuration
            )
            
            print("End process...")
            stopped = time.time()
            duration = stopped - started_time
            duration_seconds = f"{duration:.4f}"
            print(f"Seconds {duration_seconds}")

            # Set Log Metadata
            # ----------------

            log_data = generate_log(cb, success=True, seconds=duration, extra=meta)

            # Response
            # --------
            response = {}
            response['content'] = out
            response['content']['attachments'] = attachments
            response['metadata'] = log_data
            return response
        
        except Exception as e:
            print('Exception')
            print(e)
            
            stopped = time.time()
            duration = stopped - started_time
            duration_seconds = f"{duration:.4f}"
            print(f"Seconds {duration_seconds}")
            
            log_data = generate_log(cb, success=False, seconds=duration, error=str(e))
            raise(e)
        