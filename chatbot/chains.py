
from prompts import *
from db_psql import load_session_history
import os, sys
import enum
import re
import requests
from typing import Dict, List, Optional, Sequence, Callable
from langchain_openai import ChatOpenAI
from langchain_openai import OpenAIEmbeddings
from langchain_community.vectorstores import Qdrant

from langchain.chains import create_history_aware_retriever, create_retrieval_chain
from langchain.chains.combine_documents import create_stuff_documents_chain
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder, PromptTemplate
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, trim_messages
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableParallel, RunnablePassthrough, RunnableLambda, RunnableMap, RunnableAssign
from langchain_core.output_parsers import StrOutputParser
from langchain_core.vectorstores import VectorStoreRetriever
from langchain_community.chat_message_histories import ChatMessageHistory
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder, SystemMessagePromptTemplate, HumanMessagePromptTemplate
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_core.chat_history import BaseChatMessageHistory
from langchain.globals import set_debug
from langchain_core.runnables import ConfigurableFieldSpec
# from langchain_core.pydantic_v1 import BaseModel, Field, create_model
from langchain_community.callbacks import get_openai_callback
from pydantic import BaseModel, Field, create_model

from datetime import datetime
from pytz import timezone
import time
set_debug(False)

TZ = timezone('America/Lima')
# os.environ["OPENAI_API_KEY"] = getpass.getpass()
OPENAI_EMB_SMALL = 'text-embedding-3-small'
OPENAI_EMB_LARGE = 'text-embedding-3-large'
GPT_MODEL_4 = "gpt-4o"
GPT_MODEL_4_MINI = "gpt-4o-mini"
GPT_MODEL = GPT_MODEL_4_MINI
GPT_TEMPERATURE = os.getenv('GPT_TEMPERATURE', 0.3)

OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
OPENAI_API_ORG = os.getenv('OPENAI_API_ORG')
QDRANT_URL = os.getenv('DB_QDRANT_URL')
QDRANT_API_KEY = os.getenv('DB_QDRANT_API_KEY')
BUSINESS_CASE = os.getenv('PROJECT_NAME', 'facilito-osinergmin')
QDRANT_COLLECTION_DB = 'db-testing-osinergmin'
QDRANT_COLLECTION_DB_UBIGEO = 'db-testing-osinergmin-ubigeo'

LLM_CHAT = lambda model_name=GPT_MODEL, temperature=GPT_TEMPERATURE: ChatOpenAI(model=model_name, temperature=temperature, openai_api_key=OPENAI_API_KEY)
LLM_EMBEDDINGS = lambda model_name=OPENAI_EMB_LARGE : OpenAIEmbeddings(model=model_name, openai_api_key=OPENAI_API_KEY)

# UTILS
# -----
def get_memory_optimized(max_tokens:int=245, model_name:str = GPT_MODEL):
    llm = LLM_CHAT(model_name=model_name)
    trimmer = trim_messages(
        max_tokens=max_tokens,
        strategy="last", 
        token_counter=llm,
        include_system=False,
        allow_partial=True,
    )
    return trimmer
    
def get_session_history(user_id: str, session_id: str, max_tokens_memory:int, model_name:str) -> BaseChatMessageHistory:
    trimer_messages = get_memory_optimized(max_tokens_memory, model_name)
    messages = load_session_history(session_id, user_id)
    messages = trimer_messages.invoke(messages.messages)
    chat_messages = ChatMessageHistory(messages=messages)
    return chat_messages

def get_session_history_small(user_id: str, session_id: str, max_tokens_memory:int, model_name:str) -> BaseChatMessageHistory:
    _session_id_ = f'{session_id}'
    trimer_messages = get_memory_optimized(200, model_name)
    messages = load_session_history(session_id, user_id)
    messages = trimer_messages.invoke(messages.messages)
    chat_messages = ChatMessageHistory(messages=messages)
    return chat_messages

