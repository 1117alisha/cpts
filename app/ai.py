"""
Optional AI assistance — pluggable, off by default, costs nothing unless a user
deliberately turns it on.

Provider is chosen by the AI_PROVIDER env var:
  * "none"      (default) -> AI is disabled. The app works fully; the AI UI is
                hidden. Nothing is ever called. This is what ships in the repo.
  * "anthropic" -> calls the Anthropic API with the user's OWN ANTHROPIC_API_KEY
                (free starter credits cover the tiny drafting calls). No key in
                the repo; each user supplies their own.
  * "ollama"    -> calls a locally-running Ollama model. Fully free, fully local,
                no key, no external calls.

The only function that touches the network is `_llm_complete`; everything else
(prompt building, JSON parsing, catalogue matching) is pure and unit-tested with
that call mocked, so the test suite needs no key and no model.
"""

import os
import json
import urllib.request
import urllib.error


def provider():
    return os.environ.get("AI_PROVIDER", "none").lower()


def is_enabled():
    """True only if a usable backend is configured."""
    p = provider()
    if p == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    if p == "ollama":
        return True
    return False


class AIError(Exception):
    pass


# --- the single network boundary (mocked in tests) -------------------------

def _llm_complete(system, user):
    """Send a system+user prompt to the configured backend and return raw text."""
    p = provider()
    if p == "anthropic":
        return _call_anthropic(system, user)
    if p == "ollama":
        return _call_ollama(system, user)
    raise AIError("AI is not configured.")


def _http_post_json(url, payload, headers, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _call_anthropic(system, user):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise AIError("ANTHROPIC_API_KEY is not set.")
    model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5")
    body = {
        "model": model,
        "max_tokens": 1024,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    headers = {
        "content-type": "application/json",
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
    }
    try:
        result = _http_post_json("https://api.anthropic.com/v1/messages", body, headers)
    except urllib.error.HTTPError as e:
        raise AIError(f"Anthropic API error {e.code}.")
    except urllib.error.URLError as e:
        raise AIError(f"Could not reach the Anthropic API: {e.reason}.")
    # content is a list of blocks; concatenate any text blocks.
    parts = [b.get("text", "") for b in result.get("content", []) if b.get("type") == "text"]
    return "".join(parts)


def _call_ollama(system, user):
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    model = os.environ.get("OLLAMA_MODEL", "llama3.1")
    body = {
        "model": model,
        "system": system,
        "prompt": user,
        "stream": False,
        "format": "json",
    }
    try:
        result = _http_post_json(f"{host}/api/generate", body, {"content-type": "application/json"})
    except urllib.error.HTTPError as e:
        raise AIError(f"Ollama error {e.code}.")
    except urllib.error.URLError as e:
        raise AIError(f"Could not reach Ollama at {host}: {e.reason}.")
    return result.get("response", "")


# --- drafting (pure logic, unit-tested) ------------------------------------

SYSTEM_PROMPT = (
    "You convert a construction site engineer's free-text material request into "
    "structured line items, choosing only from a provided material catalogue. "
    "Respond with ONLY a JSON object, no prose, of the form: "
    '{"lines": [{"material_id": <int from catalogue>, "quantity": <number>, '
    '"spec_reference": <string or null>}]}. '
    "Use only material_id values that appear in the catalogue. If nothing in the "
    "description matches the catalogue, return an empty lines array."
)


def _build_user_prompt(description, catalogue):
    lines = ["Material catalogue (id: description [unit], category):"]
    for m in catalogue:
        lines.append(f'  {m["MaterialID"]}: {m["material_desc"]} '
                     f'[{m["unitOfMeasure"]}], {m.get("Category", "")}')
    lines.append("")
    lines.append(f"Request description: {description}")
    return "\n".join(lines)


def _parse_lines(raw, catalogue):
    """Parse the model's JSON output and keep only lines that map to the catalogue."""
    valid_ids = {m["MaterialID"]: m for m in catalogue}
    raw = (raw or "").strip()
    if not raw:
        return []
    # Be tolerant of stray text around the JSON.
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end != -1:
        raw = raw[start:end + 1]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise AIError("The AI response was not valid JSON.")

    out = []
    for item in data.get("lines", []):
        try:
            mid = int(item.get("material_id"))
        except (TypeError, ValueError):
            continue
        if mid not in valid_ids:
            continue
        try:
            qty = float(item.get("quantity"))
        except (TypeError, ValueError):
            qty = None
        m = valid_ids[mid]
        out.append({
            "material_id": mid,
            "material_desc": m["material_desc"],
            "unit": m["unitOfMeasure"],
            "quantity": qty if (qty and qty > 0) else "",
            "spec_reference": (item.get("spec_reference") or "")[:100],
        })
    return out


def draft_request_lines(description, catalogue):
    """
    Turn a free-text description into structured request lines drawn from the
    catalogue. Returns a list of line dicts (possibly empty). Raises AIError on
    a backend/parse problem.
    """
    if not (description or "").strip():
        return []
    if not is_enabled():
        raise AIError("AI drafting is not configured.")
    raw = _llm_complete(SYSTEM_PROMPT, _build_user_prompt(description, catalogue))
    return _parse_lines(raw, catalogue)
