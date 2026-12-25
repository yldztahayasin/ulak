"""Phase 3: place-name suggestions for event images, reviewed by an analyst.

Flow: analyst asks -> local vision model (Ollama) reads the photo -> each suggested NAME is looked up in the
gazetteer with the normal rules -> analyst approves one candidate -> an event_site location is created from the
GAZETTEER entry (never from the model). Recent conflict events are still served at district level by the normal
location rules.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from PIL import Image
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ai import media_geo as prompt
from app.ai.providers import ChatMessage, LLMError, LLMProvider, ModelConfig, build_provider
from app.core.config import get_settings
from app.domain.enums import (
    GeocodeStatus,
    ImageStatus,
    LocationPrecision,
    LocationRole,
    MediaGeoDecision,
    MediaGeoStatus,
)
from app.domain.geocode import decide, parse_name
from app.domain.geocode import norm as normalize_name
from app.domain.media_geo import drop_headline_echo, grounded_basis
from app.models import (
    AnalystImage,
    Country,
    DocumentImage,
    Event,
    EventLocation,
    EventSource,
    GeoAdminArea,
    GeoPlace,
    MediaGeoAnalysis,
    ProcessedDocument,
    RawDocument,
    Source,
    User,
)
from app.services import audit, geocoding, geodata, osv5m

log = logging.getLogger(__name__)

MAX_SIDE = 1024
GEOCODER = "media_geo+analyst"
# Automatic suggestions (dispatch_auto; off: its beat entry in workers/celery_app.py is commented out)
AUTO_DAILY_LIMIT = 100  # one photo took ~2 min on the current GPU (2026-12-19): 100 = ~3.5 h
AUTO_BATCH = 5


class MediaGeoError(ValueError):
    def __init__(self, message: str, code: int = 422):
        super().__init__(message)
        self.code = code


# --- which images ---------------------------------------------------------------------------------------------


def event_images(db: Session, event_id: uuid.UUID) -> list[tuple[uuid.UUID, str | None]]:
    """Stored lead images of the event's source reports: (raw_document_id, report title)."""
    rows = db.execute(
        select(DocumentImage.raw_document_id, ProcessedDocument.title)
        .join(ProcessedDocument, ProcessedDocument.raw_document_id == DocumentImage.raw_document_id)
        .join(EventSource, EventSource.processed_document_id == ProcessedDocument.id)
        .where(EventSource.event_id == event_id, DocumentImage.status == ImageStatus.OK)
        .distinct()
    ).all()
    return [(r[0], r[1]) for r in rows]


def request(db: Session, event_id: uuid.UUID, raw_document_id: uuid.UUID, user: User) -> MediaGeoAnalysis:
    if raw_document_id not in {i for i, _ in event_images(db, event_id)}:
        raise MediaGeoError("image not found for this event", 404)
    busy = db.scalar(
        select(MediaGeoAnalysis.id).where(
            MediaGeoAnalysis.event_id == event_id,
            MediaGeoAnalysis.raw_document_id == raw_document_id,
            MediaGeoAnalysis.status == MediaGeoStatus.PENDING,
        )
    )
    if busy:
        raise MediaGeoError("already queued", 409)
    a = MediaGeoAnalysis(event_id=event_id, raw_document_id=raw_document_id, requested_by=user.id)
    db.add(a)
    audit.record(db, "media_geo.request", user=user, entity_type="event", entity_id=event_id)
    db.commit()
    return a


