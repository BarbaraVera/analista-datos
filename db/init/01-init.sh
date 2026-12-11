#!/bin/bash
# Inicialización de la base: extensiones, esquemas y roles.
# Docker lo ejecuta automáticamente la primera vez que se crea el volumen.
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -v admin="$POSTGRES_USER" \
  -v db="$POSTGRES_DB" \
  -v analyst_pw="$ANALYST_RO_PASSWORD" \
  -v app_pw="$APP_RW_PASSWORD" <<'EOSQL'

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------------
-- Roles
-- ---------------------------------------------------------------------------
-- analyst_ro: ÚNICO rol con el que se ejecuta el SQL generado por el modelo.
CREATE ROLE analyst_ro LOGIN PASSWORD :'analyst_pw' CONNECTION LIMIT 20;
-- app_rw: la API (conversaciones, índices RAG, checkpoints de LangGraph).
CREATE ROLE app_rw LOGIN PASSWORD :'app_pw';

REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO analyst_ro, app_rw;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- ---------------------------------------------------------------------------
-- Esquemas
-- ---------------------------------------------------------------------------
-- olist: datos de negocio. Propietario: el admin (lo llena el script de carga).
CREATE SCHEMA olist;
GRANT USAGE ON SCHEMA olist TO analyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA olist TO analyst_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE :"admin" IN SCHEMA olist
  GRANT SELECT ON TABLES TO analyst_ro;

-- Esquemas de la aplicación: analyst_ro no tiene acceso a ninguno.
CREATE SCHEMA app AUTHORIZATION app_rw;
CREATE SCHEMA rag AUTHORIZATION app_rw;
CREATE SCHEMA checkpoints AUTHORIZATION app_rw;

-- ---------------------------------------------------------------------------
-- Límites del rol de solo lectura (segunda capa; la primera son los permisos)
-- ---------------------------------------------------------------------------
ALTER ROLE analyst_ro SET default_transaction_read_only = on;
ALTER ROLE analyst_ro SET statement_timeout = '10s';
ALTER ROLE analyst_ro SET search_path = olist;

EOSQL

echo "Base inicializada: esquemas olist/app/rag/checkpoints y roles analyst_ro/app_rw."
