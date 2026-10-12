import json

import httpx

from grader.llm import CompatibleProvider
from grader.pipeline import Probe


def test_configured_model_candidates_schema_fallback_and_cache(course, tmp_path, monkeypatch):
    store = course[0]
    env = tmp_path / "private.env"
    env.write_text(
        "BASE_URL=https://provider.invalid/v1\nAPI_KEY=SECRET_NEVER_RECORD\nMODEL_NAME=unavailable,working\n"
    )
    for key in ("BASE_URL", "API_KEY", "MODEL_NAME"):
        monkeypatch.delenv(key, raising=False)
    calls = []

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, headers, json):
            calls.append(json)
            request = httpx.Request("POST", url)
            if len(calls) == 1:
                return httpx.Response(
                    503, json={"error": {"code": "model_not_found"}}, request=request
                )
            if len(calls) == 2:
                return httpx.Response(
                    400, json={"error": {"code": "unsupported_format"}}, request=request
                )
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"ok": true}'}}],
                    "usage": {"total_tokens": 10},
                },
                request=request,
            )

    monkeypatch.setattr(httpx, "Client", Client)
    p = CompatibleProvider(store, env)
    assert p.complete("probe", "JSON", {"input": "G001"}, Probe).ok
    assert [call["model"] for call in calls] == ["unavailable", "working", "working"]
    assert calls[-1]["response_format"]["type"] == "json_object"
    assert p.complete("probe", "JSON", {"input": "G001"}, Probe).ok
    assert len(calls) == 3
    assert "SECRET_NEVER_RECORD" not in json.dumps(store.list("llm_call"))


def test_schema_validation_repair_is_recorded(course, tmp_path, monkeypatch):
    store = course[0]
    env = tmp_path / "private.env"
    env.write_text("BASE_URL=https://provider.invalid/v1\nAPI_KEY=SECRET\nMODEL_NAME=working\n")
    for key in ("BASE_URL", "API_KEY", "MODEL_NAME"):
        monkeypatch.delenv(key, raising=False)
    calls = []

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, headers, json):
            calls.append(json)
            content = '{"unknown": 1}' if len(calls) == 1 else '{"ok": true}'
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": content}}]},
                request=httpx.Request("POST", url),
            )

    monkeypatch.setattr(httpx, "Client", Client)
    monkeypatch.setattr("grader.llm.time.sleep", lambda *_: None)
    assert CompatibleProvider(store, env).complete("probe", "JSON", {}, Probe).ok
    recorded = store.list("llm_call")
    assert recorded[0]["data"]["error"] == "schema_validation"
    assert recorded[0]["data"]["repair_format"] == "json_object"
    assert calls[1]["response_format"]["type"] == "json_object"
    assert any("重新输出完整 JSON" in m["content"] for m in calls[1]["messages"])
    assert recorded[1]["data"]["valid"]
