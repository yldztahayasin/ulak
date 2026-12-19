import json

import pytest

from app.ai.media_geo import VisionResult
from app.ai.providers import AnthropicProvider, ChatMessage, LLMError, ModelConfig
from app.domain.media_geo import drop_headline_echo, grounded_basis, screen


def test_forces_equipment_or_launch_are_not_refused():
    assert not screen(True, False, False).refused
    assert not screen(False, True, False).refused
    assert not screen(False, False, True).refused
    assert not screen(True, True, True).refused
    assert not screen(False, False, False).refused


def test_visible_text_basis_must_be_transcribed():
    assert grounded_basis("visible_text", "Roma Termini", ["ROMA TERMINI", "Uscita"]) == "visible_text"
    assert grounded_basis("visible_text", "Kherson", ["Uscita"]) == "unverified"
    assert grounded_basis("visible_text", "Kherson city hall", ["A"]) == "unverified"  # 1-letter sign is no proof
    assert grounded_basis("landmark", "Colosseum", []) == "landmark"
    # the name itself must be written in the evidence (live case: a Greek headline about EU airports)
    greek = "Ουρές τριών ωρών στα ευρωπαϊκά αεροδρόμια"
    assert grounded_basis("visible_text", greek, [greek], name="London") == "unverified"
    assert grounded_basis("visible_text", "ROMA TERMINI", ["ROMA TERMINI"], name="Rome") == "visible_text"
    assert (
        grounded_basis("visible_text", "Beyoğlu Belediyesi", ["Beyoğlu Belediyesi"], name="Beyoglu") == "visible_text"
    )
    assert grounded_basis("visible_text", "OLAT", ["OLAT"], name="Türkiye") == "unverified"


def test_schema_has_no_coordinate_fields():
    text = json.dumps(VisionResult.model_json_schema()).lower()
    for word in ("lat", "lon", "coordinat", "mgrs", "distance"):
        assert f'"{word}' not in text, word


def test_external_providers_refuse_images():
    p = AnthropicProvider(ModelConfig("anthropic", "x"), api_key="k")
    with pytest.raises(LLMError, match="local Ollama"):
        p.chat([ChatMessage("user", "where?", images=["AAAA"])])


def test_every_schema_key_is_required():
    """Ollama's constrained decoding skips optional keys (v1 silently lost the transcription)."""
    from app.ai.media_geo import vision_json_schema
    from app.ai.providers import inline_refs

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert set(node.get("required", [])) == set(node["properties"]), node["properties"].keys()
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    schema = inline_refs(vision_json_schema())
    walk(schema)
    assert list(schema["properties"])[0] == "visible_text"


def test_headline_copied_into_visible_text_is_dropped():
    headline = "Ουρές τριών ωρών στα ευρωπαϊκά αεροδρόμια: Το νέο σύστημα ελέγχου συνόρων"
    kept, dropped = drop_headline_echo([headline + " της ΕΕ", "ΑΘΗΝΑ", "Gate 12"], headline)
    assert dropped == 1 and kept == ["ΑΘΗΝΑ", "Gate 12"]
    # short signs stay even when the headline contains them
    kept, dropped = drop_headline_echo(["YHT", "TCDD"], "YHT seferleri TCDD açıkladı")
    assert dropped == 0 and kept == ["YHT", "TCDD"]
    assert drop_headline_echo(["a long caption text"], None) == (["a long caption text"], 0)
