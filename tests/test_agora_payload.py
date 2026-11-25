"""The Agora /join body is built correctly from vendor-neutral specs."""
import pytest

from app.core.ports import UnsupportedProvider
from app.core.specs import AgentSpec, BrainSpec, STTSpec, TTSSpec
from app.providers.platforms.agora import AGENT_UID, CALLER_UID, build_join_body


def spec(stt=None, tts=None):
    return AgentSpec(
        name="t",
        stt=stt or STTSpec(provider="deepgram", language="hi", model="nova-3"),
        tts=tts or TTSSpec(provider="murf", voice="hi-IN-test", locale="hi-IN", api_key="mk",
                           model="FALCON", sample_rate=24000, extra={"base_url": "wss://x"}),
        brain=BrainSpec(url="https://pub/llm/chat/completions", api_key="bk", greeting="hi", failure_message="oops"),
    )


def test_murf_and_managed_deepgram():
    body = build_join_body("ch1", "tok", spec())
    p = body["properties"]
    assert p["channel"] == "ch1" and p["token"] == "tok"
    assert p["agent_rtc_uid"] == str(AGENT_UID) and p["remote_rtc_uids"] == [str(CALLER_UID)]
    assert p["tts"] == {"vendor": "murf", "params": {
        "api_key": "mk", "voiceId": "hi-IN-test", "locale": "hi-IN", "model": "FALCON",
        "sample_rate": 24000, "rate": 0, "pitch": 0, "base_url": "wss://x"}}
    assert p["asr"]["credential_mode"] == "managed"
    assert "api_key" not in p["asr"]["params"]
    assert p["asr"]["params"]["url"] == "wss://api.deepgram.com/v1/listen"  # Agora requires it
    assert p["llm"]["url"] == "https://pub/llm/chat/completions"
    assert p["llm"]["greeting_message"] == "hi"


def test_deepgram_own_key():
    p = build_join_body("c", "t", spec(stt=STTSpec(provider="deepgram", language="hi", model="nova-3",
                                                   api_key="dk")))["properties"]
    assert p["asr"] == {"vendor": "deepgram", "params": {
        "url": "wss://api.deepgram.com/v1/listen", "model": "nova-3", "language": "hi", "api_key": "dk"}}


def test_sarvam_stt():
    p = build_join_body("c", "t", spec(stt=STTSpec(provider="sarvam", language="hi-IN", api_key="sk")))["properties"]
    assert p["asr"] == {"vendor": "sarvam", "params": {"api_key": "sk", "language": "hi-IN"}}


def test_unknown_tts_is_rejected():
    with pytest.raises(UnsupportedProvider):
        build_join_body("c", "t", spec(tts=TTSSpec(provider="nope", voice="v", locale="x")))


def test_sarvam_tts_payload():
    t = TTSSpec(provider="sarvam", voice="ritu", locale="hi-IN", api_key="sk", model="bulbul:v3",
                sample_rate=24000, extra={"pace": 1.1})
    p = build_join_body("c", "t", spec(tts=t))["properties"]
    assert p["tts"] == {"vendor": "sarvam", "params": {
        "api_subscription_key": "sk", "speaker": "ritu", "target_language_code": "hi-IN",
        "model": "bulbul:v3", "speech_sample_rate": 24000, "enable_preprocessing": False, "pace": 1.1}}


def test_sarvam_tts_from_settings():
    from dataclasses import replace
    from app.config import Settings
    from app.providers import registry
    s = replace(Settings(), tts_provider="sarvam", sarvam_api_key="sk", public_base_url="https://x",
                sarvam_tts_pace="")
    tts = registry.build_agent_spec(s).tts
    assert (tts.provider, tts.voice, tts.locale, tts.model, tts.extra) == ("sarvam", "ritu", "hi-IN", "bulbul:v3", {})


def test_old_sarvam_voice_is_refused_before_the_call():
    # 21 Nov: "anushka" (from Agora's docs) made a silent call on bulbul:v3.
    from dataclasses import replace
    import pytest
    from app.config import Settings
    from app.providers.tts import sarvam
    with pytest.raises(RuntimeError, match="doesn't exist on bulbul:v3"):
        sarvam.build(replace(Settings(), sarvam_api_key="sk", sarvam_tts_speaker="anushka"))