def dispatch_auto(db: Session, enqueue: Callable[[uuid.UUID], None]) -> int:
    """Queue the lead photo of events that have no location yet, newest first: one photo per event, at most
    AUTO_DAILY_LIMIT per 24 h. Only suggestions come out; an analyst still approves every location."""
    used = db.scalar(
        select(func.count())
        .select_from(MediaGeoAnalysis)
        .where(
            MediaGeoAnalysis.requested_by.is_(None),
            MediaGeoAnalysis.raw_document_id.is_not(None),
            MediaGeoAnalysis.created_at > datetime.now(UTC) - timedelta(hours=24),
        )
    )
    n = min(AUTO_BATCH, AUTO_DAILY_LIMIT - (used or 0))
    if n <= 0:
        return 0
    has_image = (
        select(EventSource.event_id)
        .join(ProcessedDocument, ProcessedDocument.id == EventSource.processed_document_id)
        .join(DocumentImage, DocumentImage.raw_document_id == ProcessedDocument.raw_document_id)
        .where(EventSource.event_id == Event.id, DocumentImage.status == ImageStatus.OK)
    )
    event_ids = db.scalars(
        select(Event.id)
        .where(
            Event.merged_into_id.is_(None),
            Event.hidden_at.is_(None),
            has_image.exists(),
            ~select(EventLocation.id).where(EventLocation.event_id == Event.id).exists(),
            ~select(MediaGeoAnalysis.id).where(MediaGeoAnalysis.event_id == Event.id).exists(),
        )
        .order_by(Event.created_at.desc())
        .limit(n)
    ).all()
    queued = [MediaGeoAnalysis(event_id=e, raw_document_id=event_images(db, e)[0][0]) for e in event_ids]
    db.add_all(queued)
    db.commit()
    for a in queued:
        enqueue(a.id)
    return len(queued)


def store_image(
    db: Session, event_id: uuid.UUID | None, raw: bytes, user: User, filename: str | None, note: str | None
) -> AnalystImage:
    from app.services import media

    try:
        enc = media.reencode(raw, media.UPLOAD_MAX_BYTES, media.UPLOAD_MAX_PIXELS)
    except media.ImageRejected as exc:
        raise MediaGeoError(f"image rejected: {exc}") from exc
    ai = AnalystImage(
        event_id=event_id,
        uploaded_by=user.id,
        filename=(filename or "")[:200] or None,
        note=(note or "")[:1000] or None,
        data=enc.data,
        width=enc.width,
        height=enc.height,
        sha256=hashlib.sha256(enc.data).hexdigest(),
        original_sha256=hashlib.sha256(raw).hexdigest(),
        exif=media.exif_summary(raw),
        original_data=raw,
    )
    db.add(ai)
    db.flush()
    return ai


def upload(
    db: Session,
    event_id: uuid.UUID | None,
    raw: bytes,
    user: User,
    filename: str | None = None,
    note: str | None = None,
) -> MediaGeoAnalysis:
    """Analyst attaches an image to the event: EXIF summary extracted automatically, image stored re-encoded,
    analysed. The original is held until screening is over (its GPS is read only if screening passes)."""
    from app.services import media

    if event_id is not None and db.get(Event, event_id) is None:
        raise MediaGeoError("event not found", 404)
    ai = store_image(db, event_id, raw, user, filename, note)
    a = MediaGeoAnalysis(event_id=event_id, analyst_image_id=ai.id, requested_by=user.id)
    if event_id is None and (ai.exif or {}).get("has_gps"):
        # the image page shows the camera position at once; run() computes the same candidate again
        a.candidates = [_exif_candidate(db, media.exif_gps(raw))]
    db.add(a)
    if event_id is None:
        audit.record(db, "image_geo.upload", user=user, entity_type="analyst_image", entity_id=ai.id)
    else:
        audit.record(db, "media_geo.upload", user=user, entity_type="event", entity_id=event_id)
    db.commit()
    return a


def add_upload_gps(db: Session, a: MediaGeoAnalysis, raw: bytes, user: User) -> MediaGeoAnalysis:
    """The analyst's browser re-sends the original file once screening has passed: its GPS becomes a district
    candidate here and the point is dropped. Before screening nothing derived from GPS exists anywhere."""
    from app.services import media

    if a.analyst_image_id is None:
        raise MediaGeoError("only for uploaded images")
    if a.status != MediaGeoStatus.DONE or a.decision is not None:
        raise MediaGeoError("only for screened, undecided analyses", 409)
    if any(c.get("basis") == "exif_gps" for c in a.candidates or []):
        raise MediaGeoError("GPS already used", 409)
    ai = db.get(AnalystImage, a.analyst_image_id)
    if hashlib.sha256(raw).hexdigest() != ai.original_sha256:
        raise MediaGeoError("not the uploaded file")
    c = _exif_candidate(db, media.exif_gps(raw))
    a.candidates = [c, *(a.candidates or [])]
    audit.record(db, "media_geo.exif_gps", user=user, entity_type="event", entity_id=a.event_id)
    db.commit()
    return a