# VECTOR STORE 
# -----------
def get_vectorstore(collection_name:str, model_name:str=OPENAI_EMB_LARGE):
    embedding = LLM_EMBEDDINGS(model_name=model_name)
    vectorstore = Qdrant.from_existing_collection(
        embedding=embedding,
        url=QDRANT_URL, 
        api_key=QDRANT_API_KEY,
        collection_name=collection_name,
        path=None
    )
    return vectorstore


# AI CHAIN QA SIMPLE
# ------------------
def build_simple_chain_with_history(
    llm: Runnable,
    qa_prompt: ChatPromptTemplate,
    fn_session_history: Callable,
) -> Runnable:

    # Construimos un chain que responde preguntas simples
    question_answer_chain = (
        RunnablePassthrough()
        | RunnableAssign({'answer': qa_prompt | llm | StrOutputParser()})
    )

    # Agregamos la historia de la conversacion al chain
    simple_history_chain = RunnableWithMessageHistory(
        question_answer_chain,
        fn_session_history,
        input_messages_key="input",
        history_messages_key="chat_history",
        output_messages_key="answer",
        history_factory_config=HISTORY_FACTORY_CONFIG,
    )
    return simple_history_chain

def create_chain_qa_simple():
    llm_instance = LLM_CHAT()
    qa_prompt = ChatPromptTemplate.from_messages(
        [
            SystemMessagePromptTemplate.from_template(PROMPT_QA_SIMPLE),
            MessagesPlaceholder("chat_history"),
            HumanMessagePromptTemplate.from_template('{input}')
        ]
    )
    chain = build_simple_chain_with_history(
        llm_instance, qa_prompt, 
        fn_session_history=get_session_history_small,
    )
    return chain


# AI CHAIN CONDENSE QUESTION
# --------------------------
def create_chain_rephrase():
    llm = LLM_CHAT()
    rephrase_prompt = ChatPromptTemplate.from_messages(
        [
            SystemMessage(content=PROMPT_CONDENSE_QUESTION),
            MessagesPlaceholder("chat_history"),
            HumanMessagePromptTemplate.from_template('{input}')
        ]
    )
    
    rephrase_chain = (
        RunnablePassthrough()
        | RunnableAssign({'answer': rephrase_prompt | llm | StrOutputParser()}) 
    )
    
    rephrase_history_chain = RunnableWithMessageHistory(
        rephrase_chain,
        get_session_history_small,
        input_messages_key="input",
        history_messages_key="chat_history",
        output_messages_key="answer",
        history_factory_config=HISTORY_FACTORY_CONFIG
    )
    return rephrase_history_chain


# AI CHAIN RAG WITH HISTORY
# -------------------------
# Construimos un chain de tipo RAG con historia
def build_rag_chain_with_history(
    retriever: VectorStoreRetriever,
    llm: Runnable,
    rephrase_prompt: ChatPromptTemplate,
    qa_prompt: ChatPromptTemplate,
    fn_session_history: Callable
) -> Runnable:
    
    if rephrase_prompt:
        # Construimos un chain que recupera documentos de un retriever para responder preguntas
        rag_chain = (
            RunnablePassthrough()
            | RunnableAssign({'condense': rephrase_prompt | llm | StrOutputParser()}) 
            | RunnableAssign({'context': (lambda text: text['condense']) | retriever})
            | RunnableAssign({'answer': qa_prompt | llm | StrOutputParser()})
        )
    else:
        rag_chain = (
            RunnablePassthrough()
            | RunnableAssign({'context': (lambda text: text['condense']) | retriever})
            | RunnableAssign({'answer': qa_prompt | llm | StrOutputParser()})
        )

    # Agregamos la historia de la conversacion al chain
    rag_history_chain = RunnableWithMessageHistory(
        rag_chain,
        fn_session_history,
        input_messages_key="input",
        history_messages_key="chat_history",
        output_messages_key="answer",
        history_factory_config=HISTORY_FACTORY_CONFIG
    )
    return rag_history_chain

