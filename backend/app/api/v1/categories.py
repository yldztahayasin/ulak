from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import CatalogReader, DbSession, require_permission
from app.models import Category, Subcategory, User
from app.schemas.catalog import (
    CategoryCreate,
    CategoryOut,
    CategoryUpdate,
    SubcategoryCreate,
    SubcategoryOut,
    SubcategoryUpdate,
)
from app.services import audit

router = APIRouter(prefix="/categories", tags=["categories"])
Editor = Annotated[User, Depends(require_permission("categories:write"))]


@router.get("", response_model=list[CategoryOut])
def list_categories(db: DbSession, reader: CatalogReader, include_inactive: bool = False) -> list[CategoryOut]:
    stmt = select(Category).order_by(Category.sort_order, Category.id)
    if not include_inactive:
        stmt = stmt.where(Category.is_active.is_(True))
    out = [CategoryOut.model_validate(c) for c in db.scalars(stmt)]
    if not include_inactive:
        out = [c.model_copy(update={"subcategories": [s for s in c.subcategories if s.is_active]}) for c in out]
    return out


@router.post("", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(body: CategoryCreate, db: DbSession, user: Editor) -> Category:
    if db.scalar(select(Category).where(Category.slug == body.slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Slug already exists")
    cat = Category(**body.model_dump())
    db.add(cat)
    db.flush()
    audit.record(
        db, "category.create", user=user, entity_type="category", entity_id=cat.id, diff=body.model_dump(mode="json")
    )
    db.commit()
    db.refresh(cat)
    return cat


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(category_id: int, body: CategoryUpdate, db: DbSession, user: Editor) -> Category:
    cat = db.get(Category, category_id)
    if cat is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Category not found")
    diff = audit.apply_update(cat, body)
    if diff:
        audit.record(db, "category.update", user=user, entity_type="category", entity_id=cat.id, diff=diff)
    db.commit()
    db.refresh(cat)
    return cat


@router.post("/{category_id}/subcategories", response_model=SubcategoryOut, status_code=status.HTTP_201_CREATED)
def create_subcategory(category_id: int, body: SubcategoryCreate, db: DbSession, user: Editor) -> Subcategory:
    if db.get(Category, category_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Category not found")
    exists = db.scalar(select(Subcategory).where(Subcategory.category_id == category_id, Subcategory.slug == body.slug))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Slug already exists in category")
    sub = Subcategory(category_id=category_id, **body.model_dump())
    db.add(sub)
    db.flush()
    audit.record(
        db,
        "subcategory.create",
        user=user,
        entity_type="subcategory",
        entity_id=sub.id,
        diff=body.model_dump(mode="json"),
    )
    db.commit()
    return sub


@router.patch("/{category_id}/subcategories/{sub_id}", response_model=SubcategoryOut)
def update_subcategory(
    category_id: int, sub_id: int, body: SubcategoryUpdate, db: DbSession, user: Editor
) -> Subcategory:
    sub = db.get(Subcategory, sub_id)
    if sub is None or sub.category_id != category_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subcategory not found")
    diff = audit.apply_update(sub, body)
    if diff:
        audit.record(db, "subcategory.update", user=user, entity_type="subcategory", entity_id=sub.id, diff=diff)
    db.commit()
    return sub
