"""注册开关与登录/注册限流。

不自建数据库：只装 auth 路由，覆盖依赖，验证在进入业务逻辑之前就被拦住。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import auth
from app.api.deps import get_app_settings, get_db
from app.config import Settings
from app.infra.ratelimit import SlidingWindowLimiter
from app.main import create_app


class _DB:
    @asynccontextmanager
    async def system_tx(self):
        yield SimpleNamespace()


def _client(settings: Settings, ip: str = "10.0.0.1"):
    app = create_app()
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: _DB()
    return AsyncClient(transport=ASGITransport(app=app, client=(ip, 12345)), base_url="http://test")


@pytest.fixture(autouse=True)
def _clean_limiter():
    auth._limiter.reset()
    yield
    auth._limiter.reset()


async def test_register_rejected_when_disabled() -> None:
    settings = Settings(allow_registration=False)
    async with _client(settings) as c:
        resp = await c.post("/api/auth/register", json={"email": "a@example.com", "password": "12345678"})
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "registration_disabled"


async def test_register_rate_limited(monkeypatch) -> None:
    async def fake_create(conn, *, email, password_hash, display_name):  # noqa: ANN001
        return {"id": "00000000-0000-0000-0000-000000000001", "email": email,
                "display_name": display_name, "created_at": "2026-01-01T00:00:00+00:00"}

    monkeypatch.setattr(auth.users_repo, "create_user", fake_create)
    settings = Settings(allow_registration=True, auth_rate_limit=2, auth_rate_window_seconds=60)
    async with _client(settings) as c:
        first = await c.post("/api/auth/register", json={"email": "a@example.com", "password": "12345678"})
        second = await c.post("/api/auth/register", json={"email": "b@example.com", "password": "12345678"})
        third = await c.post("/api/auth/register", json={"email": "c@example.com", "password": "12345678"})
    assert first.status_code == 201 and second.status_code == 201
    assert third.status_code == 429
    assert third.json()["detail"]["code"] == "rate_limited"


async def test_login_rate_limited(monkeypatch) -> None:
    calls = {"n": 0}

    async def fake_find(conn, email):  # noqa: ANN001
        calls["n"] += 1
        return None

    monkeypatch.setattr(auth.users_repo, "find_by_email", fake_find)
    settings = Settings(auth_rate_limit=2, auth_rate_window_seconds=60)
    async with _client(settings, ip="10.0.0.2") as c:
        for _ in range(2):
            r = await c.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-password"})
            assert r.status_code == 401
        blocked = await c.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-password"})
    assert blocked.status_code == 429
    assert calls["n"] == 2


async def test_limit_is_per_source_ip(monkeypatch) -> None:
    async def fake_find(conn, email):  # noqa: ANN001
        return None

    monkeypatch.setattr(auth.users_repo, "find_by_email", fake_find)
    settings = Settings(auth_rate_limit=1, auth_rate_window_seconds=60)
    async with _client(settings, ip="10.0.0.3") as a:
        assert (await a.post("/api/auth/login", json={"email": "x@example.com", "password": "p"})).status_code == 401
        assert (await a.post("/api/auth/login", json={"email": "x@example.com", "password": "p"})).status_code == 429
    async with _client(settings, ip="10.0.0.4") as b:
        assert (await b.post("/api/auth/login", json={"email": "x@example.com", "password": "p"})).status_code == 401


def test_limiter_window_expires() -> None:
    limiter = SlidingWindowLimiter()
    assert limiter.allow("k", limit=2, window=10, now=100.0)
    assert limiter.allow("k", limit=2, window=10, now=101.0)
    assert not limiter.allow("k", limit=2, window=10, now=102.0)
    # 窗口滑过第一次的时间点后恢复额度
    assert limiter.allow("k", limit=2, window=10, now=111.0)


def test_limiter_zero_disables() -> None:
    limiter = SlidingWindowLimiter()
    for _ in range(100):
        assert limiter.allow("k", limit=0, window=10, now=100.0)