def create_chain_rag(collection_name:str, k_top:int=3, with_rephrase:bool=False):
    
    if with_rephrase:
        rephrase_q_prompt = ChatPromptTemplate.from_messages(
            [
                SystemMessage(content=PROMPT_CONDENSE_QUESTION),
                MessagesPlaceholder("chat_history"),
                HumanMessagePromptTemplate.from_template('{input}')
            ]
        )
    else:
        rephrase_q_prompt = None

    qa_prompt = ChatPromptTemplate.from_messages(
        [
            SystemMessagePromptTemplate.from_template(PROMPT_QA_RAG),
            MessagesPlaceholder("chat_history"),
            HumanMessagePromptTemplate.from_template('{input}')
        ]
    )

    vectorstore = get_vectorstore(collection_name=collection_name)
    retriever_instance = vectorstore.as_retriever(search_kwargs={"k":k_top})
    llm_instance = LLM_CHAT()

    chain = build_rag_chain_with_history(
        retriever=retriever_instance,
        llm=llm_instance,
        rephrase_prompt=rephrase_q_prompt,
        qa_prompt=qa_prompt,
        fn_session_history=get_session_history
    )
    return chain

# AI CHAIN CONTACT
# ----------------
def generate_prompt_arg_contact(data:dict={}):
    contact = data.get('arg_contact')
    if contact:
        contact_list = []
        for key, value in contact.items():
            if value:
                contact_list.append(f'- {key}: {value}')
        partial_contact = f'{os.linesep}'.join(contact_list)
    else:
        partial_contact = 'null'
    return partial_contact

def generate_prompt_arg_contact_template(data:dict={}):
    contact_template = data.get('arg_contact_template')
    if contact_template:
        contact_list = []
        for key, value in contact_template.items():
            if value:
                contact_list.append(f'    - {key} ({value.get("description")})')
        partial_contact_template = f'{os.linesep}'.join(contact_list)
    else:
        partial_contact_template = '    No hay datos requeridos'
    return partial_contact_template
    
def generate_schema_contact(contact_template:dict={}):
    # Crear los campos dinámicamente a partir del JSON
    fields = {
        field_name: (eval(field_info['type']), Field(default=field_info.get('default'), description=field_info.get('description')))
        for field_name, field_info in contact_template.items()
    }

    # Crear el modelo dinámico
    ClientInfo = create_model('ClientInfo', **fields)
    
    class AnswerSchema(BaseModel):
        current_step: int = Field(
            description="Numero de objetivo en el que se encuentra el cliente.",
            examples=[]
        )
        next_step: int = Field(
            description="Predice el numeral del siguiente objetivo al que deberia ir el cliente para continuar con la conversación."
        )
        contact: Optional[ClientInfo] = Field(
            description="Información para contactar al cliente.",
        )
        # ai_message: str = Field(description="Debes generar un mensaje que mantenga la interaccion de la conversacion con el cliente para cumplir con los objetivos. Debes utilizar emojis y lenguaje markdown para mejorar la interaccion con el cliente.")
        ai_message: str = Field(description="Debes generar un mensaje que cumpla con el objetivo en el que se encuentra la conversacion. Debes utilizar emojis y lenguaje markdown para mejorar la interaccion con el cliente.")

    return ClientInfo, AnswerSchema
    
def validate_contact(arg_contact, schema):
    data = schema(**arg_contact)
    validated = True
    for key, value in data.dict().items():
        if not value:
            validated = False
            break
    return validated

def update_contact(old_contact:dict, new_contact:dict):
    aux_contact = {}
    out_contact = old_contact.copy()
    for key, value in new_contact.items():
        if value and old_contact.get(key) != value:
            aux_contact[key] = value

    update = True if aux_contact else False
    out_contact.update(aux_contact)
    return update, out_contact
    
