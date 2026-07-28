"""
Tests for the optional AI request-drafting feature. The network boundary
(ai._llm_complete) is mocked, so these run with no API key and no model — the
suite never makes an external call or incurs any cost.
"""

import json

import ai
from helpers import login

CATALOGUE = [
    {"MaterialID": 10, "material_desc": "Cement OPC", "unitOfMeasure": "bag", "Category": "Cement"},
    {"MaterialID": 11, "material_desc": "Steel Rebar T16", "unitOfMeasure": "kg", "Category": "Steel"},
]


# --- pure parsing logic ---------------------------------------------------

def test_parse_lines_keeps_only_catalogue_ids():
    raw = json.dumps({"lines": [
        {"material_id": 11, "quantity": 40, "spec_reference": "BS 4449"},
        {"material_id": 999, "quantity": 5, "spec_reference": None},   # not in catalogue
    ]})
    lines = ai._parse_lines(raw, CATALOGUE)
    assert len(lines) == 1
    assert lines[0]["material_id"] == 11
    assert lines[0]["unit"] == "kg"


def test_parse_lines_tolerates_surrounding_text():
    raw = 'Here you go:\n{"lines": [{"material_id": 10, "quantity": 200}]}\nThanks!'
    lines = ai._parse_lines(raw, CATALOGUE)
    assert len(lines) == 1 and lines[0]["material_id"] == 10


def test_parse_lines_rejects_bad_json():
    import pytest
    with pytest.raises(ai.AIError):
        ai._parse_lines("not json at all", CATALOGUE)


def test_parse_lines_empty_is_empty():
    assert ai._parse_lines(json.dumps({"lines": []}), CATALOGUE) == []


# --- provider gating ------------------------------------------------------

def test_is_enabled_defaults_off(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    assert ai.is_enabled() is False


def test_anthropic_needs_a_key(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert ai.is_enabled() is False
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert ai.is_enabled() is True


def test_ollama_enabled_without_key(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    assert ai.is_enabled() is True


# --- drafting with mocked LLM ---------------------------------------------

def test_draft_request_lines_with_mocked_llm(monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    monkeypatch.setattr(ai, "_llm_complete",
                        lambda s, u: json.dumps({"lines": [{"material_id": 10, "quantity": 200}]}))
    lines = ai.draft_request_lines("need 200 bags of cement", CATALOGUE)
    assert lines == [{"material_id": 10, "material_desc": "Cement OPC", "unit": "bag",
                      "quantity": 200.0, "spec_reference": ""}]


def test_draft_raises_when_disabled(monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: False)
    import pytest
    with pytest.raises(ai.AIError):
        ai.draft_request_lines("anything", CATALOGUE)


# --- route wiring ---------------------------------------------------------

def test_ai_draft_route_disabled_returns_503(client):
    # Default provider is "none", so the feature is off.
    login(client, "site.engineer@cpts.ae")
    resp = client.post("/requests/ai-draft", json={"description": "cement"})
    assert resp.status_code == 503


def test_ai_draft_route_requires_login(client):
    resp = client.post("/requests/ai-draft", json={"description": "cement"},
                       follow_redirects=False)
    assert resp.status_code == 302


def test_ai_draft_route_returns_lines_when_enabled(client, monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    monkeypatch.setattr(ai, "draft_request_lines",
                        lambda desc, cat: [{"material_id": 1, "material_desc": "X",
                                            "unit": "kg", "quantity": 5, "spec_reference": ""}])
    login(client, "site.engineer@cpts.ae")
    resp = client.post("/requests/ai-draft", json={"description": "5kg of X"})
    assert resp.status_code == 200
    assert resp.get_json()["lines"][0]["material_id"] == 1


def test_ai_draft_route_empty_description(client, monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    login(client, "site.engineer@cpts.ae")
    resp = client.post("/requests/ai-draft", json={"description": "   "})
    assert resp.status_code == 400
