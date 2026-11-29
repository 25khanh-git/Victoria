import pytest
from pydantic import ValidationError

from app.classifier import validate

GOOD = {
    "category": "maintenance", "urgency": "high", "room": "302",
    "summary": "Điều hòa ồn", "language": "en", "confidence": 0.9, "draft_reply": "Sorry...",
}


def test_valid_analysis():
    a = validate(GOOD)
    assert a.category == "maintenance" and a.room == "302"


def test_unknown_category_rejected():
    with pytest.raises(ValidationError):
        validate({**GOOD, "category": "done"})


def test_urgency_must_be_known():
    with pytest.raises(ValidationError):
        validate({**GOOD, "urgency": "low"})


def test_confidence_range():
    with pytest.raises(ValidationError):
        validate({**GOOD, "confidence": 1.5})


def test_empty_room_becomes_none():
    assert validate({**GOOD, "room": ""}).room is None
    assert validate({**GOOD, "room": "null"}).room is None


def test_form_room_overrides_model_room():
    assert validate({**GOOD, "room": "999"}, room_hint="302").room == "302"


def test_blank_reply_rejected():
    with pytest.raises(ValidationError):
        validate({**GOOD, "draft_reply": "   "})


def test_missing_field_rejected():
    data = dict(GOOD)
    del data["summary"]
    with pytest.raises(ValidationError):
        validate(data)
