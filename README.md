# Facilito Chatbot (OSINERGMIN) – Arquitectura, Instalación y Uso

Este repositorio contiene el código fuente del chatbot "Facilito" para OSINERGMIN. La solución combina:

1. Un webhook (WhatsApp/Twilio + Amazon Lex v2 + OpenAI Whisper) para entrada multicanal.
2. Un servicio de AI (Lambda) que ejecuta cadenas LangChain (RAG + extracción) sobre embeddings en Qdrant.
3. Integración con base de datos PostgreSQL para historial de conversación y logging.
4. Despliegue serverless mediante AWS SAM (API Gateway + Lambdas).

## Tabla de Contenido
1. Arquitectura General
2. Estructura de Directorios
3. Flujo de Mensajes (WhatsApp → Webhook → Lex/AI → Respuesta)
4. Variables de Entorno
5. Prerrequisitos
6. Instalación Local (Windows / PowerShell)
7. Ejecución Local del Chatbot (Lambda handler)
8. Ejecución Local del Webhook (pruebas básicas)
9. Despliegue con SAM
10. Ejemplos de Peticiones a la API de Chatbot
11. Pruebas (unitarias e integración)
12. Mantenimiento y Logs
13. Troubleshooting

---
## 1. Arquitectura General

```
Usuario (WhatsApp) ──> Twilio Webhook ──> Lambda Webhook ──┬─> Amazon Lex (intents/slots)
                                                           │
                                                           └─> API Chatbot (Lambda AI) ──> LangChain (OpenAI + Qdrant + PostgreSQL)
```

- El webhook recibe mensajes (texto, audio, ubicación). Audio se transcribe con Whisper (OpenAI). Ubicación se embebe como marcador especial.
- Se determina si se usa Lex o AI directo (heurística en `webhook/utils.py::handle_incoming_message`).
- Lex maneja flujos guiados (intents en `lexbot/`). AI maneja intents inferidos: soporte general, combustible por coordenadas, combustible por ubigeo y mejor precio.
- El servicio AI emplea LangChain (`chatbot/chains.py`) para:
  - Analizar intención (`create_chain_analyze`).
  - Rephrase / condensar preguntas.
  - Recuperar contexto (RAG) desde Qdrant (`get_vectorstore`).
  - Extraer entidades para combustible/ubicación (schemas pydantic).
  - Generar respuestas y adjuntos (imagen de coordenadas, enlaces a mapas).
- PostgreSQL registra mensajes y logs de tokens/costos.

## 2. Estructura de Directorios

```
chatbot/        # Lambda AI (invocación principal)
  app.py        # Handler Lambda (entrada API Gateway)
  chatbot.py    # Orquestación de cadenas e intents
  chains.py     # Definición de chains LangChain (QA simple, RAG, extracción)
  prompts.py    # Prompts del sistema y plantillas
  db_psql.py    # Conexión y carga de historial desde PostgreSQL
  requirements.txt
webhook/        # Lambda Webhook (Twilio + Lex + Whisper)
  app.py        # Handler principal
  utils.py      # Envío Twilio, normalización, tipo de bot
  configuration.py # Mensajes iniciales y mapeo de combustible
  sql_methods.py   # Gestión de usuarios/sesiones en BD
lexbot/         # Manifiesto y definición de intents / slot types
tests/          # Pruebas unitarias e integración
template-*.yaml # Plantillas SAM para despliegue
deploy-*.sh     # Scripts de despliegue (Linux/Mac); adaptar para Windows
```

## 3. Flujo de Mensajes
1. Usuario envía texto / audio / ubicación.
2. Twilio llama al Webhook (API Gateway → Lambda `webhook/app.py`).
3. Webhook decide: usar Amazon Lex o AI directo.
4. Si es Lex: procesa intents y mensajes, compone respuesta final y envía por Twilio.
5. Si es AI: llama a la API del chatbot (`API_CHATBOT_AI`) con `question`, `metadata`, `session_state`.
6. Chatbot genera respuesta, adjuntos y metadatos (tokens, costos, tiempos). Regresa al webhook para enviar al usuario.

## 4. Variables de Entorno

### Comunes
`PROJECT_NAME` (ej. `facilito-osinergmin`)
`OPENAI_API_KEY`

### Chatbot (Lambda AI)
`DB_QDRANT_URL` – URL de Qdrant
`DB_QDRANT_API_KEY` – API Key Qdrant
`DB_CONNECT` – Cadena estilo `host||user||password||database||schema`
`GPT_TEMPERATURE` (opcional, default 0.3)

### Webhook
`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`
`LEX_BOT_ID`, `LEX_BOT_ALIAS_ID`, `LEX_LOCALE_ID`
`S3_BUCKET_NAME` – Almacenamiento de audios transcritos
`API_CHATBOT_AI` – Endpoint HTTPS del chatbot (API Gateway)
`MAX_TIME_SESSION_MINUTES` (default 8)

### Otros
Para mapas/enlaces y códigos de combustibles se definen en prompts / configuración interna.

