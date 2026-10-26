"""
WebSocket router — global per-user event bus for proactive pushes.

The legacy `/ws/call/{conversation_id}` endpoint was removed: voice calls are
handled over HTTP (multipart STT + Server-Sent Events for the LLM reply), so
the only WebSocket the app uses is `/ws/events`.

All WebSocket endpoints require a valid JWT passed as `?token=<access_token>`.
"""
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from loguru import logger

from api.auth import decode_token

router = APIRouter()


def _authenticate_ws(websocket: WebSocket) -> str | None:
    """Return the user id for a valid `?token=` query param, else None."""
    token = websocket.query_params.get("token")
    if not token:
        return None
    try:
        payload_user = decode_token(token)
    except Exception:
        return None
    return payload_user


# ─── Global Event Bus ─────────────────────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []
        self.connection_users: dict[WebSocket, str] = {}

    async def connect(self, websocket: WebSocket, user_id: str | None = None):
        # NOTE: the endpoint must call `websocket.accept()` itself before this
        # (we accept after the auth check, so no double-accept happens here).
        self.active_connections.append(websocket)
        if user_id:
            self.connection_users[websocket] = user_id

    def disconnect(self, websocket: WebSocket):
        self.connection_users.pop(websocket, None)
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict, target_user_id: str | None = None):
        """Send `message` to all connections, or only to a specific user's
        connections when `target_user_id` is provided."""
        for connection in list(self.active_connections):
            if target_user_id and self.connection_users.get(connection) != target_user_id:
                continue
            try:
                await connection.send_json(message)
            except Exception:
                self.disconnect(connection)


manager = ConnectionManager()


async def broadcast_domain_change(
    user_id: str,
    module: str,
    action: str,
    record_id: str | None = None,
    title: str | None = None,
) -> None:
    """Notify every open module view after a database mutation.

    Structured module tables are authoritative for AI reads. This event keeps
    already-open frontend pages in sync with manual edits from other pages.
    """
    module = (module or "").lower()
    categories = [module]
    if module in {
        "task", "medication", "expense", "bill", "inventory", "shopping",
        "calendar", "birthday", "reminder", "routine", "timeline",
    }:
        categories.append("timeline")
    if module in {"bill", "bills"}:
        categories.extend(["bill", "expense"])
    elif module in {"expense", "expenses"}:
        categories.extend(["expense", "bill"])
    items = [
        {"category": category, "id": record_id, "title": title}
        for category in dict.fromkeys(categories)
    ]
    await manager.broadcast(
        {
            "type": "extraction_complete",
            "intent": module,
            "action": action,
            "items": items,
        },
        target_user_id=user_id,
    )


@router.websocket("/ws/events")
async def event_websocket(websocket: WebSocket):
    """
    Global event bus for pushing scheduled calls to the Flutter app.
    Requires `?token=<access_token>`; broadcasts are scoped per user.
    """
    user_id = _authenticate_ws(websocket)
    await websocket.accept()
    if not user_id:
        await websocket.close(code=1008)  # policy violation: unauthorized
        logger.warning("Unauthorized global event bus WebSocket rejected")
        return

    await manager.connect(websocket, user_id)
    logger.info(f"Flutter Global Event Bus connected (user {user_id})")
    try:
        while True:
            msg = await websocket.receive_json()
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)
        logger.info(f"Flutter Global Event Bus disconnected (user {user_id})")
