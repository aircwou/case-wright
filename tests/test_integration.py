"""Behaviour that spans more than one developer's area."""
from backend import ai, config, provider_store


def test_screening_only_provider_does_not_count_for_writing(monkeypatch):
    provider_store.create_provider({"kind": "groq", "api_key": "k" * 20, "model_writing": "m",
                                    "model_screening": "m", "writing_priority": 0, "screening_priority": 0})
    assert not provider_store.has_usable("writing")
    monkeypatch.setattr(config, "has_ai_credentials", lambda: True)
    assert [p.kind for p in ai._chain("writing")] == ["anthropic"]
    assert [p.kind for p in ai._chain("screening")] == ["groq"]