SCREENING_FLAGS = ("military_forces_or_equipment", "launch_or_firing", "military_facility", "identifiable_people")


# --- model call -----------------------------------------------------------------------------------------------


def _jpeg_bytes(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=85)
    return out.getvalue()


def _jpeg_b64(data: bytes) -> str:
    return base64.b64encode(_jpeg_bytes(data)).decode("ascii")


def vision_provider() -> LLMProvider:
    s = get_settings()
    return build_provider(
        ModelConfig(
            provider="ollama", model=s.vision_model, temperature=0.1, max_tokens=1024, timeout_seconds=300, num_ctx=4096
        ),
        s,
    )


def _headline(db: Session, a: MediaGeoAnalysis) -> str | None:
    if a.raw_document_id:
        return db.scalar(select(ProcessedDocument.title).where(ProcessedDocument.raw_document_id == a.raw_document_id))
    ev = db.get(Event, a.event_id) if a.event_id else None
    return ev.title if ev else None


def run(
    db: Session,
    analysis_id: uuid.UUID,
    provider: LLMProvider | None = None,
    gps_reader: Callable[[Session, DocumentImage], tuple[float, float] | None] | None = None,
    hints: Callable[[bytes], list[dict] | None] | None = None,
    automatic: bool = False,
) -> MediaGeoAnalysis | None:
    """automatic: nobody asked for this photo (dispatch_auto). Bayraklar bilgi olarak saklanır; eleme yapılmaz."""
    a = db.get(MediaGeoAnalysis, analysis_id)
    if a is None or a.status != MediaGeoStatus.PENDING:
        return a
    img = db.get(DocumentImage, a.raw_document_id) if a.raw_document_id else db.get(AnalystImage, a.analyst_image_id)
    try:
        if img is None or not img.data:
            raise MediaGeoError("image data missing")
        provider = provider or vision_provider()
        a.model, a.prompt_version = provider.config.model, prompt.MEDIA_PROMPT_VERSION
        headline = _headline(db, a)
        resp = provider.chat(
            [
                ChatMessage("system", prompt.SYSTEM),
                ChatMessage("user", prompt.user_prompt(headline), images=[_jpeg_b64(img.data)]),
            ],
            json_schema=prompt.vision_json_schema(),
        )
        a.latency_ms = resp.latency_ms
        a.input_tokens, a.output_tokens = resp.input_tokens, resp.output_tokens
        result = prompt.VisionResult.model_validate_json(resp.text)
    except (LLMError, ValidationError, MediaGeoError, OSError) as exc:
        a.status, a.error, a.finished_at = MediaGeoStatus.FAILED, str(exc)[:500], datetime.now(UTC)
        db.commit()
        return a
    flags = {k: getattr(result.content, k) for k in SCREENING_FLAGS}
    # Otomatik analizde askerî bayrak elemesi kaldırıldı: bayraklar bilgi olarak saklanır, analiz devam eder.
    a.flags = flags
    apply_result(db, a, result, headline=headline)
    if a.status == MediaGeoStatus.DONE:
        # optional OSV-5M country signal, only for photos that passed screening (never for refused ones)
        a.country_hints = (hints or osv5m.country_hints)(_jpeg_bytes(img.data))
    # GPS (TR): kamera GPS'i içerik analizinden sonra okunur. Haber görselinde orijinal kaynaktan
    # yeniden indirilir; analist yüklemesinde geçici original_data'dan okunur. Her fotoğrafta nokta adayı
    # (_exif_candidate). Nokta, analist onaylayana kadar API'de dönmez.
    if a.status == MediaGeoStatus.DONE and (img.exif or {}).get("has_gps"):
        if a.raw_document_id:
            point = (gps_reader or original_gps)(db, img)
        else:
            from app.services import media

            point = media.exif_gps(img.original_data) if img.original_data else None
        c = _exif_candidate(db, point)
        a.candidates = [c, *(a.candidates or [])]
    # ORİJİNAL DOSYA (TR): analiz bitince analistin yüklediği orijinal silinir.
    # FAILED durumunda tutulur ki analiz yeniden denenebilsin.
    if a.analyst_image_id and a.status == MediaGeoStatus.DONE:
        img.original_data = None
    db.commit()
    return a


