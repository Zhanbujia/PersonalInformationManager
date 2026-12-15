"""仅白名单传输代码及必要模型配置；拒绝覆盖已有云端部署。"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import tarfile
from datetime import datetime, timezone
from urllib.parse import urlsplit
import ipaddress

ROOT = Path(__file__).resolve().parents[1]


def ssh_command() -> list[str]:
    """SSH 目标从环境变量读取，仓库里不写死任何人的主机名、账号或私钥路径。

    SHISUI_SSH_HOST  目标主机（IP 或域名），必填
    SHISUI_SSH_USER  登录用户，默认 admin
    SHISUI_SSH_KEY   私钥文件路径，必填
    """
    host = os.environ.get("SHISUI_SSH_HOST", "").strip()
    user = os.environ.get("SHISUI_SSH_USER", "admin").strip() or "admin"
    key = os.environ.get("SHISUI_SSH_KEY", "").strip()
    missing = [name for name, value in (("SHISUI_SSH_HOST", host), ("SHISUI_SSH_KEY", key)) if not value]
    if missing:
        raise SystemExit("缺少环境变量：" + "、".join(missing) + "（例：SHISUI_SSH_HOST=your-server-ip SHISUI_SSH_KEY=~/.ssh/your-key.pem）")
    return ["ssh", "-i", str(Path(key).expanduser()), "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes", f"{user}@{host}"]
ALLOWED = {
    "LLM_PROVIDER", "LLM_BASE_URL", "LLM_API_KEY", "LLM_TIMEOUT", "LLM_MAX_RETRIES",
    "LLM_MAX_TOKENS", "LLM_STRUCTURED_METHOD", "FAST_MODEL", "STRONG_MODEL",
    "EXTRACT_MODEL_TIER", "EMBEDDING_BASE_URL", "EMBEDDING_API_KEY", "EMBEDDING_MODEL",
    "EMBEDDING_DIM",
}


def main() -> None:
    from dotenv import dotenv_values

    values = {k: v for k, v in dotenv_values(ROOT / ".env", interpolate=False).items()
              if k in ALLOWED and v is not None}
    if any(any(c in v for c in "\r\n\x00") or "${" in v for v in values.values()):
        raise RuntimeError("模型配置需要人工核验，已停止")
    for key in ("LLM_BASE_URL", "EMBEDDING_BASE_URL"):
        if not values.get(key):
            continue
        endpoint = urlsplit(values[key])
        host = (endpoint.hostname or "").lower()
        try:
            private = not ipaddress.ip_address(host).is_global
        except ValueError:
            private = host in {"localhost", "host.docker.internal"} or host.endswith(".local")
        if private or endpoint.scheme != "https":
            raise RuntimeError("模型端点依赖本机/私网或不是 HTTPS，已停止")
    passwords = {k: secrets.token_hex(32) for k in ("postgres", "owner", "app", "worker")}
    db = {"POSTGRES_PASSWORD": passwords["postgres"], "PIM_OWNER_PASSWORD": passwords["owner"],
          "PIM_APP_PASSWORD": passwords["app"], "PIM_WORKER_PASSWORD": passwords["worker"]}
    def url(role: str) -> str:
        return f"postgresql://pim_{role}:{passwords[role]}@db:5432/pim"
    runtime = {**values, "DATABASE_URL": url("app"), "WORKER_DATABASE_URL": url("worker"),
               "JWT_SECRET": secrets.token_hex(48)}
    migration = {"DATABASE_URL": url("owner"), "EMBEDDING_DIM": values.get("EMBEDDING_DIM", "1024")}
    files = [ROOT / "backend" / name for name in (".dockerignore", "pyproject.toml", "alembic.ini")]
    for folder in ("app", "workers", "alembic", "migrations"):
        files.extend(p for p in (ROOT / "backend" / folder).rglob("*")
                     if p.is_file() and p.suffix in {".py", ".sql"} and "__pycache__" not in p.parts)
    files.extend(ROOT / "deploy" / name for name in
                 ("Dockerfile.backend", "compose.production.yml", "init-production.sh", "install-docker-official.sh", "start-production.sh"))
    contents = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in sorted(files)}
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tf:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tf.addfile(info, io.BytesIO(data))
    for p in files:
        if p.read_bytes() != contents[p.relative_to(ROOT).as_posix()]:
            raise RuntimeError("检测到并发修改，已停止")
    release = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    payload = {"release": release, "archive": base64.b64encode(archive.getvalue()).decode(),
               "configs": {name: "".join(f"{k}={v}\n" for k, v in data.items())
                           for name, data in [("database.env", db), ("runtime.env", runtime), ("migration.env", migration)]}}
    remote = '''import base64,io,json,os,pathlib,tarfile
p=json.load(__import__("sys").stdin)
root=pathlib.Path("/opt/personal-memory")
if root.exists(): raise SystemExit("目标目录已存在，拒绝覆盖，请核验后续部署策略")
os.umask(0o077)
root.mkdir(mode=0o700)
secret=root/"secrets"; secret.mkdir(mode=0o700)
for name,value in p["configs"].items():
 with (secret/name).open("x") as f: f.write(value)
release=root/"releases"/p["release"]; release.mkdir(parents=True,mode=0o700)
with tarfile.open(fileobj=io.BytesIO(base64.b64decode(p["archive"])),mode="r:gz") as tf:
 tf.extractall(release,filter="data")
files=root/"data"/"files"; files.mkdir(parents=True,mode=0o700); os.chown(files,10001,10001)
manifest={str(f.relative_to(release)):__import__("hashlib").sha256(f.read_bytes()).hexdigest() for f in release.rglob("*") if f.is_file()}
(release/"manifest.json").write_text(json.dumps(manifest,indent=2))
print("已安全暂存生产代码和受限配置；release="+p["release"])
'''
    import shlex
    result = subprocess.run(ssh_command() + ["sudo -n python3 -c " + shlex.quote(remote)],
                            input=json.dumps(payload).encode(), check=True)
    print("归档文件数:", len(contents), "归档SHA256:", hashlib.sha256(archive.getvalue()).hexdigest())


if __name__ == "__main__":
    main()
