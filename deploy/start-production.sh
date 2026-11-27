#!/bin/bash
set -Eeuo pipefail
# 在云端发布目录运行；不启动前端、不映射数据库、不删除卷。
[[ "$EUID" == 0 ]]
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
command -v docker >/dev/null
docker compose version
for file in /opt/personal-memory/secrets/{database,runtime,migration}.env; do
  [[ -f "$file" && "$(stat -c %a "$file")" == 600 ]]
done
# --quiet 避免解析后的配置输出秘密。
docker compose -f compose.production.yml config --quiet
docker compose -f compose.production.yml pull db
DOCKER_BUILDKIT=1 docker compose -f compose.production.yml build migrate
docker compose -f compose.production.yml up -d db
# 先确认迁移成功，再启动应用；失败时保留数据库和诊断现场。
docker compose -f compose.production.yml run --rm migrate
docker compose -f compose.production.yml up -d --wait --wait-timeout 120 api worker
curl -fsS --connect-timeout 5 --max-time 10 http://127.0.0.1:8000/api/health