def original_gps(db: Session, img: DocumentImage, http=None) -> tuple[float, float] | None:
    """Re-read the original file (our copy is re-encoded without EXIF) through SafeHttpClient."""
    from app.ingest.http import FetchError, SafeHttpClient
    from app.services import media

    if get_settings().is_offline:
        return None
    rate, respect = db.execute(
        select(Source.rate_limit_per_minute, Source.respect_robots)
        .join(RawDocument, RawDocument.source_id == Source.id)
        .where(RawDocument.id == img.raw_document_id)
    ).one_or_none() or (None, True)
    try:
        res = (http or SafeHttpClient()).get(
            img.source_url, respect_robots=respect is not False, rate_per_minute=rate or 10, accept=media.ACCEPT
        )
        return media.exif_gps(res.content)
    except FetchError as exc:
        log.info("media-geo: original image not re-read: %s", exc)
        return None


def _exif_candidate(db: Session, point: tuple[float, float] | None) -> dict:
    """Camera GPS of a photo -> a POINT candidate. Analyst approval puts it on the map (recent conflict events
    still get admin2 at most until the conflict delay, geocoding.point_withheld). The point is never returned
    by the API before approval (view() strips it)."""
    out = {
        "name": "",
        "country_iso2": None,
        "basis": "exif_gps",
        "evidence": "camera GPS in the original file (where the photographer stood)",
        "status": "not_found",
        "precision": None,
        "gazetteer": None,
        "note": "",
    }
    if point is None:
        out["note"] = "GPS could not be re-read from the original file"
        return out
    lat, lon = point
    row = db.execute(
        text(
            "SELECT id, name, level, parent_id, country_iso2 FROM geo_admin_areas "
            "WHERE ST_Covers(geom, ST_SetSRID(ST_Point(:lon, :lat), 4326)) ORDER BY level DESC LIMIT 1"
        ),
        {"lat": lat, "lon": lon},
    ).one_or_none()
    if row is None:
        out["note"] = "GPS outside the loaded boundaries"
        return out
    aid, name, level, parent, cc = row
    admin1 = parent if level == 2 else aid
    names = _area_names(db, [admin1, aid])
    out.update(
        name=name,
        country_iso2=cc,
        status="resolved",
        precision=LocationPrecision.POINT.value,
        note="camera position (point), in " + name,
        gazetteer={
            "kind": "exif_point",
            "ref": str(aid),
            "name": name,
            "country_iso2": cc,
            "keep_point": True,
            "point": [round(lat, 6), round(lon, 6)],
            "admin1": {"id": admin1, "name": names.get(admin1)} if admin1 else None,
            "admin2": {"id": aid, "name": name} if level == 2 else None,
        },
    )
    return out


def apply_result(db: Session, a: MediaGeoAnalysis, result: prompt.VisionResult, headline: str | None = None) -> None:
    f = result.content
    # only the yes/no screening flags: the model's free text (classification_reason) may describe the place, and a
    # refused photo must leave nothing of that behind
    a.flags = {k: getattr(f, k) for k in SCREENING_FLAGS}
    a.finished_at = datetime.now(UTC)
    # İçerik elemesi kaldırıldı: her analiz DONE olur.
    a.status = MediaGeoStatus.DONE
    kept, echoed = drop_headline_echo(result.visible_text, headline)
    if echoed:
        log.info("media-geo %s: dropped %d headline echo(es) from visible_text", a.id, echoed)
    a.visible_text = [t[:200] for t in kept]
    a.scene = result.scene
    cn = geocoding.country_names(db)
    seen: set[str] = set()
    unique = []
    for c in result.candidates:  # the model repeats a name with different bases: keep the first
        k = normalize_name(c.name)
        if k and k not in seen:
            seen.add(k)
            unique.append(c)
    a.candidates = [_resolve(db, c, cn, a.visible_text, facility=False) for c in unique]


def _area_names(db: Session, ids) -> dict[int, str]:
    ids = [i for i in ids if i]
    return (
        dict(db.execute(select(GeoAdminArea.id, GeoAdminArea.name).where(GeoAdminArea.id.in_(ids))).all())
        if ids
        else {}
    )


