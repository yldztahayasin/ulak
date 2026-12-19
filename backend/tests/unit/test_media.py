"""Feed image URLs and image re-encoding."""

import io

import feedparser
import pytest
from PIL import Image

from app.ingest.connectors.rss import image_url
from app.services.media import ImageRejected, reencode

FEED = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>t</title>
<item><title>video first</title><link>https://n.test/1</link>
  <media:content url="https://cdn.test/v.mp4" medium="video"/>
  <media:content url="https://cdn.test/a.jpg" medium="image"/></item>
<item><title>thumb</title><link>https://n.test/2</link><media:thumbnail url="https://cdn.test/t.jpg"/></item>
<item><title>enclosure</title><link>https://n.test/3</link>
  <enclosure url="https://cdn.test/e.png" type="image/png" length="1"/></item>
<item><title>inline</title><link>https://n.test/4</link>
  <description>&lt;p&gt;x&lt;img class="a" src="/img/i.webp?w=1&amp;amp;h=2"&gt;&lt;/p&gt;</description></item>
<item><title>script</title><link>https://n.test/5</link>
  <description>&lt;img src="javascript:alert(1)"&gt;</description></item>
<item><title>none</title><link>https://n.test/6</link><description>text only</description></item>
</channel></rss>"""


def test_image_url_from_feed():
    entries = feedparser.parse(FEED).entries
    got = [image_url(e, e.link) for e in entries]
    assert got == [
        "https://cdn.test/a.jpg",
        "https://cdn.test/t.jpg",
        "https://cdn.test/e.png",
        "https://n.test/img/i.webp?w=1&h=2",
        None,
        None,
    ]


def _img(fmt="JPEG", size=(400, 300), mode="RGB", **save) -> bytes:
    b = io.BytesIO()
    Image.new(mode, size, (200, 30, 30) if mode == "RGB" else 1).save(b, fmt, **save)
    return b.getvalue()


def test_reencode_to_bounded_webp_without_metadata():
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # Make
    raw = _img(size=(2000, 1000), exif=exif.tobytes())
    out = reencode(raw)
    assert out.data[:4] == b"RIFF" and out.data[8:12] == b"WEBP"
    assert (out.width, out.height) == (960, 480)
    with Image.open(io.BytesIO(out.data)) as im:
        assert not im.getexif() and b"SecretCam" not in out.data


@pytest.mark.parametrize(
    "raw",
    [
        b"<html>not an image</html>",
        _img(size=(20, 20)),  # tracking pixel
        _img("BMP"),  # format not allowed
        _img("PNG", size=(9500, 9500), mode="1"),  # decompression bomb (tiny file, 90 MP)
        _img()[:200],  # truncated
    ],
)
def test_reencode_rejects(raw):
    with pytest.raises(ImageRejected):
        reencode(raw)


def test_gif_and_png_accepted():
    assert reencode(_img("GIF")).width == 400
    assert reencode(_img("PNG")).height == 300


def test_page_image_url():
    from app.services.media import page_image_url

    page = """<html><head><title>x</title>
    <meta content="/up/a.jpg" property="og:image"><meta name="twitter:image" content="https://t.test/t.jpg">
    </head><body><meta property="og:image" content="https://late.test/x.jpg"></body></html>"""
    assert page_image_url(page, "https://news.test/p/1") == "https://news.test/up/a.jpg"
    early_close = '<html><head><title>x</title></head><meta property="og:image" content="https://aa.test/i.jpg"/>'
    assert page_image_url(early_close, "https://aa.test/p") == "https://aa.test/i.jpg"  # AA layout
    assert page_image_url('<meta name="twitter:image" content="https://t.test/t.jpg">', "https://n.test/") == (
        "https://t.test/t.jpg"
    )
    assert page_image_url('<meta property="og:image" content="javascript:alert(1)">', "https://n.test/") is None
    assert page_image_url("<html><head></head><body><img src=a.jpg></body>", "https://n.test/") is None
    assert page_image_url("<meta property='og:image' content='https://x.test/a.jpg'<<<<", "https://n.test/") in (
        None,
        "https://x.test/a.jpg",
    )


def test_stored_quality_follows_setting(monkeypatch):
    """Low WebP quality cut OSV-5M country accuracy 70% -> 51% (evals/media_geo.py); default is 95."""
    import io as _io

    from PIL import Image as _Image

    from app.core.config import get_settings
    from app.services import media as _media

    buf = _io.BytesIO()
    _Image.effect_noise((400, 300), 60).convert("RGB").save(buf, "PNG")
    s = get_settings()
    assert s.media_image_quality == 95
    hi = _media.reencode(buf.getvalue()).data
    monkeypatch.setattr(s, "media_image_quality", 70)
    lo = _media.reencode(buf.getvalue()).data
    assert len(hi) > len(lo)