def create_chain_contact(contact_template:dict) -> [object, object]:
    
    llm_instance = LLM_CHAT()
    schema_contact, schema_answer = generate_schema_contact(contact_template)
    
    contact_prompt = ChatPromptTemplate.from_messages(
        [
            SystemMessagePromptTemplate.from_template(PROMPT_CONTACT),
            MessagesPlaceholder("chat_history"),
            HumanMessagePromptTemplate.from_template('{input}')
        ]
    )
    
    contact_chain = (
        RunnablePassthrough()
        | RunnableAssign({'contact': generate_prompt_arg_contact | StrOutputParser()}) 
        | RunnableAssign({'contact_template': generate_prompt_arg_contact_template | StrOutputParser()}) 
        | RunnableAssign({'schema': contact_prompt | llm_instance.with_structured_output(schema=schema_answer)})
        | RunnableAssign({'answer': (lambda text: text['schema'].ai_message)})
    )
    
    # Agregamos la historia de la conversacion al chain
    contact_history_chain = RunnableWithMessageHistory(
        contact_chain,
        get_session_history,
        input_messages_key="input",
        history_messages_key="chat_history",
        output_messages_key="answer",
        history_factory_config=HISTORY_FACTORY_CONFIG
    )
    return contact_history_chain, schema_contact


# AI CHAIN ANALYZE
# ----------------

class TypesSentiment(enum.Enum):
    satisfied = "satisfied"
    neutral = "neutral"
    dissatisfied = "dissatisfied"

class IntentType(enum.Enum):
    SUPPORT = "soporte"
    FUEL = "gasolinas"
    FUEL_UBIGEO = "gasolinas-ubigeo"
    FUEL_UBIGEO_BEST_PRICE = "gasolinas-ubigeo-best-price"   # Nuevo

