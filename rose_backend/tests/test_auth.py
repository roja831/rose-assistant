"""
Tests for ROSE auth: server-side form validation and the password-reset OTP flow.

Uses the real FastAPI app over httpx ASGI transport against an isolated
SQLite database so the production `rose.db` is never touched.
"""

from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest

from api.auth import (
    is_valid_email,
    is_valid_username,
    _store_otp,
    _verify_otp,
    _clear_otp,
    _password_reset_otps,
)


@pytest.fixture()
def auth_client(monkeypatch, tmp_path):
    import models.database as dbmod
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import event

    db_path = tmp_path / f"auth_{uuid.uuid4().hex[:8]}.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", connect_args={"timeout": 30}
    )
    event.listen(test_engine.sync_engine, "connect", dbmod._set_sqlite_pragmas)

    async def _create():
        async with test_engine.begin() as conn:
            await conn.run_sync(dbmod.Base.metadata.create_all)

    asyncio.run(_create())
    TestSession = async_sessionmaker(test_engine, expire_on_commit=False)
    monkeypatch.setattr(dbmod, "engine", test_engine)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", TestSession)

    # ── Force "no SMTP configured" dev mode ─────────────────────────────────
    # The real `.env` holds working SMTP credentials, which would make
    # `/forgot-password` send an actual email and (correctly) withhold
    # `dev_otp`. Tests must never touch the network, so pin the dev fallback:
    # no credentials + a no-op sender.
    from api import auth as auth_mod

    monkeypatch.setattr(
        auth_mod,
        "_smtp_config",
        lambda: {"host": "", "port": 587, "user": None, "password": None,
                 "from_addr": "noreply@rose-ai.app"},
    )

    async def _no_send(to_email, otp):  # pragma: no cover - never hits network
        return False

    monkeypatch.setattr(auth_mod, "send_otp_email", lambda to, code: False)

    from main import app
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )
    yield client

    async def _teardown():
        await client.aclose()
        await test_engine.dispose()

    asyncio.run(_teardown())


def _run(coro):
    return asyncio.run(coro)


# ─── Validation helpers ──────────────────────────────────────────────────────

def test_email_validation():
    assert is_valid_email("roja@example.com")
    assert is_valid_email("a.b-c+d@sub.domain.co")
    assert not is_valid_email("not-an-email")
    assert not is_valid_email("a@b")          # no TLD
    assert not is_valid_email("")
    assert not is_valid_email("a@b.")


def test_username_validation():
    assert is_valid_username("roja_2004")
    assert is_valid_username("a.b-c")
    assert not is_valid_username("ab")        # too short
    assert not is_valid_username("a b c")     # spaces
    assert not is_valid_username("a@b")       # invalid char
    assert not is_valid_username("x" * 31)    # too long


# ─── OTP store helpers ───────────────────────────────────────────────────────

def test_otp_store_verify_clear():
    _password_reset_otps.clear()
    email = "roja@example.com"
    code = _store_otp(email)
    assert len(code) == 6 and code.isdigit()
    assert _verify_otp(email, code) is True
    assert _verify_otp(email, "000000") is False
    # case-insensitive email lookup
    assert _verify_otp(email.upper(), code) is True
    _clear_otp(email)
    assert _verify_otp(email, code) is False


# ─── Endpoint flow ───────────────────────────────────────────────────────────

def _seed_registration_otp(email: str) -> str:
    """Registration requires the 6-digit code emailed to the user.

    Seed one directly so the test never depends on SMTP being reachable (the
    real flow is `POST /send-registration-otp` -> email -> `POST /register`).
    """
    _clear_otp(email)
    return _store_otp(email)


def test_register_validation_errors(auth_client):
    """Format errors must report the *field* problem, not the OTP state."""
    client = auth_client

    async def run():
        r = await client.post("/api/auth/register", json={
            "full_name": "Roja",
            "username": "x",  # too short
            "email": "roja@example.com",
            "password": "password123",
            "otp": "000000",
        })
        assert r.status_code == 400
        assert "sername" in r.json()["detail"]

        r = await client.post("/api/auth/register", json={
            "full_name": "Roja",
            "username": "roja_2004",
            "email": "not-an-email",
            "password": "password123",
            "otp": "000000",
        })
        assert r.status_code == 400
        assert "mail" in r.json()["detail"]

        # Password policy
        r = await client.post("/api/auth/register", json={
            "full_name": "Roja",
            "username": "roja_2004",
            "email": "roja@example.com",
            "password": "short",
            "otp": "000000",
        })
        assert r.status_code == 400
        return True

    assert _run(run())


