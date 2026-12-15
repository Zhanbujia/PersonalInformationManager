"""错误响应必须可 JSON 序列化。

回归点：`details` 里带 datetime 时，`JSONResponse` 走裸 `json.dumps` 会抛
`TypeError: Object of type datetime is not JSON serializable`，把本该是 409 的
版本冲突变成 500。这个测试直接取 `create_app()` 注册的处理器来跑，不碰数据库
（`create_app` 只装配路由，连接池在 lifespan 里才建）。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.errors import AppError, VersionConflict
from app.main import create_app


def _handler():
    app = create_app()
    return app.exception_handlers[AppError]


async def test_version_conflict_with_datetime_detail_serializes() -> None:
    handler = _handler()
    resp = await handler(
        None,  # type: ignore[arg-type] - 处理器不使用 request
        VersionConflict(
            "这篇笔记已在别处更新",
            detail={"contentVersion": 3, "updatedAt": datetime.now(UTC), "title": "标题"},
        ),
    )
    assert resp.status_code == 409
    body = json.loads(resp.body)
    assert body["code"] == "version_conflict"
    assert body["detail"]["contentVersion"] == 3
    # datetime 必须被编码成字符串，而不是残留对象
    assert isinstance(body["detail"]["updatedAt"], str)


async def test_plain_error_detail_unchanged() -> None:
    handler = _handler()
    resp = await handler(None, AppError("普通错误", detail={"duplicateOf": "id-1"}))  # type: ignore[arg-type]
    assert resp.status_code == 400
    assert json.loads(resp.body) == {
        "code": "invalid_input",
        "message": "普通错误",
        "detail": {"duplicateOf": "id-1"},
    }