class AnalyzeQuestion(BaseModel):
    rephrase: str = Field(description=PROMPT_CONDENSE_QUESTION)
    lugar: Optional[str] = Field(
        description="Nombre propio del lugar, departamento o provincia o dristrito que el cliente solicita informacion.",
        examples=[
            ("quiero gasolineras en Lima Barranco", 'lima barranco'),
            ("quiero combustible de San Juan", 'San Juan'),
            ("buscar en el distrito de Breña", 'distrito de breña'),
        ],
        default= None
    )
    intencion: Optional[str] = Field(
        description=(
            "Identifica la intención de la ultima pregunta del cliente, debes analizar toda la conversacion para ser mas preciso."
            "Las unicas opciones son:"
            "- SUPPORT: consultas generales, poco especificas."
            "- FUEL: consultas sobre alguna gasolina especifica."
            "- FUEL_UBIGEO: consulta sobre gasolinas en algun distrito o ciudad especifica."
            "- FUEL_UBIGEO_BEST_PRICE: consulta sobre el mejor precio o precio mas bajo para gasolinas."
        ),
        examples=[
            ("Que es osinegmin", str(IntentType.SUPPORT.name)),
            ("Que es GNV", str(IntentType.SUPPORT.name)),
            ("tienes GNV o premium", str(IntentType.FUEL.name)),
            ("necesito combustible en el distrito del Callao", str(IntentType.FUEL_UBIGEO.name)),
            ("gasolinera en/de/del miraflores ", str(IntentType.FUEL_UBIGEO.name)),
            ("quiero buscar el mejor precio en Lince", str(IntentType.FUEL_UBIGEO_BEST_PRICE.name)),  # Nuevo          
            ("quiero gasolina premium / GNV / Regular / GLP", str(IntentType.FUEL.name)),
            ("como puedo buscar gasolineras cercanas?", str(IntentType.SUPPORT.name)),            
            ("quiero buscar gasolineras", str(IntentType.FUEL.name)),
            ("quiero buscar gasolineras en Lince", str(IntentType.FUEL_UBIGEO.name)),
            ("el precio mas bajo", str(IntentType.FUEL_UBIGEO_BEST_PRICE.name)), # Nuevo
            ("busca combustible en Lima. combustible premium / GNV / Regular / GLP", str(IntentType.FUEL_UBIGEO.name)),
        ],
        default= None   
    )
    # intencion: Optional[IntentType] = Field(
    #     description="Identifica la intención de la ultima pregunta del cliente, debes analizar toda la conversacion para ser mas preciso.",
    #     examples=[
    #         ("Que es osinegmin", str(IntentType.SUPPORT)),
    #         ("Que es GNV", str(IntentType.SUPPORT)),
    #         ("tienes GNV o premium", str(IntentType.FUEL)),
    #         ("necesito combustible en el distrito del Callao", str(IntentType.FUEL_UBIGEO)),
    #         ("gasolinera en/de/del miraflores ", str(IntentType.FUEL_UBIGEO)),
    #         ("quiero buscar el mejor precio en Lince", str(IntentType.FUEL_UBIGEO_BEST_PRICE)),  # Nuevo          
    #         ("quiero gasolina premium / GNV / Regular / GLP", str(IntentType.FUEL)),
    #         ("como puedo buscar gasolineras cercanas?", str(IntentType.SUPPORT)),            
    #         ("quiero buscar gasolineras", str(IntentType.FUEL)),
    #         ("quiero buscar gasolineras en Lince", str(IntentType.FUEL_UBIGEO)),
    #         ("el precio mas bajo", str(IntentType.FUEL_UBIGEO_BEST_PRICE)), # Nuevo
    #         ("busca combustible en Lima. combustible premium / GNV / Regular / GLP", str(IntentType.FUEL_UBIGEO)),
    #     ],
    #     default= None   
    # )
    sentimiento: Optional[TypesSentiment] = Field(
        description="Identifica el sentimiento de la ultima pregunta del cliente.",
        examples=[
            ("No puedo ingresar la app", str(TypesSentiment.neutral)),
            ("No me llega el código", str(TypesSentiment.neutral)),
            ("No deseo tener más el servicio", str(TypesSentiment.neutral)),
            ("No carga el app", str(TypesSentiment.neutral))
        ]
    )
    transferir: bool = Field(
        description="True si el cliente desea seguir la conversacion con un agente humano, o si se encuentra insatisfecho y false en cualquier otro caso",
        examples=[
            ("Derivar a agente", True),
            ("Gracias por tu respuesta", False),
            ("Transferir a agente", True),
            ("Como puedo comprar ...", False),
            ("Transferencia", True),
            ("quiero un combustible ...", False),
            ("Derivación", True),
            ("Pasame con un ejecutivo", True),
            ("No me es util esta informacion", True)
        ],
        default= False
    )
    continuar: bool = Field(
        description="True si el cliente demuestra interes para seguir conversando y False cualquier otro caso",
        examples=[
            ("gracias, es todo", False),
            ("Tengo mas consultas", True),
            ("No tengo mas preguntas", False),
            ("No puedo acceder a mi cuenta", True),
            ("continua mi problema", True),
            ("Terminar", False),
            ("Asistente:¿Tienes alguna consulta adicional?\n Cliente:No", False),
            ("si puedes ayudarme", True)
        ],
        default= True
    )
    short_answer: bool = Field(
        description="True si la consulta del cliente es un saludo, despedida y False cualquier otro caso",
        examples=[
            ("gracias, es todo", True),
            ("Tengo mas consultas", False),
            ("No tengo mas preguntas", True),
            ("Hola como estas", True),
            ("necesito informacion / combustibles / dame mas detalles", False),
            ("No, gracias", True),
            ("si, por favor", True)  
        ],
        default= False
    )
    # retrieval: bool = Field(
    #     description="True si es necesario recuperar informacion adicional para responder ultimo mensaje y False cualquier otro caso",
    #     examples=[
    #         ("gracias, es todo", False),
    #         ("Tengo mas consultas", True),
    #         ("No tengo mas preguntas", False),
    #         ("que es esto", True),
    #         ("donde queda o que significa", True),
    #         ("continua mi problema", True),
    #         ("Hola como estas", False),
    #         ("Asistente:¿Tienes alguna consulta adicional?\n Cliente:No", False),
    #         ("No, gracias", False),
    #         ("si, por favor", True)  
    #     ],
    #     default= True
    # )
    
