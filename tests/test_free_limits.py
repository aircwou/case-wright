from backend import admin_cli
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


def test_keys_file_adds_each_key_once(client, tmp_path, capsys):
    keys = tmp_path / "keys.txt"
    keys.write_text("# mine\nAIzaFirstKey0000000001\nGROQ=gsk_firstKey000000001\nAIzaFirstKey0000000001\n")
    run = ["setup-free-models", "--keys-file", str(keys)]
    assert admin_cli.main(run) == 0 and "Skipped 1 repeated" in capsys.readouterr().out
    assert len(provider_store.list_providers()) == 8
    assert admin_cli.main(run) == 0 and len(provider_store.list_providers()) == 8
    keys.write_text("AIzaSecondKey000000002\n")
    assert admin_cli.main(run) == 0 and len(provider_store.list_providers()) == 14
    assert len(provider_store.chain("writing")) == 12  # both Google keys share the writing
    keys.write_text("not-a-known-key-000000\n")
    assert admin_cli.main(run) == 1