def _resolve(db: Session, c: prompt.PlaceCandidate, cn, visible_text: list[str], facility: bool = False) -> dict:
    out = {
        "name": c.name,
        "country_iso2": c.country_iso2,
        "basis": grounded_basis(c.basis, c.evidence, visible_text, name=c.name),
        "evidence": c.evidence,
        "status": "not_found",
        "precision": None,
        "gazetteer": None,
        "note": "",
    }
    if not geodata.loaded(db):
        out["note"] = "gazetteer not loaded"
        return out
    parsed = parse_name(c.name)
    as_country = cn.by_norm.get(parsed.key) if not parsed.qualifiers else None
    hint = c.country_iso2 or as_country
    cands = []
    if parsed.key and not as_country and not parsed.sublocal:
        cands = geocoding._place_candidates(db, parsed.key, cn) + geocoding._admin_candidates(db, parsed.key, cn)
    d = decide(parsed, cands, country_hint=hint, is_country_name=bool(as_country), role=LocationRole.EVENT_SITE)
    out["status"], out["note"] = d.status, d.reason
    out["precision"] = d.precision.value
    if d.candidate is None:
        return out
    ch = d.candidate
    admin1 = ch.admin1_id or (geocoding._parent_admin1(db, ch.admin2_id) if ch.admin2_id else None)
    keep_point, precision = d.keep_point, d.precision
    names = _area_names(db, [admin1, ch.admin2_id])
    out["precision"] = precision.value
    out["gazetteer"] = {
        "kind": ch.kind,
        "ref": ch.ref,
        "name": ch.name,
        "country_iso2": ch.country_iso2,
        "keep_point": keep_point,
        "admin1": {"id": admin1, "name": names.get(admin1)} if admin1 else None,
        "admin2": {"id": ch.admin2_id, "name": names.get(ch.admin2_id)} if ch.admin2_id else None,
    }
    return out


# --- shadow check (ShadowFinder-style analyst aid) ------------------------------------------------------------


def gazetteer_area_id(g: dict) -> int | None:
    """geo_admin_areas.id of a non-place gazetteer entry. `ref` is a geoBoundaries shapeID string for
    admin1/admin2 candidates (a numeric id only for the EXIF district), so use the admin ids instead."""
    return (g.get("admin2") or {}).get("id") or (g.get("admin1") or {}).get("id")


def _candidate_point(db: Session, g: dict) -> tuple[float, float] | None:
    """Internal only: a representative point of a gazetteer entry for the sun computation; never returned."""
    if g["kind"] == "exif_point" and g.get("point"):
        return float(g["point"][0]), float(g["point"][1])
    if g["kind"] == "place":
        row = db.execute(
            text("SELECT ST_Y(geom), ST_X(geom) FROM geo_places WHERE geonameid = :id"), {"id": int(g["ref"])}
        ).one_or_none()
    else:
        area = gazetteer_area_id(g)
        if area is None:
            return None
        row = db.execute(
            text(
                "SELECT ST_Y(p), ST_X(p) FROM (SELECT ST_PointOnSurface(geom) p FROM geo_admin_areas WHERE id = :id) q"
            ),
            {"id": int(area)},
        ).one_or_none()
    return (float(row[0]), float(row[1])) if row and row[0] is not None else None


