"""
FastAPI Router: YouTube Video Learning & Local AI Analysis
Runs 100% locally with Ollama (zero cloud fallback) and ChromaDB vector retrieval.
"""
import os
import uuid
import asyncio
from typing import List, Dict, Any, Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, delete
from loguru import logger

from models.database import get_db, User, YouTubeVideo, YouTubeVideoChat, AsyncSessionLocal
from api.auth import get_current_user
from core.services.youtube_local_engine import (
    extract_video_id,
    fetch_video_metadata,
    check_local_ollama_status,
    run_video_pipeline,
    answer_video_query,
)
from core.services.youtube_vector_store import delete_video_index

router = APIRouter(prefix="/api/modules/youtube-learning", tags=["YouTube Learning"])


# ─── Pydantic Schemas ────────────────────────────────────────────────────────

class AnalyzeVideoRequest(BaseModel):
    url: str = Field(..., description="YouTube URL or Video ID")
    force_reanalyze: bool = Field(False, description="Whether to re-run analysis if video was already completed")


class VideoQuestionRequest(BaseModel):
    question: str = Field(..., description="User question regarding the video content")


# ─── Endpoints ───────────────────────────────────────────────────────────────

@router.get("/status")
async def get_local_ai_status(user: User = Depends(get_current_user)):
    """Check local Ollama AI status and discover locally installed models."""
    status = await check_local_ollama_status()
    return {
        "status": "success",
        "ollama": status,
        "hardware_recommendation": (
            "NVIDIA RTX 3050 (4GB VRAM): Preferred compact models are 'qwen2.5:0.5b' for fast text summarization "
            "and 'gemma3:4b' for multimodal vision. Zero cloud fallback policy enforced."
        ),
    }


@router.post("/analyze")
async def analyze_youtube_video(
    req: AnalyzeVideoRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Submit a YouTube URL for local AI transcript extraction, keyframe visual analysis,
    and study kit generation.
    """
    video_id = extract_video_id(req.url)
    if not video_id:
        raise HTTPException(status_code=400, detail="Invalid YouTube URL or video ID.")

    # Check if video already exists in SQLite
    video = await db.get(YouTubeVideo, video_id)
    if video and video.status == "completed" and not req.force_reanalyze:
        return {
            "status": "success",
            "message": "Video analysis already completed (cached).",
            "video_id": video.id,
            "title": video.title,
            "processing_status": video.status,
            "progress": video.progress,
            "video": {
                "id": video.id,
                "url": video.url,
                "title": video.title,
                "channel": video.channel,
                "duration_seconds": video.duration_seconds,
                "thumbnail_url": video.thumbnail_url,
                "status": video.status,
                "progress": video.progress,
                "progress_message": video.progress_message,
                "short_summary": video.short_summary,
            },
        }

    # Fetch initial video metadata
    meta = await fetch_video_metadata(video_id)

    if not video:
        video = YouTubeVideo(
            id=video_id,
            user_id=user.id,
            url=f"https://www.youtube.com/watch?v={video_id}",
            title=meta["title"],
            channel=meta["channel"],
            duration_seconds=meta["duration_seconds"],
            thumbnail_url=meta["thumbnail_url"],
            status="queued",
            progress=0.05,
            progress_message="Queued for local Ollama analysis...",
        )
        db.add(video)
    else:
        video.title = meta["title"]
        video.channel = meta["channel"]
        video.thumbnail_url = meta["thumbnail_url"]
        video.status = "queued"
        video.progress = 0.05
        video.progress_message = "Queued for local Ollama re-analysis..."
        video.error_message = None

    await db.commit()
    await db.refresh(video)

    # Launch local processing in background
    asyncio.create_task(run_video_pipeline(video_id, user.id, AsyncSessionLocal))

    return {
        "status": "success",
        "message": "Video queued for local AI processing.",
        "video_id": video.id,
        "title": video.title,
        "processing_status": video.status,
        "progress": video.progress,
    }


@router.get("/videos")
async def list_videos(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all analyzed YouTube videos for the user."""
    stmt = (
        select(YouTubeVideo)
        .where(YouTubeVideo.user_id == user.id)
        .order_by(desc(YouTubeVideo.updated_at))
    )
    result = await db.execute(stmt)
    videos = result.scalars().all()

    return {
        "status": "success",
        "count": len(videos),
        "videos": [
            {
                "id": v.id,
                "url": v.url,
                "title": v.title,
                "channel": v.channel,
                "duration_seconds": v.duration_seconds,
                "thumbnail_url": v.thumbnail_url,
                "status": v.status,
                "progress": v.progress,
                "progress_message": v.progress_message,
                "short_summary": v.short_summary,
                "created_at": v.created_at.isoformat() if v.created_at else None,
                "updated_at": v.updated_at.isoformat() if v.updated_at else None,
            }
            for v in videos
        ],
    }


@router.get("/videos/{video_id}")
async def get_video_detail(
    video_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get full details of an analyzed video, including summaries, frames, study kit, and transcript."""
    video = await db.get(YouTubeVideo, video_id)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="Video not found.")

    return {
        "status": "success",
        "video": {
            "id": video.id,
            "url": video.url,
            "title": video.title,
            "channel": video.channel,
            "duration_seconds": video.duration_seconds,
            "thumbnail_url": video.thumbnail_url,
            "language": video.language,
            "status": video.status,
            "progress": video.progress,
            "progress_message": video.progress_message,
            "error_message": video.error_message,
            "short_summary": video.short_summary,
            "medium_summary": video.medium_summary,
            "detailed_summary": video.detailed_summary,
            "key_points": video.key_points_json or [],
            "study_kit": video.study_kit_json or {},
            "visual_frames": video.visual_frames_json or [],
            "transcript_count": len(video.transcript_json or []),
            "transcript": video.transcript_json or [],
            "created_at": video.created_at.isoformat() if video.created_at else None,
            "updated_at": video.updated_at.isoformat() if video.updated_at else None,
        },
    }


@router.post("/videos/{video_id}/ask")
async def ask_video_question(
    video_id: str,
    req: VideoQuestionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Ask a question about the video; answers strictly with local AI citing timestamps."""
    video = await db.get(YouTubeVideo, video_id)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="Video not found.")

    if video.status != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Video is currently {video.status}. Please wait until local processing is complete to ask questions.",
        )

    # Answer using local semantic retrieval + Ollama
    try:
        res = await answer_video_query(video_id, req.question, AsyncSessionLocal)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    # Save to SQLite chat history
    chat = YouTubeVideoChat(
        id=str(uuid.uuid4()),
        video_id=video_id,
        user_id=user.id,
        question=req.question,
        answer=res["answer"],
        sources_json=res.get("sources", []),
    )
    db.add(chat)
    await db.commit()
    await db.refresh(chat)

    return {
        "status": "success",
        "chat_id": chat.id,
        "question": chat.question,
        "answer": chat.answer,
        "sources": chat.sources_json,
        "created_at": chat.created_at.isoformat(),
    }


