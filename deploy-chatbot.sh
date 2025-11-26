#!/bin/bash

# Verificar si se proporcionó el entorno
if [ -z "$1" ]; then
  echo "Uso: $0 [dev|prod]"
  exit 1
fi

ENVIRONMENT=$1

# Cargar las variables del archivo .env correspondiente
if [ "$ENVIRONMENT" == "dev" ]; then
  ENV_FILE=".env.dev"
  STAGE_NAME="dev"
elif [ "$ENVIRONMENT" == "prod" ]; then
  ENV_FILE=".env.prod"
  STAGE_NAME="prod"
else
  echo "Entorno no válido: $ENVIRONMENT"
  exit 1
fi

# Verificar que el archivo .env existe
if [ ! -f "$ENV_FILE" ]; then
  echo "El archivo $ENV_FILE no existe."
  exit 1
fi

# Cargar variables desde el archivo .env
export $(grep -v '^#' $ENV_FILE | xargs)

# # Verificar que las variables necesarias están definidas
# if [ -z "$PROJECT_NAME" ] || [ -z "$OPENAI_API_KEY" ] || [ -z "$TWILIO_ACCOUNT_SID" ] || [ -z "$TWILIO_AUTH_TOKEN" ]; then
#   echo "Faltan variables requeridas en $ENV_FILE."
#   exit 1
# fi

# Construir la aplicación
echo "Construyendo la aplicación..."
sam build --template-file template-chatbot.yaml

# Desplegar la aplicación
echo "Desplegando la aplicación..."
echo "stack-name: AIChatbotFacilito-$ENVIRONMENT"
sam deploy \
  --stack-name "AIChatbotFacilito-$ENVIRONMENT" \
  --parameter-overrides \
      Environment=$ENVIRONMENT \
      ProjectName="$PROJECT_NAME" \
      StageName=$STAGE_NAME \
      ApiPath="/ai" \
      OpenApiKey="$OPENAI_API_KEY" \
      DBConnect="$DB_CONNECT" \
      QdrantURL="$QDRANT_URL" \
      QdrantApiKey="$QDRANT_API_KEY" \
  --capabilities CAPABILITY_IAM \
  --confirm-changeset \
  --no-fail-on-empty-changeset

echo "Despliegue completado."
