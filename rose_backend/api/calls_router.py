"""Voice Calls Signaling and Logging Router."""
import time
import uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select, delete as sqldelete
from sqlalchemy.ext.asyncio import AsyncSession
from models.database import get_db, User, VoiceCallLog, AsyncSessionLocal
from api.auth import get_current_user, decode_token
from pydantic import BaseModel
from typing import Optional

router = APIRouter()

_active_call_sessions: dict[str, dict] = {}

# Calls that never reach call-end (app killed, network drop) would leak memory;
# prune sessions older than this.
_CALL_SESSION_TTL_SECONDS = 2 * 3600  # 2 hours


def _prune_stale_sessions() -> int:
    now = time.time()
    stale = [
        sid for sid, s in _active_call_sessions.items()
        if now - s.get("created_at", 0) > _CALL_SESSION_TTL_SECONDS
    ]
    for sid in stale:
        _active_call_sessions.pop(sid, None)
    if stale:
        from loguru import logger
        logger.info(f"Pruned {len(stale)} stale call session(s)")
    return len(stale)


class CallOffer(BaseModel):
    target_user_id: str
    call_type: str = "voice"
    session_id: Optional[str] = None
    sdp: Optional[dict] = None

class CallAnswer(BaseModel):
    session_id: str
    sdp: dict

class IceCandidate(BaseModel):
    session_id: str
    candidate: dict
    sdp_mid: Optional[str] = None
    sdp_mline_index: Optional[int] = None

class CallEnd(BaseModel):
    session_id: str
    duration_seconds: int = 0

@router.post("/offer")
async def create_call_offer(
    payload: CallOffer,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(User).where(User.id == payload.target_user_id))
    target_user = result.scalar_one_or_none()
    if not target_user:
        raise HTTPException(status_code=404, detail="Target user not found")

    _prune_stale_sessions()
    session_id = payload.session_id or str(uuid.uuid4())

    call_log = VoiceCallLog(
        id=str(uuid.uuid4()),
        caller_id=current_user.id,
        receiver_id=payload.target_user_id,
        call_type=payload.call_type,
        status="ongoing",
    )
    db.add(call_log)
    await db.commit()
    await db.refresh(call_log)

    _active_call_sessions[session_id] = {
        "created_at": time.time(),
        "caller_id": current_user.id,
        "receiver_id": payload.target_user_id,
        "call_type": payload.call_type,
        "call_log_id": call_log.id,
        "caller_socket": None,
        "receiver_socket": None,
    }

    return {
        "session_id": session_id,
        "call_log_id": call_log.id,
        "call_type": payload.call_type,
    }

