#!/bin/bash

# Leer las variables del archivo .env
while IFS='=' read -r key value; do
  if [[ $key != '' && $key != \#* ]]; then
    # Remover comillas simples alrededor del valor (si existen)
    value=$(echo $value | sed "s/^['\"]//" | sed "s/['\"]$//")
    export "$key=$value"
  fi
done < .env.dev

# Ahora puedes usar la variable DATABASE
echo "$DATABASE"
