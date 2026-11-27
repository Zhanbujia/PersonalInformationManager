"""Office 文档转 PDF，供手机端预览。

为什么走服务器转换：手机 WebView 渲染不了 docx/xlsx/pptx，纯前端的 mammoth/SheetJS
只能还原文字与表格，PPT 的版式、图片、图表基本会散掉。用 LibreOffice 转成 PDF 后，
App 里直接复用已经做好的 PDF 阅读器（连续滚动、缩放、全屏），版式也保真。

约束（服务器只有 2 vCPU / 1.6G 内存）：
- 全局只允许一个 soffice 进程，用文件锁串行化，避免并发把内存打爆；
- 转换超时就杀掉，失败就给前端一个可读的错误，让用户下载原件；
- 结果按「文件内容哈希」缓存，同一文件只转一次。
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from app.infra.filestore import FileStore

logger = logging.getLogger(__name__)

# 能在服务器上转成 PDF 的类型
CONVERTIBLE_EXTS = frozenset({".docx", ".xlsx", ".pptx", ".doc", ".ppt"})

_SOFFICE_CANDIDATES = ("soffice", "libreoffice")
_TIMEOUT_SECONDS = 120
_lock = threading.Lock()


class ConvertError(Exception):
    """转换失败（缺依赖、超时、文件损坏…），消息直接展示给用户。"""


def _preview_dir() -> Path:
    d = FileStore().root.parent / "preview"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _soffice() -> str | None:
    for name in _SOFFICE_CANDIDATES:
        p = shutil.which(name)
        if p:
            return p
    return None


def _cache_path(src: Path, ext: str) -> Path:
    # 缓存键 = 内容哈希前 16 位 + 原扩展名，文件改了自然换缓存
    h = hashlib.sha256()
    with src.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    stem = f"{h.hexdigest()[:16]}{ext}"
    return _preview_dir() / f"{stem}.pdf"


def convert_to_pdf(src: Path, ext: str) -> Path:
    """把 office 文档转成 PDF 并返回缓存路径（同步、阻塞，调用方用 to_thread 包）。"""
    ext = ext.lower()
    if ext not in CONVERTIBLE_EXTS:
        raise ConvertError(f"暂不支持转换 {ext or '该类型'}")

    cached = _cache_path(src, ext)
    if cached.exists() and cached.stat().st_size > 0:
        return cached

    exe = _soffice()
    if not exe:
        raise ConvertError("服务器未安装文档转换组件，请先下载原文件查看")

    with _lock, tempfile.TemporaryDirectory(prefix="soffice-") as tmp:
        tmp_path = Path(tmp)
        # 独立的临时用户配置：多实例互不干扰，也避免污染 home
        profile = tmp_path / "profile"
        cmd = [
            exe,
            f"-env:UserInstallation=file://{profile}",
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(tmp_path),
            str(src),
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, timeout=_TIMEOUT_SECONDS, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise ConvertError("文档转换超时（文件过大或过于复杂），请下载原文件查看") from exc

        produced = tmp_path / f"{src.stem}.pdf"
        if not produced.exists():
            # LibreOffice 会把非 ASCII 文件名转写，兜底找唯一产物
            candidates = list(tmp_path.glob("*.pdf"))
            if not candidates:
                detail = (proc.stderr or b"").decode("utf-8", "ignore")[:200]
                logger.warning("office 转换失败 ext=%s stderr=%s", ext, detail)
                raise ConvertError("文档转换失败，请下载原文件查看")
            produced = candidates[0]

        # 先写临时再原子替换，避免并发读到半截文件
        tmp_out = cached.with_suffix(".pdf.tmp")
        shutil.copyfile(produced, tmp_out)
        tmp_out.replace(cached)
        logger.info("office 转换完成 %s -> %s (%d KB)", src.name, cached.name, cached.stat().st_size // 1024)
        return cached
