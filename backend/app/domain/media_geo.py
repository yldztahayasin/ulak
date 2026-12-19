"""Rules for image geolocation suggestions (pure).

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


# --- İÇERİK ELEME (kaldırıldı) ---
# Eskiden askerî birlik/teçhizat/atış görünen fotoğraflar reddedilir, askerî tesis fotoğrafları ilçeyle
# sınırlanırdı. Bu kısıtlamalar kaldırıldı; screen() her zaman kabul eder.
def accept_image(
    military_forces_or_equipment: bool,
    launch_or_firing: bool,
    military_facility: bool
) -> dict:

    return {
        "accepted": True,
        "military_forces_or_equipment": military_forces_or_equipment,
        "launch_or_firing": launch_or_firing,
        "military_facility": military_facility,
        "military_content_detected": any([
            military_forces_or_equipment,
            launch_or_firing,
            military_facility
        ])
    }
def screen(
    military_forces_or_equipment: bool,
    launch_or_firing: bool,
    military_facility: bool,
) -> Screening:
    """İçerik elemesi kaldırıldı: hiçbir görsel reddedilmez, tesis üst sınırı uygulanmaz.

    Bayraklar yine modelden gelir ve `flags` alanında bilgi olarak saklanır; ama konumlandırmayı
    etkilemez. GPS noktası her durumda tam nokta adayı olarak üretilir.
    """
    return Screening(refused=False, reason=None, facility_cap=False)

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