def shadow_check(
    db: Session,
    a: MediaGeoAnalysis,
    when: datetime,
    object_height: float,
    shadow_length: float,
    user: User,
    tolerance_deg: float = 2.0,
    time_uncertainty_min: int = 0,
) -> dict:
    """Compare the sun elevation measured from a shadow in the photo with the sun elevation at each resolved
    candidate (and at every province of the world) at the given UTC time. Output is verdicts and names only:
    no coordinate, no band, nothing stored except an audit entry."""
    from app.domain import sun

    if a.status != MediaGeoStatus.DONE:
        raise MediaGeoError("only finished, not refused analyses can be checked", 409)
    try:
        measured = sun.shadow_elevation(object_height, shadow_length)
    except ValueError as exc:
        raise MediaGeoError(str(exc)) from exc
    if when.tzinfo is None:
        raise MediaGeoError("time must include a UTC offset")

    def _fit(lat, lon):
        return sun.fit(lat, lon, when, measured, tolerance_deg, time_uncertainty_min)

    cands = []
    for i, c in enumerate(a.candidates or []):
        g = c.get("gazetteer")
        p = _candidate_point(db, g) if c.get("status") == "resolved" and g else None
        if p is None:
            cands.append({"index": i, "name": c.get("name"), "verdict": "not_checked"})
            continue
        f = _fit(*p)
        cands.append(
            {
                "index": i,
                "name": g["name"],
                "verdict": f.verdict,
                "expected_deg": f.expected_deg,
                "delta_deg": f.delta_deg,
            }
        )
    rows = db.execute(
        text(
            "SELECT country_iso2, ST_Y(p), ST_X(p) FROM (SELECT country_iso2, ST_PointOnSurface(geom) p "
            "FROM geo_admin_areas WHERE level = 1) q"
        )
    ).all()
    per: dict[str, list[int]] = {}
    for cc, lat, lon in rows:
        if cc is None or lat is None:
            continue
        hit = _fit(lat, lon).verdict == "consistent"
        m = per.setdefault(cc, [0, 0])
        m[0] += hit
        m[1] += 1
    countries = sorted(
        ({"country_iso2": cc, "provinces_consistent": h, "provinces_total": t} for cc, (h, t) in per.items() if h),
        key=lambda r: (-r["provinces_consistent"] / r["provinces_total"], r["country_iso2"]),
    )
    audit.record(db, "media_geo.shadow_check", user=user, entity_type="event", entity_id=a.event_id)
    db.commit()
    return {
        "measured_deg": round(measured, 1),
        "tolerance_deg": tolerance_deg,
        "time_utc": when.astimezone(UTC).isoformat(),
        "time_uncertainty_min": time_uncertainty_min,
        "candidates": cands,
        "countries": countries,
        "note": "Assumes a vertical object on level ground and a correct UTC time. Consistency does not prove a "
        "place; inconsistency is strong evidence against it only when the time is certain. Province check uses one "
        "interior point per province (large provinces are approximate).",
    }


# --- analyst decision -----------------------------------------------------------------------------------------


def approve(db: Session, a: MediaGeoAnalysis, index: int, user: User) -> EventLocation:
    if a.status != MediaGeoStatus.DONE:
        raise MediaGeoError("only finished analyses can be approved", 409)
    if a.event_id is None:
        raise MediaGeoError("attach the image to an event first", 409)
    if a.decision is not None:
        raise MediaGeoError("already decided", 409)
    cands = a.candidates or []
    if not 0 <= index < len(cands) or cands[index].get("status") != "resolved" or not cands[index].get("gazetteer"):
        raise MediaGeoError("candidate is not resolved in the gazetteer")
    c, g = cands[index], cands[index]["gazetteer"]
    geom = None
    if g["kind"] == "place" and g["keep_point"]:
        geom = db.scalar(select(GeoPlace.geom).where(GeoPlace.geonameid == int(g["ref"])))
    elif g["kind"] == "exif_point" and g.get("keep_point") and g.get("point"):
        lat, lon = g["point"]
        geom = func.ST_SetSRID(func.ST_Point(float(lon), float(lat)), 4326)
    cc = g["country_iso2"] if g["country_iso2"] and db.get(Country, g["country_iso2"]) else None
    loc = EventLocation(
        event_id=a.event_id,
        name=g["name"],
        country_iso2=cc,
        precision=LocationPrecision(c["precision"]),
        geom=geom,
        geocoder=GEOCODER,
        geocoder_ref=str(g["ref"])[:100],
        role=LocationRole.EVENT_SITE,
        geocode_status=GeocodeStatus.RESOLVED,
        geocode_note=f"approved by analyst from an image (basis: {c['basis']}; evidence: {c['evidence'][:120]})",
        admin1_id=(g.get("admin1") or {}).get("id"),
        admin2_id=(g.get("admin2") or {}).get("id"),
    )
    db.add(loc)
    db.flush()
    ev = db.get(Event, a.event_id)
    order = geocoding._PRECISION_ORDER
    if order.index(loc.precision) > order.index(ev.location_precision):
        ev.location_precision = loc.precision
    a.decision, a.decided_by, a.decided_at = MediaGeoDecision.APPROVED, user.id, datetime.now(UTC)
    a.approved_index, a.location_id = index, loc.id
    audit.record(
        db,
        "media_geo.approve",
        user=user,
        entity_type="event",
        entity_id=a.event_id,
        diff={
            "location": {"old": None, "new": f"{g['name']} ({c['precision']})"},
            "basis": {"old": None, "new": c["basis"]},
        },
    )
    db.commit()
    return loc