def create_chain_analyze() -> object:
    llm_instance = LLM_CHAT()
    analyze_prompt = ChatPromptTemplate.from_messages(
        [
            SystemMessage(content=PROMPT_ANALYZE),  
            MessagesPlaceholder("chat_history"),
            HumanMessagePromptTemplate.from_template('{input}')
        ]
    )
    
    analyze_chain = (
        RunnablePassthrough()
        | RunnableAssign({'schema': analyze_prompt | llm_instance.with_structured_output(schema=AnalyzeQuestion)})
        | RunnableAssign({'answer': (lambda text: '')})
    )
    
    # Agregamos la historia de la conversacion al chain
    analyze_history_chain = RunnableWithMessageHistory(
        analyze_chain,
        get_session_history_small,
        input_messages_key="input",
        history_messages_key="chat_history",
        output_messages_key="answer",
        history_factory_config=HISTORY_FACTORY_CONFIG
    )
    
    return analyze_history_chain

def process_analyze_response(data):
    sentiments = data.get('sentimiento', None)
    sentiments = sentiments.name if sentiments else TypesSentiment.neutral.name
    
    intent = data.get('intencion', None)
    try:
        intent = IntentType[intent].name
    except:
        intent = IntentType.SUPPORT.name
    # intent = data.get('intencion', None)
    # intent = intent.name if intent else IntentType.SUPPORT.name 
    
    transfer = data.get('transferir', False)
    finish = not data.get('continuar', True)
    # retrieval = data.get('retrieval', True)
    rephrase = data.get('rephrase')
    place = data.get('lugar')  
    retrieval = not data.get('short_answer', False)    

    return {
        'intent': intent, 'place':place, 
        'satisfaction': sentiments,'transfer':transfer, 
        'finish':finish, 'retrieval':retrieval, 
        'rephrase': rephrase
    }


# AI CHAIN EXTRACTOR
# ------------------

def create_chain_extractor(custom_prompt:str, custom_schema:BaseModel) -> object:
    llm_instance = LLM_CHAT()
    # llm_instance.max_tokens = 1500    
    
    prompt_template = ChatPromptTemplate.from_messages(
        [
            # SystemMessage(content=custom_prompt),  
            SystemMessagePromptTemplate.from_template(custom_prompt),
            MessagesPlaceholder("chat_history"),
            HumanMessagePromptTemplate.from_template('{input}')
        ]
    )
    
    chain_template = (
        RunnablePassthrough()
        | RunnableAssign({'schema': prompt_template | llm_instance.with_structured_output(schema=custom_schema)})
        | RunnableAssign({'answer': (lambda text: '')})
    )
    
    # Agregamos la historia de la conversacion al chain
    extractor_history_chain = RunnableWithMessageHistory(
        chain_template,
        get_session_history,
        input_messages_key="input",
        history_messages_key="chat_history",
        output_messages_key="answer",
        history_factory_config=HISTORY_FACTORY_CONFIG
    )
    
    return extractor_history_chain


# AI CHAIN FUEL EXTRACTOR
# -----------------------
# Tipos de combustible
class FuelType(enum.Enum):
    REGULAR = "Regular"
    PREMIUM = "Premium"
    GNV_C = "GNV_C"
    GNV_L = "GNV_L"
    GLP = "GLP"
    DIESEL = "Diesel"
    G84 = "G84"
    NONE = "NULL"