## 5. Prerrequisitos
- Python 3.11+ (recomendado)
- Cuenta AWS con permisos IAM para SAM / CloudFormation / Lambda / API Gateway / S3 / Lex.
- Qdrant (Cloud o self-host) con colecciones: `db-testing-osinergmin`, `db-testing-osinergmin-ubigeo`.
- Twilio WhatsApp sandbox o número habilitado.
- PostgreSQL con tablas: `Users`, `Sessions`, `Messages`, `Logs` (estructura esperada por `sql_methods.py` y `db_psql.py`).
- Docker (para `sam build --use-container`).

## 6. Instalación Local (Windows PowerShell)
```powershell
python -m venv .venv
./.venv/Scripts/Activate.ps1
pip install -r ./chatbot/requirements.txt
pip install -r ./webhook/requirements.txt
pip install -r ./tests/requirements.txt
```

## 7. Ejecución Local del Chatbot

Ejemplo de invocación directa del handler de Lambda (sin API Gateway):
```powershell
$env:OPENAI_API_KEY="TU_KEY"
$env:DB_QDRANT_URL="https://qdrant.example"
$env:DB_QDRANT_API_KEY="qdrant_key"
$env:DB_CONNECT="host||user||password||database||schema"
$env:PROJECT_NAME="facilito-osinergmin"

python - <<'PY'
import json
from chatbot.app import lambda_handler
event = {"body": json.dumps({
  "question": "¿Dónde puedo encontrar GLP cerca?",
  "metadata": {"user_id": "u1", "session_id": "s1"},
  "session_state": {"fuel_type": "GLP", "latitude": "-12.05", "longitude": "-77.04"}
})}
print(lambda_handler(event, None))
PY
```

Salida esperada (estructura):
```json
{
  "statusCode": 200,
  "body": "{\"content\":{...}, \"metadata\":{...}}"
}
```

## 8. Ejecución Local del Webhook (Pruebas)
El webhook depende de servicios externos (Twilio, Lex). Para pruebas unitarias, enfocar lógica interna:
- Simular evento Twilio construyendo un dict con claves `Body`, `WaId`, etc.
- Mockear llamadas a `client_lex.recognize_text` y a `twilio_send_message`.

## 9. Despliegue con SAM

Construir y desplegar (plantillas `template-chatbot.yaml` y `template-webhook.yaml`):
```powershell
sam build --use-container
sam deploy --guided
```
Proporcionar parámetros / variables. Guardar configuración en `samconfig.toml` para posteriores despliegues:
```powershell
sam deploy
```
Eliminar stack:
```powershell
sam delete --stack-name "facilito-chatbot"
```

## 10. Ejemplos de Peticiones a la API del Chatbot
Endpoint (ejemplo): `POST https://{api_id}.execute-api.{region}.amazonaws.com/prod/chatbot`
Body:
```json
{
  "question": "¿Cuál es el precio del GLP en Piura?",
  "metadata": {"user_id": "u10", "session_id": "s90"},
  "session_state": {}
}
```
Respuesta (simplificada):
```json
{
  "content": {
    "question": "...",
    "answer": "...",
    "citations": [],
    "attachments": []
  },
  "metadata": {
    "total_tokens": 123,
    "total_cost": 0.00045,
    "seconds": 1.23,
    "metadata": {"intent": "FUEL_UBIGEO", "fuel_type": "GLP"}
  }
}
```

## 11. Pruebas
Instalar dependencias:
```powershell
pip install -r ./tests/requirements.txt
```
Unit tests:
```powershell
python -m pytest ./tests/unit -v
```
Integración (requiere stack desplegado):
```powershell
$env:AWS_SAM_STACK_NAME="facilito-chatbot"
python -m pytest ./tests/integration -v
```

## 12. Mantenimiento y Logs
- Tokens y costos: generados en `chatbot/chatbot.py::generate_log` usando `get_openai_callback`.
- Historial: cargado desde PostgreSQL (`db_psql.py::load_session_history`).
- Sesiones Webhook: ver `webhook/sql_methods.py` (creación/cierre). Tiempo máximo controlado por `MAX_TIME_SESSION_MINUTES`.
- Revisión de logs Lambda:
```powershell
sam logs -n NombreFuncion --stack-name "facilito-chatbot" --tail
```

## 13. Troubleshooting
- 401/403 en OpenAI: validar `OPENAI_API_KEY` y cuota.
- Embeddings fallan: confirmar modelo y estado de colecciones en Qdrant.
- Lex no responde: revisar IDs (`LEX_BOT_ID`, alias y locale) y permisos IAM.
- Transcripción audio vacía: verificar bucket S3 y tamaño de archivo.
- PostgreSQL error de conexión: revisar formato de `DB_CONNECT` y accesos de red.
- Timeouts: bajar `k_top` o temperatura, revisar latencia de Qdrant.

## Licencia / Uso Interno
Proyecto interno OSINERGMIN. Ajustar según políticas institucionales.

---
Para nuevas funcionalidades (ej. enriquecimiento de contexto o métricas), crear ramas feature y agregar pruebas antes de fusionar.

¿Necesitas un ejemplo adicional o script de carga de colecciones Qdrant? Abre un issue interno.