@router.post("/answer")
async def answer_call(
    payload: CallAnswer,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = _active_call_sessions.get(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Call session not found")

    session["receiver_sdp"] = payload.sdp
    session["receiver_id"] = current_user.id

    return {"status": "answered", "session_id": payload.session_id}

@router.post("/ice-candidate")
async def relay_ice_candidate(
    payload: IceCandidate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = _active_call_sessions.get(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Call session not found")

    if current_user.id == session["caller_id"]:
        target_id = session["receiver_id"]
    else:
        target_id = session["caller_id"]

    return {
        "session_id": payload.session_id,
        "target_user_id": target_id,
        "candidate": payload.candidate,
        "sdp_mid": payload.sdp_mid,
        "sdp_mline_index": payload.sdp_mline_index,
    }

@router.post("/end")
async def end_call(
    payload: CallEnd,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = _active_call_sessions.get(payload.session_id)
    if session:
        result = await db.execute(select(VoiceCallLog).where(VoiceCallLog.id == session["call_log_id"]))
        call_log = result.scalar_one_or_none()
        if call_log:
            call_log.status = "completed"
            call_log.ended_at = datetime.utcnow()
            call_log.duration_seconds = payload.duration_seconds
            await db.commit()

        _active_call_sessions.pop(payload.session_id, None)

    return {"status": "ended", "session_id": payload.session_id}

@router.websocket("/ws")
async def calls_ws(websocket: WebSocket):
    await websocket.accept()
    token = websocket.query_params.get("token")
    user_id = decode_token(token) if token else None
    if not user_id:
        await websocket.send_json({"error": "unauthorized"})
        await websocket.close()
        return

    async with AsyncSessionLocal() as db:
        try:
            result = await db.execute(select(User).where(User.id == user_id))
            user = result.scalar_one_or_none()
            if not user:
                await websocket.send_json({"error": "unauthorized"})
                await websocket.close()
                return

            while True:
                try:
                    data = await websocket.receive_json()
                except WebSocketDisconnect:
                    break

                msg_type = data.get("type")
                session_id = data.get("session_id")

                if msg_type == "offer":
                    _prune_stale_sessions()
                    target_user_id = data.get("target_user_id")
                    call_type = data.get("call_type", "voice")
                    session_id = session_id or str(uuid.uuid4())

                    call_log = VoiceCallLog(
                        id=str(uuid.uuid4()),
                        caller_id=user_id,
                        receiver_id=target_user_id,
                        call_type=call_type,
                        status="ongoing",
                    )
                    db.add(call_log)
                    await db.commit()
                    await db.refresh(call_log)

                    _active_call_sessions[session_id] = {
                        "created_at": time.time(),
                        "caller_id": user_id,
                        "receiver_id": target_user_id,
                        "call_type": call_type,
                        "call_log_id": call_log.id,
                        "caller_socket": websocket,
                        "receiver_socket": None,
                    }

                    await websocket.send_json({
                        "type": "offer-created",
                        "session_id": session_id,
                        "call_log_id": call_log.id,
                    })

                elif msg_type == "answer":
                    if session_id and session_id in _active_call_sessions:
                        session = _active_call_sessions[session_id]
                        if user_id != session["receiver_id"]:
                            await websocket.send_json({"error": "not authorized for this call"})
                            continue
                        session["receiver_sdp"] = data.get("sdp")
                        session["receiver_socket"] = websocket
                        await websocket.send_json({
                            "type": "answer-accepted",
                            "session_id": session_id,
                        })

                elif msg_type == "ice-candidate":
                    if session_id and session_id in _active_call_sessions:
                        session = _active_call_sessions[session_id]
                        if user_id not in (session["caller_id"], session["receiver_id"]):
                            await websocket.send_json({"error": "not authorized for this call"})
                            continue
                        candidate_data = data.get("candidate", {})
                        
                        target_socket = session["receiver_socket"] if user_id == session["caller_id"] else session["caller_socket"]
                        if target_socket:
                            try:
                                await target_socket.send_json({
                                    "type": "ice-candidate",
                                    "session_id": session_id,
                                    "candidate": candidate_data,
                                    "sdp_mid": data.get("sdp_mid"),
                                    "sdp_mline_index": data.get("sdp_mline_index"),
                                })
                            except Exception:
                                pass

                elif msg_type == "call-end":
                    if session_id and session_id in _active_call_sessions:
                        session = _active_call_sessions[session_id]
                        if user_id not in (session["caller_id"], session["receiver_id"]):
                            await websocket.send_json({"error": "not authorized for this call"})
                            continue
                        session = _active_call_sessions.pop(session_id, None)
                        if session:
                            q_result = await db.execute(select(VoiceCallLog).where(VoiceCallLog.id == session["call_log_id"]))
                            call_log = q_result.scalar_one_or_none()
                            if call_log:
                                call_log.status = "completed"
                                call_log.ended_at = datetime.utcnow()
                                call_log.duration_seconds = data.get("duration_seconds", 0)
                                await db.commit()
                        await websocket.send_json({
                            "type": "call-ended",
                            "session_id": session_id,
                        })

                elif msg_type == "ringing":
                    if session_id and session_id in _active_call_sessions:
                        session = _active_call_sessions[session_id]
                        if user_id != session["receiver_id"]:
                            await websocket.send_json({"error": "not authorized for this call"})
                            continue
                        
                        caller_socket = session["caller_socket"]
                        if caller_socket:
                            try:
                                await caller_socket.send_json({
                                    "type": "ringing",
                                    "session_id": session_id,
                                    "caller_id": session["caller_id"],
                                    "call_type": session["call_type"],
                                })
                            except Exception:
                                pass
        finally:
            pass
