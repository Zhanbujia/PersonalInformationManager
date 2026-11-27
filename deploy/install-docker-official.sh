#!/bin/bash
set -Eeuo pipefail
# 按 Docker 官方 Ubuntu apt 安装说明，仅接受官方签名仓库。
if command -v docker >/dev/null; then
  docker --version
  docker compose version
  exit 0
fi
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_CODENAME" == noble ]]
[[ "$(dpkg --print-architecture)" == amd64 ]]
[[ ! -e /etc/apt/sources.list.d/docker.sources ]]
[[ ! -e /etc/apt/keyrings/docker.asc ]]
install -m 0755 -d /etc/apt/keyrings
key=$(mktemp)
trap 'rm -f "$key"' EXIT
curl -4 --http1.1 -fsS --connect-timeout 15 --max-time 60 https://download.docker.com/linux/ubuntu/gpg -o "$key"
fingerprint=$(gpg --show-keys --with-colons "$key" | awk -F: '$1 == "fpr" { print $10; exit }')
[[ "$fingerprint" == 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ]]
install -m 0644 "$key" /etc/apt/keyrings/docker.asc
cat > /etc/apt/sources.list.d/docker.sources <<'REPO'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
REPO
apt-get update -o Acquire::ForceIPv4=true
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
docker --version
docker compose version