def reject(db: Session, a: MediaGeoAnalysis, user: User) -> None:
    if a.decision is not None:
        raise MediaGeoError("already decided", 409)
    a.decision, a.decided_by, a.decided_at = MediaGeoDecision.REJECTED, user.id, datetime.now(UTC)
    audit.record(db, "media_geo.reject", user=user, entity_type="event", entity_id=a.event_id)
    db.commit()


# API'YE GİDEN ADAYLAR (TR): kamera GPS noktası onaydan önce yalnız inceleme yetkisine gösterilir (add_camera_points).
# Onaylanınca normal olay
# konumu olur ve çatışma gecikmesi dahil tüm sunum kurallarına (geocoding.location_view) tabi olur.
def _public_candidates(cands: list[dict] | None) -> list[dict] | None:
    """Candidates as served: the camera GPS point stays server-side until an analyst approves it (then it is an
    event location and follows the normal serving rules, incl. the conflict delay)."""
    if cands is None:
        return None
    out = []
    for c in cands:
        g = c.get("gazetteer")
        if isinstance(g, dict) and "point" in g:
            c = {**c, "gazetteer": {k: v for k, v in g.items() if k != "point"}}
        out.append(dict(c))
    return out


# Only suggestions with evidence in the photo get a point: a number next to a headline guess looks like a finding.
CITY_POINT_BASES = ("visible_text", "landmark")


def add_city_points(db: Session, views: list[dict]) -> None:
    """Add `city_point` {lat, lon} to served place candidates: the GAZETTEER's point of the suggested town, not where
    the photo was taken. Not for camera GPS (add_camera_points) or provinces/districts (areas)."""
    places: dict[int, list[dict]] = {}
    for v in views:
        for c in v["candidates"] or []:
            g = c.get("gazetteer")
            if c.get("basis") in CITY_POINT_BASES and g and g["kind"] == "place" and g.get("keep_point"):
                places.setdefault(int(g["ref"]), []).append(c)
    if not places:
        return
    rows = db.execute(
        select(GeoPlace.geonameid, func.ST_Y(GeoPlace.geom), func.ST_X(GeoPlace.geom)).where(
            GeoPlace.geonameid.in_(places), GeoPlace.geom.is_not(None)
        )
    )
    for gid, lat, lon in rows:
        for c in places[gid]:
            # new dict: the stored JSON must not change
            c["gazetteer"] = {**c["gazetteer"], "city_point": {"lat": round(lat, 4), "lon": round(lon, 4)}}


def add_camera_points(analyses: list[MediaGeoAnalysis], views: list[dict]) -> None:
    """Add `camera_point` {lat, lon} to served camera GPS candidates: where the photo was taken, from the original
    file's EXIF. For reviewers only (the caller checks), so they can judge it before approving. The conflict
    delay does not apply here; it does to the approved location (geocoding.location_view)."""
    for a, v in zip(analyses, views, strict=True):
        for stored, c in zip(a.candidates or [], v["candidates"] or [], strict=True):
            point = (stored.get("gazetteer") or {}).get("point")
            if stored.get("basis") == "exif_gps" and point:
                c["gazetteer"] = {**c["gazetteer"], "camera_point": {"lat": point[0], "lon": point[1]}}


def view(a: MediaGeoAnalysis) -> dict:
    return {
        "id": str(a.id),
        "raw_document_id": str(a.raw_document_id) if a.raw_document_id else None,
        "analyst_image_id": str(a.analyst_image_id) if a.analyst_image_id else None,
        "status": a.status.value if a.status else None,
        "model": a.model,
        "prompt_version": a.prompt_version,
        "flags": a.flags,
        "refused_reason": a.refused_reason,
        "visible_text": a.visible_text,
        "scene": a.scene,
        "candidates": _public_candidates(a.candidates),
        "country_hints": a.country_hints,
        "error": a.error,
        "latency_ms": a.latency_ms,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "finished_at": a.finished_at.isoformat() if a.finished_at else None,
        "decision": a.decision.value if a.decision else None,
        "approved_index": a.approved_index,
    }
