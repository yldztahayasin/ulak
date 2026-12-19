from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models import AuditLog, User


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def apply_update(obj: Any, update: BaseModel, exclude: set[str] | None = None) -> dict[str, dict[str, Any]]:
    """Apply explicitly-set fields of a Pydantic update model (JSON-mode values, e.g. URLs as str).

    Returns a {field: {old, new}} diff for the audit log.
    """
    diff: dict[str, dict[str, Any]] = {}
    for field, new in update.model_dump(exclude_unset=True, mode="json", exclude=exclude or set()).items():
        old = _jsonable(getattr(obj, field))
        if old != new:
            setattr(obj, field, new)
            diff[field] = {"old": old, "new": new}
    return diff


def record(
    db: Session,
    action: str,
    *,
    user: User | None = None,
    entity_type: str | None = None,
    entity_id: Any = None,
    diff: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            diff=diff,
        )
    )