@router.get("/videos/{video_id}/chat-history")
async def get_video_chat_history(
    video_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve all past Q&A questions and answers for this video."""
    video = await db.get(YouTubeVideo, video_id)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="Video not found.")

    stmt = (
        select(YouTubeVideoChat)
        .where(YouTubeVideoChat.video_id == video_id, YouTubeVideoChat.user_id == user.id)
        .order_by(YouTubeVideoChat.created_at.asc())
    )
    chats = (await db.execute(stmt)).scalars().all()

    return {
        "status": "success",
        "video_id": video_id,
        "chats": [
            {
                "id": c.id,
                "question": c.question,
                "answer": c.answer,
                "sources": c.sources_json,
                "created_at": c.created_at.isoformat(),
            }
            for c in chats
        ],
    }


@router.post("/videos/{video_id}/retry")
async def retry_video_analysis(
    video_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retry analysis for a failed or cancelled video."""
    video = await db.get(YouTubeVideo, video_id)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="Video not found.")

    video.status = "queued"
    video.progress = 0.05
    video.progress_message = "Retrying local Ollama processing..."
    video.error_message = None
    await db.commit()

    asyncio.create_task(run_video_pipeline(video_id, user.id, AsyncSessionLocal))

    return {
        "status": "success",
        "message": "Video queued for retry.",
        "video_id": video.id,
        "progress": video.progress,
    }


@router.delete("/videos/{video_id}")
async def delete_video(
    video_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete video from SQLite and synchronize with ChromaDB vector store."""
    video = await db.get(YouTubeVideo, video_id)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="Video not found.")

    # 1. Delete from SQLite (cascades chats)
    await db.delete(video)
    await db.commit()

    # 2. Sync deletion with ChromaDB
    delete_video_index(video_id)

    return {
        "status": "success",
        "message": f"Video {video_id} and its vector embeddings deleted successfully.",
    }