class FuelSchema(BaseModel):
    fuel_type: Optional[FuelType] = Field(
        description="Identifica cual es el combustible o gasolina que desea pedir informacion el cliente.",
        examples=[
            ("¿Tienen gasolina primiun disponible?", str(FuelType.PREMIUM)),
            ("Gasolina premium", str(FuelType.PREMIUM)),
            ("Premium por favor", str(FuelType.PREMIUM)),
            ("Que es osinegmin", str(FuelType.NONE)),
            ("Regular por favor", str(FuelType.REGULAR)),
            ("Quiero rigular", str(FuelType.REGULAR)),
            ("GNV-C por favor", str(FuelType.GNV_C)),
            ("¿Tienen GLP disponible?", str(FuelType.GLP)),
            ("Hola que tal", str(FuelType.NONE)),
        ],
        default="NULL" # Nuevo
    )
    coordinates: Optional[Sequence[float]] = Field(
        description="Extrae las coordenadas de localizacion del usuario de la conversacion, siempre debes extraer las ultimas coordenadas que veas en la conversación",
        examples=[
            ("[12.345, -12.345]", [12.345, -12.345]),
            ("Mis coordenadas son 17.345, -10.345", [17.345, -10.345])
        ],
        default=None
    )
    current_step: int = Field(
        description="Numero de objetivo en el que se encuentra el cliente.",
        examples=[
            ("el cliente describiendo la gasolina o combustible que necesita", 1),
            ("se le informa al cliente como enviar su ubicacion", 2),
            ("el cliente envia sus coordenadas. Ejemplo [12.345, -12.345] ", 3),
            ("ya contamos con toda la informacion para obtener informacion de gasolineras", 3),
            ("finalizacion de la conversacion", 4),
        ]
    )
    next_step: int = Field(description="Predice el numeral del siguiente objetivo al que deberia ir el cliente para continuar con la conversación.")
    ai_message: str = Field(
        description="Siempre debes generar un mensaje que mantenga la interaccion de la conversacion con el cliente para cumplir con los <<<Objectives>>>. Solo si fuera necesario puedes utilizar emojis y lenguaje markdown para mejorar la interaccion con el cliente.",
    )
    
class FuelSchemaUbigeo(BaseModel):
    fuel_type: Optional[FuelType] = Field(
        description="Identifica cual es el combustible o gasolina que desea pedir informacion el cliente.",
        examples=[
            ("¿Tienen gasolina primiun disponible?", str(FuelType.PREMIUM)),
            ("Gasolina premium", str(FuelType.PREMIUM)),
            ("Premium por favor", str(FuelType.PREMIUM)),
            ("Que es osinegmin", str(FuelType.NONE)),
            ("Regular por favor", str(FuelType.REGULAR)),
            ("Quiero rigular", str(FuelType.REGULAR)),
            ("GNV-C por favor", str(FuelType.GNV_C)),
            ("¿Tienen GLP disponible?", str(FuelType.GLP)),
            ("Hola que tal", str(FuelType.NONE)),
        ],
        default="NULL" # Nuevo
    )
    current_step: int = Field(
        description="Numero de objetivo en el que se encuentra el cliente.",
        examples=[
            ("el cliente describiendo la gasolina o combustible que necesita", 1),
            ("obtenemos informacion de gasolineras desde una API", 2),
            ("finalizacion de la conversacion", 3),
        ]
    )
    next_step: int = Field(description="Predice el numeral del siguiente objetivo al que deberia ir el cliente para continuar con la conversación.")
    ai_message: str = Field(
        description="Siempre debes generar un mensaje que mantenga la interaccion de la conversacion con el cliente para cumplir con los <<<Objectives>>>. Solo si fuera necesario puedes utilizar emojis y lenguaje markdown para mejorar la interaccion con el cliente.",        
    )


def process_extractor_response(data):
    fuel_type = data.get('fuel_type', None)
    fuel_type = fuel_type.name if fuel_type else FuelType.NONE.name     
    ai_message = data.pop('ai_message', None)
    data['fuel_type'] = fuel_type
    data['answer'] = ai_message
    return data
    
    
# SEARCH UBIGEO
# -------------