def test_register_rejects_bad_otp(auth_client):
    """A well-formed request with the wrong code must not create an account."""
    client = auth_client

    async def run():
        _clear_otp("roja_otp@example.com")
        r = await client.post("/api/auth/register", json={
            "full_name": "Roja",
            "username": "roja_otp",
            "email": "roja_otp@example.com",
            "password": "password123",
            "otp": "123456",
        })
        assert r.status_code == 400
        assert "code" in r.json()["detail"].lower()

        # The correct code is then accepted (proves the OTP was not consumed
        # by the failed attempt).
        otp = _seed_registration_otp("roja_otp@example.com")
        r = await client.post("/api/auth/register", json={
            "full_name": "Roja",
            "username": "roja_otp",
            "email": "roja_otp@example.com",
            "password": "password123",
            "otp": otp,
        })
        assert r.status_code == 201, r.text
        assert r.json()["access_token"]
        return True

    assert _run(run())


def test_register_then_forgot_reset_login(auth_client):
    client = auth_client
    email = "roja@example.com"

    async def run():
        # Register (email code is required by the endpoint)
        r = await client.post("/api/auth/register", json={
            "full_name": "Roja John",
            "username": "roja_2004",
            "email": email,
            "password": "oldpassword123",
            "otp": _seed_registration_otp(email),
        })
        assert r.status_code == 201, r.text

        # Forgot-password → dev mode returns dev_otp when no SMTP configured
        r = await client.post("/api/auth/forgot-password", json={"email": email})
        assert r.status_code == 200, r.text
        data = r.json()
        assert "dev_otp" in data, data
        otp = data["dev_otp"]
        assert len(otp) == 6

        # Verify OTP
        r = await client.post("/api/auth/verify-otp", json={"email": email, "code": otp})
        assert r.status_code == 200 and r.json()["ok"] is True

        # Reset password
        r = await client.post("/api/auth/reset-password", json={
            "email": email, "code": otp, "new_password": "newpassword456",
        })
        assert r.status_code == 200, r.text

        # Old password no longer works
        r = await client.post("/api/auth/login", json={
            "identifier": email, "password": "oldpassword123",
        })
        assert r.status_code == 400

        # New password works
        r = await client.post("/api/auth/login", json={
            "identifier": email, "password": "newpassword456",
        })
        assert r.status_code == 200, r.text
        assert r.json()["access_token"]
        assert r.json()["user"]["email"] == email
        return True

    assert _run(run())


def test_forgot_password_unknown_email_never_leaks(auth_client):
    client = auth_client

    async def run():
        r = await client.post("/api/auth/forgot-password", json={
            "email": "ghost@example.com",
        })
        assert r.status_code == 200
        assert "dev_otp" not in r.json()
        return True

    assert _run(run())


def test_reset_with_wrong_code_rejected(auth_client):
    client = auth_client

    async def run():
        await client.post("/api/auth/register", json={
            "full_name": "Roja", "username": "roja_2005",
            "email": "roja2@example.com", "password": "password123",
            "otp": _seed_registration_otp("roja2@example.com"),
        })
        r = await client.post("/api/auth/reset-password", json={
            "email": "roja2@example.com", "code": "654321", "new_password": "whatever123",
        })
        assert r.status_code == 400
        return True

    assert _run(run())


def test_change_password_requires_auth(auth_client):
    client = auth_client

    async def run():
        r = await client.post("/api/auth/register", json={
            "full_name": "Roja", "username": "roja_2006",
            "email": "roja3@example.com", "password": "password123",
            "otp": _seed_registration_otp("roja3@example.com"),
        })
        token = r.json()["access_token"]
        snoop = httpx.AsyncClient(
            transport=client._transport, base_url="http://test",
            headers={"Authorization": f"Bearer {token}"},
        )
        fp = await snoop.post("/api/auth/forgot-password", json={"email": "roja3@example.com"})
        otp = fp.json().get("dev_otp")
        assert otp, fp.text
        r = await snoop.post("/api/auth/change-password", json={
            "email": "roja3@example.com", "code": otp, "new_password": "brandnew789",
        })
        assert r.status_code == 200, r.text

        r = await snoop.post("/api/auth/login", json={
            "identifier": "roja3@example.com", "password": "brandnew789",
        })
        assert r.status_code == 200
        await snoop.aclose()
        return True

    assert _run(run())