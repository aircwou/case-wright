from backend.ai_services import free_limits, provider_store


def cfg(pid, model, kind="gemini"):
    return provider_store.ProviderConfig(id=pid, name=pid, kind=kind, base_url="", model=model, api_key="k")


def test_equal_models_take_turns_and_stop_at_the_minute_limit(client):
    a, b, lite = cfg("a", "gemini-3.8-flash"), cfg("b", "gemini-3.6-flash"), cfg("c", "gemini-3.1-flash-lite")
    assert free_limits.rotate([a, b, lite]) == [a, b, lite]
    assert free_limits.reserve(a, 100) is None
    assert free_limits.rotate([a, b, lite]) == [b, a, lite]  # a better model is never passed over for a lesser one
    for _ in range(4):
        assert free_limits.reserve(a, 100) is None
    assert 0 < free_limits.reserve(a, 100) <= 60
    assert free_limits.reserve(b, 100) is None  # each model has its own count
    g = cfg("g", "openai/gpt-oss-20b", "groq")
    assert free_limits.reserve(g, 7000) is None
    assert free_limits.reserve(g, 2000)  # over 8,000 tokens a minute
    assert free_limits.reserve(cfg("x", "some-paid-model"), 10**9) is None
