"""EXIF metadata of downloaded images: what may be kept and what it says about the photo.

(TR) EXIF özeti yüklemede/indirmede otomatik çıkarılır. Özette GPS değeri, seri no, sahip/sanatçı adı, benzersiz
kimlik tutulmaz (kişisel veri). GPS yalnız görsel elemesi geçince services/media_geo içinde okunur.

Kept (summary, extracted automatically): capture time, camera make/model, lens, focal length, aperture, exposure,
ISO, flash, original pixel size, orientation, editing software, whether GPS was present.
Never in the summary: GPS values (the photographer's position — read only after content screening passed and turned
into a point candidate for analyst approval, see services/media_geo), serial numbers, owner / artist names,
unique ids, maker notes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone

# EXIF tag ids (TIFF / Exif IFD)
MAKE, MODEL, SOFTWARE, DATETIME = 271, 272, 305, 306
EXIF_IFD, GPS_IFD = 0x8769, 0x8825
DATETIME_ORIGINAL, OFFSET_TIME_ORIGINAL = 36867, 36881
GPS_LAT_REF, GPS_LAT, GPS_LON_REF, GPS_LON = 1, 2, 3, 4
ORIENTATION = 274
EXPOSURE_TIME, F_NUMBER, ISO, FLASH, FOCAL_LENGTH = 33434, 33437, 34855, 37385, 37386
PIXEL_X, PIXEL_Y, FOCAL_35MM, LENS_MAKE, LENS_MODEL = 40962, 40963, 41989, 42035, 42036

EDITORS = ("photoshop", "lightroom", "gimp", "snapseed", "picsart", "facetune", "affinity", "pixelmator", "canva")
RECYCLED_AFTER = timedelta(days=2)  # photo taken more than this before the event day -> possibly an older photo


def _clean(v, limit: int = 80) -> str | None:
    if v is None:
        return None
    if isinstance(v, bytes):
        v = v.decode("utf-8", "ignore")
    s = re.sub(r"[\x00-\x1f\x7f]", "", str(v)).strip()
    return s[:limit] or None


def parse_exif_time(raw, offset=None) -> datetime | None:
    s = _clean(raw, 40)
    if not s:
        return None
    try:
        dt = datetime.strptime(s[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    if not 1990 <= dt.year <= 2100:
        return None
    off = _clean(offset, 10)
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", off or "")
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return dt.replace(tzinfo=timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))))
    return dt  # naive: local time of the camera, zone unknown


def _rational(x) -> float:
    if isinstance(x, tuple) and len(x) == 2:
        return float(x[0]) / float(x[1]) if x[1] else 0.0
    return float(x)


def gps_point(gps: dict) -> tuple[float, float] | None:
    """(lat, lon) from a GPS IFD, or None. Transient: callers must not persist it."""
    try:
        lat_v, lon_v = gps.get(GPS_LAT), gps.get(GPS_LON)
        if not lat_v or not lon_v:
            return None
        lat = sum(_rational(v) / d for v, d in zip(lat_v, (1, 60, 3600), strict=False))
        lon = sum(_rational(v) / d for v, d in zip(lon_v, (1, 60, 3600), strict=False))
        if _clean(gps.get(GPS_LAT_REF), 2) in ("S", "s"):
            lat = -lat
        if _clean(gps.get(GPS_LON_REF), 2) in ("W", "w"):
            lon = -lon
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return lat, lon


@dataclass(frozen=True)
class ExifSummary:
    taken_at: datetime | None
    timezone_known: bool
    camera: str | None
    software: str | None
    edited: bool
    has_gps: bool
    settings: dict | None = None  # lens, focal length, aperture, exposure, ISO, flash, size, orientation

    def as_json(self) -> dict:
        return {
            "taken_at": self.taken_at.isoformat() if self.taken_at else None,
            "timezone_known": self.timezone_known,
            "camera": self.camera,
            "software": self.software,
            "edited": self.edited,
            "has_gps": self.has_gps,
            "settings": self.settings or None,
        }


def _num(v) -> float | None:
    try:
        f = _rational(v[0] if isinstance(v, tuple) and len(v) == 1 else v)
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None
    return f if f == f and 0 <= f < 1e7 else None


def camera_settings(ifd0: dict, exif: dict) -> dict:
    out: dict = {}
    lens = " ".join(x for x in (_clean(exif.get(LENS_MAKE), 40), _clean(exif.get(LENS_MODEL), 60)) if x)
    if lens:
        out["lens"] = lens[:100]
    if (f := _num(exif.get(FOCAL_LENGTH))) is not None and f > 0:
        out["focal_mm"] = round(f, 1)
    if (f := _num(exif.get(FOCAL_35MM))) is not None and f > 0:
        out["focal_35mm"] = int(f)
    if (f := _num(exif.get(F_NUMBER))) is not None and f > 0:
        out["f_number"] = round(f, 1)
    if (t := _num(exif.get(EXPOSURE_TIME))) is not None and t > 0:
        out["exposure"] = f"1/{round(1 / t)}" if t < 1 else f"{round(t, 1)}"
    if (i := _num(exif.get(ISO))) is not None and i > 0:
        out["iso"] = int(i)
    if (fl := _num(exif.get(FLASH))) is not None:
        out["flash"] = bool(int(fl) & 1)
    w, h = _num(exif.get(PIXEL_X)), _num(exif.get(PIXEL_Y))
    if w and h:
        out["pixels"] = f"{int(w)}x{int(h)}"
    if (o := _num(ifd0.get(ORIENTATION))) is not None and 1 <= o <= 8:
        out["orientation"] = int(o)
    return out


def summarize(ifd0: dict, exif: dict, gps: dict) -> ExifSummary | None:
    """None when the image carries nothing worth keeping."""
    taken = parse_exif_time(exif.get(DATETIME_ORIGINAL), exif.get(OFFSET_TIME_ORIGINAL)) or parse_exif_time(
        ifd0.get(DATETIME)
    )
    make, model = _clean(ifd0.get(MAKE), 40), _clean(ifd0.get(MODEL), 60)
    camera = (
        model if make and model and model.lower().startswith(make.lower()) else " ".join(x for x in (make, model) if x)
    )
    software = _clean(ifd0.get(SOFTWARE))
    edited = bool(software and any(e in software.lower() for e in EDITORS))
    has_gps = gps_point(gps) is not None
    settings = camera_settings(ifd0, exif)
    s = ExifSummary(taken, bool(taken and taken.tzinfo), camera or None, software, edited, has_gps, settings)
    return s if (s.taken_at or s.camera or s.software or s.has_gps or settings) else None


def date_check(exif: dict | None, event_day: date | None) -> dict | None:
    """Compare capture time with the event day: an older photo is a recycled-image warning, not proof."""
    if not exif or not exif.get("taken_at") or event_day is None:
        return None
    taken = datetime.fromisoformat(exif["taken_at"])
    day = taken.astimezone(UTC).date() if taken.tzinfo else taken.date()
    if day < event_day - RECYCLED_AFTER:
        return {"status": "older", "days": (event_day - day).days}
    if day > event_day + RECYCLED_AFTER:
        return {"status": "after", "days": (day - event_day).days}
    return {"status": "consistent", "days": abs((event_day - day).days)}
