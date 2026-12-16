"""Spacing calls, resting a limited provider, and short retries for waiting users."""
import pytest

from backend.ai_services import llm, pacing, provider_store


def cfg(pid="p", model="m:free", key="k"):
    return provider_store.ProviderConfig(id=pid, name=pid, kind="openrouter", base_url="https://example.com",
                                         model=model, api_key=key)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """A fake clock: sleeping moves it forward."""
    now, slept = [1000.0], []

    def sleep(s):
        slept.append(round(s, 1))
        now[0] += s

    monkeypatch.delenv("CASEWRIGHT_AI_MIN_GAP", raising=False)
    monkeypatch.setattr(pacing.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(pacing.time, "sleep", sleep)
    pacing._next_free.clear()
    pacing._resting_until.clear()
    return slept


def test_free_models_are_spaced_and_paid_ones_are_not(clock):
    for model in ("m:free", "paid"):
        pacing.wait_turn(cfg(model=model))
        pacing.finished(cfg(model=model), limited=False)
        pacing.wait_turn(cfg(model=model))
    assert clock == [pacing.FREE_MODEL_GAP]


def test_gap_can_be_set(clock, monkeypatch):
    monkeypatch.setenv("CASEWRIGHT_AI_MIN_GAP", "0")
    assert pacing.gap(cfg()) == 0
    monkeypatch.setenv("CASEWRIGHT_AI_MIN_GAP", "2.5")
    assert pacing.gap(cfg(model="paid")) == 2.5


def test_limited_provider_goes_last_until_rested_or_key_changed(clock):
    a, b = cfg("a"), cfg("b")
    pacing.finished(a, limited=True, retry_after=40)
    assert pacing.rested_first([a, b]) == [b, a]
    assert pacing.rested_first([a]) == [a]  # still tried when it is the only one
    changed = cfg("a", key="new")
    assert pacing.rested_first([changed, b]) == [changed, b]
    pacing.time.sleep(41)
    assert pacing.rested_first([a, b]) == [a, b]


def test_a_rejected_key_or_a_named_wait_blocks_calls(clock):
    pacing.finished(cfg("a"), limited=False, bad_key=True)
    assert pacing.blocked_for(cfg("b", model="other"))[0] == "auth"  # every model on that key
    assert not pacing.blocked_for(cfg("a", key="new"))
    pacing.finished(cfg("c", key="paid"), limited=True, retry_after=40)
    assert pacing.blocked_for(cfg("c", key="paid")) == ("rate_limit", 40)
    pacing.time.sleep(pacing.BAD_KEY_PAUSE)
    assert not pacing.blocked_for(cfg("b")) and not pacing.blocked_for(cfg("c", key="paid"))


def test_patiently_retries_short_limits_only(clock):
    replies = [llm.AIError("busy", "rate_limit", 5), "ok"]

    def call():
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    assert llm.patiently(call) == "ok" and clock == [6]
    for error in (llm.AIError("daily", "rate_limit", 3600), llm.AIError("bad key", "auth")):
        replies[:] = [error]
        with pytest.raises(llm.AIError):
            llm.patiently(call)
    assert clock == [6]


def test_entries_sharing_a_key_are_spaced_together(clock):
    pacing.wait_turn(cfg("a", model="one:free"))
    pacing.wait_turn(cfg("b", model="two:free"))
    assert clock == [pacing.FREE_MODEL_GAP]
    pacing.wait_turn(cfg("c", key="another"))
    assert clock == [pacing.FREE_MODEL_GAP]
