import io
from datetime import date

from PIL import Image

from app.domain import exif as E
from app.services.media import exif_gps, exif_summary


def _jpeg(gps=True, software="Adobe Photoshop 25.0", taken="2026:12:10 14:03:00", offset="+03:00") -> bytes:
    im = Image.new("RGB", (400, 300), (10, 20, 30))
    ex = im.getexif()
    ex[E.MAKE], ex[E.MODEL], ex[E.SOFTWARE] = "Canon", "Canon EOS R6", software
    ex[0x013B] = "Jane Photographer"  # Artist: never kept
    sub = ex.get_ifd(E.EXIF_IFD)
    sub[E.DATETIME_ORIGINAL], sub[E.OFFSET_TIME_ORIGINAL] = taken, offset
    sub[0xA431] = "SN123456"  # BodySerialNumber: never kept
    if gps:
        g = ex.get_ifd(E.GPS_IFD)
        g[E.GPS_LAT_REF], g[E.GPS_LAT] = "N", (41.0, 53.0, 30.0)
        g[E.GPS_LON_REF], g[E.GPS_LON] = "E", (12.0, 30.0, 0.0)
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex)
    return buf.getvalue()


def test_summary_keeps_time_camera_software_but_no_position_or_identity():
    s = exif_summary(_jpeg())
    assert s == {
        "taken_at": "2026-12-10T14:03:00+03:00",
        "timezone_known": True,
        "camera": "Canon EOS R6",
        "software": "Adobe Photoshop 25.0",
        "edited": True,
        "has_gps": True,
        "settings": s["settings"],
    }
    text = str(s)
    assert "41." not in text and "12.5" not in text and "SN123" not in text and "Jane" not in text


def test_gps_point_is_decoded_for_transient_use():
    lat, lon = exif_gps(_jpeg())
    assert abs(lat - 41.8917) < 1e-3 and abs(lon - 12.5) < 1e-6
    assert exif_gps(_jpeg(gps=False)) is None


def test_no_metadata_and_broken_values():
    buf = io.BytesIO()
    Image.new("RGB", (80, 60)).save(buf, "PNG")
    assert exif_summary(buf.getvalue()) is None
    assert E.parse_exif_time("0000:00:00 00:00:00") is None
    assert E.gps_point({E.GPS_LAT: (0, 0, 0), E.GPS_LON: (0, 0, 0)}) is None  # null island = unset


def test_date_check_flags_older_photo():
    s = exif_summary(_jpeg(taken="2024:03:01 10:00:00", offset=""))
    assert s["timezone_known"] is False
    assert E.date_check(s, date(2026, 12, 12)) == {"status": "older", "days": 1016}
    assert E.date_check(exif_summary(_jpeg()), date(2026, 12, 11))["status"] == "consistent"
    assert E.date_check(None, date(2026, 12, 11)) is None


def test_camera_settings_extracted_without_identity():
    ifd0 = {E.ORIENTATION: 6}
    exif = {
        E.LENS_MAKE: "Canon",
        E.LENS_MODEL: "RF24-105mm F4 L",
        E.FOCAL_LENGTH: (50, 1),
        E.FOCAL_35MM: 50,
        E.F_NUMBER: (4, 1),
        E.EXPOSURE_TIME: (1, 250),
        E.ISO: 400,
        E.FLASH: 16,
        E.PIXEL_X: 6000,
        E.PIXEL_Y: 4000,
        0xA431: "SN123",  # body serial: never kept
    }
    s = E.camera_settings(ifd0, exif)
    assert s == {
        "lens": "Canon RF24-105mm F4 L",
        "focal_mm": 50.0,
        "focal_35mm": 50,
        "f_number": 4.0,
        "exposure": "1/250",
        "iso": 400,
        "flash": False,
        "pixels": "6000x4000",
        "orientation": 6,
    }
    assert E.camera_settings({}, {E.ISO: "junk", E.F_NUMBER: (1, 0)}) == {}
