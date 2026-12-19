"""Local video files (public-domain DVIDS copies) for the browser's <video> element.

A <video src> request cannot carry the Authorization header, so an authenticated caller first gets a short-lived
media token bound to one file and to their session version (GET /events/{id}/videos/{raw_id}/play, which needs
events:read); this endpoint accepts only that token. Range requests are served (seeking).
"""

import uuid

import jwt
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse

from app.api.deps import DbSession, user_permissions
from app.core.security import decode_token
from app.domain.enums import LocalVideoStatus, VideoStatus
from app.models import DocumentVideo, User
from app.services.videos import video_path

router = APIRouter(prefix="/media", tags=["media"])


@router.get("/videos/{raw_document_id}", response_class=FileResponse)
def local_video(raw_document_id: uuid.UUID, db: DbSession, token: str = Query(max_length=2000)) -> FileResponse:
    denied = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired media token")
    try:
        payload = decode_token(token, "media")
        user = db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise denied from None
    if (
        payload.get("doc") != str(raw_document_id)
        or user is None
        or not user.is_active
        or payload.get("tv") != user.token_version
        or "events:read" not in user_permissions(user)
    ):
        raise denied
    v = db.get(DocumentVideo, raw_document_id)
    path = video_path(raw_document_id)
    if v is None or v.status != VideoStatus.ACTIVE or v.local_status != LocalVideoStatus.OK or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Video not found")
    return FileResponse(
        path,
        media_type="video/mp4",
        headers={"Cache-Control": "private, max-age=3600", "Content-Disposition": "inline"},
    )