def get_ubigeo(question:str, vectorstore:any=None, k_top:int=3):
    llm_retriever = vectorstore.as_retriever(search_kwargs={"k":k_top})
    documents = llm_retriever.invoke(question)
    return documents

def generate_url_api(code: str, distance: str, coords: [str, str]=None, ubigeo: str=None):
    
    [_lat, _lng] = coords if coords else ['-', '-']
    _ubigeo = ubigeo if ubigeo else '-'
    params = {'code': code, 'distance': distance, 'lat': _lat, 'lng': _lng, 'ubigeo': _ubigeo}
    url = API_COORD_POINTS.format_map(params)
    print(url)
    return url    

def fetch_data_from_api(url, params=None):
    """
    Realiza una solicitud GET a la URL especificada y retorna los datos en formato JSON.

    :param url: La URL a la que hacer la solicitud GET.
    :param params: Diccionario de parámetros para la solicitud GET (opcional).
    :return: Datos en formato JSON si la solicitud fue exitosa, None en caso contrario.
    """
    print('fetch_data_from_api')
    
    try:
        # Realizar la solicitud GET
        print(url)
        response = requests.get(url, params=params)
        print(response)
        # Verificar si la solicitud fue exitosa
        response.raise_for_status()  # Esto lanzará una excepción para códigos de estado HTTP 4xx/5xx
        
        # Retornar los datos en formato JSON
        return response.json()
    
    except requests.exceptions.HTTPError as http_err:
        print(f"HTTP error occurred: {http_err}")
    except Exception as err:
        print(f"Other error occurred: {err}")
    
    return None

def generate_url_maps_by_ubigeo(code: str, distance: str, coords: [str, str]=None, ubigeo: str=None):
    url_local = generate_url_api(code=code, distance=distance, coords=coords, ubigeo=ubigeo)
    data = fetch_data_from_api(url_local)
    url_maps = None
    if data:
        points = data['coordenadas'].get('coordenada', [])
        point = points[0] if len(points) > 0 else None
        if point:
            latitud = point['latitud']
            longitud = point['longitud']
            params = {'lat': latitud, 'lng':longitud, 'code': code}
            url_maps = API_COORD_MAPS.format_map(params)
    return url_maps

def generate_url_maps_by_ubigeo_best_price(code: str, distance: str, ubigeo: str=None):
    
    url_local = generate_url_api(code=code, distance=distance, ubigeo=ubigeo)
    data = fetch_data_from_api(url_local)

    if data:
        points = data['coordenadas'].get('coordenada', [])
        if points:
            price_min_idx = None
            price_min_value = float('inf')
            pick_point = None
            for idx, _ in enumerate(points):
                price = float(_['precio']) 
                if price < price_min_value:
                    price_min_value = price
                    price_min_idx = idx
                    pick_point = _

            p_code = code
            p_lat = pick_point['latitud']
            p_lng = pick_point['longitud']
            p_name = pick_point['nombreUnidad']
            p_adress = pick_point['direccion']
            p_product = pick_point['nombreProducto']
            p_price = pick_point['precio']
            p_phone = pick_point['telefono']
            p_ubigeo = pick_point['provPais']
            p_url_maps = API_COORD_MAPS.format_map({'lat': p_lat, 'lng':p_lng, 'code': p_code})        

            text_best_price = MESSAGE_API_COORD_UBIGEO_BEST_PRICE.format_map({
                'p_name': p_name, 'p_adress': p_adress, 'p_ubigeo': p_ubigeo, 
                'p_product': p_product, 'p_price': p_price, 'p_phone': p_phone,
                'url_maps': p_url_maps
            })
        else:
            text_best_price = 'Lo sentimos, no encontramos coincidencias para su consulta. Vuelva a intentarlo.'
    else:
        text_best_price = 'Lo sentimos, no encontramos coincidencias para su consulta. Vuelva a intentarlo.'
   
    return text_best_price