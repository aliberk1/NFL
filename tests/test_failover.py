"""Tests for Evren AI -> NVIDIA NIM automatic failover, per-provider limits, and secret masking."""
import json

import httpx
import pytest

from app import assistant, limits


class _FakeResponse:
    def __init__(self, status_code, body, headers=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {"content-type": "application/json"}
        self.text = json.dumps(body) if isinstance(body, dict) else str(body)

    @property
    def is_error(self):
        return self.status_code >= 400

    def json(self):
        return self._body


def _clear_llm_env(monkeypatch):
    for name in [
        "NFL_LLM_API_KEY", "NFL_LLM_MODEL", "NFL_LLM_BASE_URL",
        "NFL_EVREN_API_KEY", "NFL_EVREN_MODEL", "NFL_EVREN_BASE_URL",
        "NFL_EVREN_RPM_LIMIT", "NFL_EVREN_DAILY_TOKEN_LIMIT",
        "NFL_NVIDIA_API_KEY", "NFL_NVIDIA_MODEL", "NFL_NVIDIA_BASE_URL",
        "NFL_NVIDIA_RPM_LIMIT", "NFL_NVIDIA_DAILY_TOKEN_LIMIT",
        "NFL_LLM_FALLBACK_API_KEY", "NFL_LLM_FALLBACK_MODEL", "NFL_LLM_FALLBACK_BASE_URL",
    ]:
        monkeypatch.delenv(name, raising=False)


def test_configured_providers_orders_evren_first_then_nvidia(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("NFL_EVREN_API_KEY", "evren_llm_test_secret")
    monkeypatch.setenv("NFL_NVIDIA_API_KEY", "nvapi-test_secret")

    providers = assistant.configured_providers()
    assert [p["name"] for p in providers] == ["evren", "nvidia"]
    assert providers[0]["base_url"] == "https://evren-llmapi.ssyz.org.tr/v1"
    assert providers[0]["model"] == "glm-5.3"
    assert providers[0]["rpm_limit"] == 10
    assert providers[1]["base_url"] == "https://integrate.api.nvidia.com/v1"
    assert providers[1]["rpm_limit"] == 35
    assert assistant.provider_configured() is True


def test_evren_429_fails_over_automatically_to_nvidia_and_sets_cooldown(monkeypatch, tmp_path):
    _clear_llm_env(monkeypatch)
    monkeypatch.setattr(limits, "STATE_DIR", tmp_path)
    monkeypatch.setenv("NFL_EVREN_API_KEY", "evren_llm_secret123")
    monkeypatch.setenv("NFL_NVIDIA_API_KEY", "nvapi-secret456")
    monkeypatch.setitem(
        assistant.FUNCTIONS,
        "dataset_summary",
        lambda: {"sources": ["players"], "data": {"players": 510}},
    )

    calls_seen = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            calls_seen.append(url)
            if "evren" in url:
                return _FakeResponse(
                    429,
                    {"error": {"message": "Rate limit exceeded for evren_llm_secret123"}},
                    headers={"retry-after": "120"},
                )
            # NVIDIA NIM responds: first round calls tool, second round answers.
            if json.get("tool_choice") == "required":
                return _FakeResponse(200, {
                    "choices": [{"message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "dataset_summary", "arguments": "{}"},
                        }],
                    }}],
                    "usage": {"total_tokens": 120},
                })
            return _FakeResponse(200, {
                "choices": [{"message": {"role": "assistant", "content": "Veri setinde 510 oyuncu var."}}],
                "usage": {"total_tokens": 80},
            })

    monkeypatch.setattr(httpx, "Client", FakeClient)

    result = assistant.answer("Kaç oyuncu var?", client_id="test")
    assert result["provider"] == "NVIDIA NIM"
    assert "510" in result["answer"]
    assert "failover_note" in result
    assert any("evren" in u for u in calls_seen)
    assert any("nvidia" in u for u in calls_seen)

    # Second call should skip Evren immediately while it is in cooldown.
    calls_seen.clear()
    result2 = assistant.answer("Tekrar kaç oyuncu var?", client_id="test")
    assert result2["provider"] == "NVIDIA NIM"
    assert all("nvidia" in u for u in calls_seen)


def test_evren_local_daily_token_limit_triggers_immediate_nvidia_failover(monkeypatch, tmp_path):
    _clear_llm_env(monkeypatch)
    monkeypatch.setattr(limits, "STATE_DIR", tmp_path)
    monkeypatch.setenv("NFL_EVREN_API_KEY", "evren_llm_secret")
    monkeypatch.setenv("NFL_EVREN_DAILY_TOKEN_LIMIT", "100")
    monkeypatch.setenv("NFL_NVIDIA_API_KEY", "nvapi-secret")
    limits.record_provider_call("evren", tokens=150)

    ok, reason, _ = limits.provider_available("evren", 10, 100)
    assert ok is False
    assert "token" in reason.lower()

    ok_nv, _, _ = limits.provider_available("nvidia", 35, 500_000)
    assert ok_nv is True


def test_secret_redaction_masks_evren_and_nvidia_keys():
    resp = _FakeResponse(401, {"error": {"message": "Bad key nvapi-abc123XYZ and evren_llm_xyz987"}})
    with pytest.raises(ValueError) as exc:
        assistant.check_response(resp, "other")
    msg = str(exc.value)
    assert "nvapi-" not in msg
    assert "evren_llm_" not in msg
    assert "[GİZLİ]" in msg
