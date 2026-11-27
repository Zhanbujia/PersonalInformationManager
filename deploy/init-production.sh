#!/bin/bash
set -Eeuo pipefail

# 密码由 psql 安全转义，不拼接 SQL；仅用于全新数据库卷。
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=owner_password="$PIM_OWNER_PASSWORD" \
  --set=app_password="$PIM_APP_PASSWORD" \
  --set=worker_password="$PIM_WORKER_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE ROLE pim_owner LOGIN PASSWORD :'owner_password';
CREATE ROLE pim_app LOGIN PASSWORD :'app_password';
CREATE ROLE pim_worker LOGIN PASSWORD :'worker_password';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO pim_owner;
GRANT USAGE ON SCHEMA public TO pim_app, pim_worker;
ALTER DATABASE pim SET timezone TO 'Asia/Shanghai';
SQL
