from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, or_, select

from app.api.deps import CatalogReader, DbSession
from app.models import Country
from app.schemas.catalog import CountryOut

router = APIRouter(prefix="/countries", tags=["countries"])


@router.get("", response_model=list[CountryOut])
def list_countries(db: DbSession, reader: CatalogReader, q: str | None = None, lang: str = "tr") -> list[Country]:
    order = Country.name_tr if lang == "tr" else Country.name_en
    stmt = select(Country).order_by(order)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Country.name_tr).like(like),
                func.lower(Country.name_en).like(like),
                func.lower(Country.iso2) == q.lower(),
            )
        )
    return list(db.scalars(stmt))


@router.get("/{iso2}", response_model=CountryOut)
def get_country(iso2: str, db: DbSession, reader: CatalogReader) -> Country:
    country = db.get(Country, iso2.upper())
    if country is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Country not found")
    return country
