"""Sarvam Bulbul TTS as a vendor-neutral TTSSpec. Uses the same SARVAM_API_KEY
as Sarvam STT, so one Sarvam account covers both the ears and the voice.

Agora's Sarvam page (checked 21 Nov 2026) lists old bulbul:v2 voices
("anushka"...). bulbul:v2 is retired and those voices don't work on v3: Sarvam
rejects every sentence and the call is silent, with no error reaching us. So
the speaker is checked here, before the call starts.
"""
from app.config import Settings
from app.core.specs import TTSSpec

# From Sarvam's own error message for bulbul:v3 (21 Nov 2026).
V3_SPEAKERS = {
    "female": ["ritu", "priya", "neha", "pooja", "simran", "kavya", "ishita", "shreya", "roopa", "tanya",
               "shruti", "suhani", "kavitha", "rupali"],
    "male": ["aditya", "ashutosh", "rahul", "rohan", "amit", "dev", "ratan", "varun", "manan", "sumit",
             "kabir", "aayan", "shubh", "advait", "anand", "tarun", "sunny", "mani", "gokul", "vijay",
             "mohit", "rehan", "soham"],
}


def build(s: Settings) -> TTSSpec:
    if not s.sarvam_api_key:
        raise RuntimeError("SARVAM_API_KEY is not set")
    speaker = s.sarvam_tts_speaker.lower()
    if s.sarvam_tts_model == "bulbul:v3" and speaker not in V3_SPEAKERS["female"] + V3_SPEAKERS["male"]:
        raise RuntimeError(f"SARVAM_TTS_SPEAKER '{speaker}' doesn't exist on bulbul:v3, so the call would be "
                           f"silent. Female voices: {', '.join(V3_SPEAKERS['female'])}")
    extra = {}
    if s.sarvam_tts_pace:
        extra["pace"] = float(s.sarvam_tts_pace)
    return TTSSpec(
        provider="sarvam",
        voice=speaker,
        locale=s.sarvam_tts_language,
        api_key=s.sarvam_api_key,
        model=s.sarvam_tts_model,
        sample_rate=24000,
        extra=extra,
    )
