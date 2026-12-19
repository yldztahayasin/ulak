"""Rules for image geolocation suggestions (pure; see CLAUDE.md "Kesin sınırlar").

- A photo that shows forces, military equipment or a launch is NOT geolocated: no candidates are kept, so the
  system can never be used to locate units, vehicles, ships, air defence or firing points from imagery.
- A photo of a military facility: suggestions are capped at district level, never a point.
- A "visible_text" candidate must quote text that the model also transcribed; otherwise it is downgraded to
  "unverified". Landmark / headline candidates are labelled as such. Nothing is stored without an analyst.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from app.domain.geocode import norm


@dataclass(frozen=True)
class Screening:
    refused: bool
    reason: str | None
    facility_cap: bool  # district at most, no coordinates


# --- GÖRSEL ELEME KARARI (TR) ----------------------------------------------------------------------------------
# Görsel modelin (app/ai/media_geo.py) verdiği içerik işaretlerine göre fotoğrafın konumlandırılıp
# konumlandırılmayacağına burada karar verilir. Saf fonksiyondur; veritabanına dokunmaz.
#   * military_forces_or_equipment = true  -> REDDEDİLİR: asker, askerî araç, gemi, uçak, İHA, hava savunması,
#     silah ya da bunların konumu görünüyor. Hiçbir aday, yazı, sahne bilgisi saklanmaz; GPS hiç okunmaz.
#   * launch_or_firing = true              -> REDDEDİLİR: füze/roket/topçu atışı ya da fırlatıcı görünüyor.
#   * military_facility = true             -> KABUL, ama SINIRLI: üs, kışla, askerî havalimanı/liman, depo,
#     kontrol noktası. Öneriler en fazla ilçe düzeyinde kalır; nokta (koordinat) verilmez.
#   * hepsi false                           -> normal akış: aday yerler, kamera GPS'i nokta adayı olarak.
# Neden: CLAUDE.md "Kesin sınırlar" — askerî unsur konumu, atış noktası ve askerî tesis koordinatı yazılmaz.
# Bu fonksiyon apply_result() (services/media_geo.py) tarafından çağrılır.
def screen(military_forces_or_equipment: bool, launch_or_firing: bool, military_facility: bool) -> Screening:
    if military_forces_or_equipment or launch_or_firing:
        what = "launch or firing" if launch_or_firing else "military forces or equipment"
        return Screening(True, f"photo shows {what}: not geolocated", False)
    return Screening(False, None, military_facility)


def _name_in(name: str, text: str) -> bool:
    """The place name (or a close spelling: Rome/ROMA, Beyoglu/BEYOĞLU) occurs in the text."""
    nn, tn = norm(name), norm(text)
    if not nn or not tn:
        return False
    if nn in tn:
        return True
    words = tn.split()
    return all(
        any(len(w) >= 4 and SequenceMatcher(None, nw, w).ratio() >= 0.75 for w in words)
        for nw in nn.split()
        if len(nw) >= 3
    ) and any(len(nw) >= 3 for nw in nn.split())


def drop_headline_echo(visible_text: list[str], headline: str | None) -> tuple[list[str], int]:
    """Remove transcriptions that are (near) copies of the report headline. The vision model sometimes copies
    the headline it was given into visible_text (live: a Greek headline 'read' from a photo with no text);
    kept, it would promote a headline guess to 'visible text' evidence. Short items (signs like 'YHT') are kept
    even when the headline contains them. Returns (kept, dropped_count)."""
    hn = norm(headline or "")
    if not hn:
        return list(visible_text), 0
    kept: list[str] = []
    for t in visible_text:
        tn = norm(t)
        echo = len(tn) >= 12 and (tn in hn or SequenceMatcher(None, tn, hn).ratio() >= 0.6)
        if not echo:
            kept.append(t)
    return kept, len(visible_text) - len(kept)


def grounded_basis(basis: str, evidence: str, visible_text: list[str], name: str | None = None) -> str:
    """'visible_text' only when the evidence really is among the transcribed text (normalized substring) AND the
    suggested name itself is written in it: a transcribed headline about European airports does not make
    "London" visible text."""
    if basis != "visible_text":
        return basis
    ev = norm(evidence)
    for t in visible_text:
        tn = norm(t)
        if ev and tn and (ev in tn or (len(tn) >= 4 and tn in ev)):
            return "visible_text" if name is None or _name_in(name, evidence) else "unverified"
    return "unverified"
