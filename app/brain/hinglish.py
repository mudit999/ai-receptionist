"""Devanagari -> readable Hinglish, for the console only (the voice stays Devanagari).

    "आपका नाम रोहित बिदोली, समय दस बजकर तीस मिनट।"
 -> "Aapka naam rohit bidoli, samay das bajkar tees minute."

Our own converter, no library: a scholarly transliteration library gave
spellings like "karane ke lie dhanyavAda", and working around it was more code
than just doing it. Steps:

1. Common words with a fixed everyday spelling (डॉक्टर -> doctor, है -> hai).
2. Split each word into syllables (consonant cluster + vowel).
3. Silent "a" (schwa deletion): Hindi drops the written "a" at the end of a
   word and between two vowel sounds: करने is "karne", रोहित is "rohit".
4. Long vowels are written short in open syllables, as people type them:
   चाहेंगे -> "chahenge", but नाम -> "naam".
5. Letters -> Latin with one table below.

Latin text (English words the caller said) is left exactly as it is.
Expect ~90% natural spelling; the console shows the original on hover.
"""
from __future__ import annotations

import re

# Words with a fixed everyday spelling (often English loanwords written in Devanagari).
WORDS = {
    "डॉक्टर": "doctor", "डॉ": "Dr", "कॉल": "call", "रिकॉर्ड": "record", "क्लिनिक": "clinic",
    "मिनट": "minute", "नंबर": "number", "फ़ोन": "phone", "फोन": "phone", "अपॉइंटमेंट": "appointment",
    "बुक": "book", "बुकिंग": "booking", "टाइम": "time", "स्लॉट": "slot", "मोबाइल": "mobile",
    "फीस": "fees", "ट्रांसक्राइब": "transcribe", "इमरजेंसी": "emergency", "नवंबर": "November",
    "दिसंबर": "December", "दिसम्बर": "December", "नवम्बर": "November", "जनवरी": "January",
    "फ़रवरी": "February", "फरवरी": "February", "मार्च": "March", "अप्रैल": "April", "मई": "May",
    "जून": "June", "जुलाई": "July", "अगस्त": "August", "सितंबर": "September", "सितम्बर": "September",
    "अक्टूबर": "October", "अक्तूबर": "October", "तारीख": "tareekh", "है": "hai", "हैं": "hain", "में": "mein", "मैं": "main", "यह": "yeh",
    "वह": "woh", "हम": "hum", "नहीं": "nahi", "लिए": "liye", "लिये": "liye", "किए": "kiye",
    "दिए": "diye", "जी": "ji", "हाँ": "haan", "हां": "haan", "क्यों": "kyon", "कहाँ": "kahan",
    "यहाँ": "yahan", "वहाँ": "wahan", "धन्यवाद": "dhanyavaad", "शुक्रिया": "shukriya",
    "कृपया": "kripya", "ठीक": "theek", "स्टाफ़": "staff", "स्टाफ": "staff",
    # Hindi words the letter rules spell stiffly
    "उपलब्ध": "uplabdh", "दोपहर": "dopahar", "विकल्प": "vikalp", "स्वागत": "swagat",
    "सहायता": "sahayata", "संपर्क": "sampark", "समस्या": "samasya", "विशेषज्ञ": "visheshagya",
    # English words that STT (Sarvam, Hindi mode) and the agent write in Hindi letters.
    # Letter by letter they came out as "janral phijishiyan", "avelebal" (24 Nov call).
    "जनरल": "general", "फिजिशियन": "physician", "फ़िज़िशियन": "physician", "फिज़िशियन": "physician",
    "पीडियाट्रिशियन": "paediatrician", "पेडियाट्रिशियन": "paediatrician", "पेडियाट्रिशन": "paediatrician",
    "स्पेशलिस्ट": "specialist", "डेंटिस्ट": "dentist", "सर्जन": "surgeon", "नर्स": "nurse",
    "अवेलेबल": "available", "अवेलेबल।": "available", "एड्रेस": "address", "लोकेशन": "location",
    "चेकअप": "checkup", "चेक": "check", "रिपोर्ट": "report", "टेस्ट": "test", "ब्लड": "blood",
    "एक्स-रे": "X-ray", "स्कैन": "scan", "दवाई": "dawai", "मेडिसिन": "medicine", "प्रिस्क्रिप्शन": "prescription",
    "हॉस्पिटल": "hospital", "एम्बुलेंस": "ambulance", "फॉलो": "follow", "अप": "up",
    "कैंसल": "cancel", "रीशेड्यूल": "reschedule", "कन्फर्म": "confirm", "चेंज": "change",
    "मॉर्निंग": "morning", "ईवनिंग": "evening", "टुडे": "today", "टुमॉरो": "tomorrow", "नेक्स्ट": "next",
    "वीक": "week", "मंडे": "Monday", "संडे": "Sunday", "सैटरडे": "Saturday",
    "प्लीज़": "please", "प्लीज": "please", "सॉरी": "sorry", "ओके": "ok", "थैंक": "thank", "यू": "you",
    "हैलो": "hello", "हेलो": "hello", "हाय": "hi", "बोन्स": "bones", "बोन": "bone",
    "पेशेंट": "patient", "फैमिली": "family", "फ्री": "free", "पेमेंट": "payment", "कैश": "cash", "यूपीआई": "UPI",
    # English digits as STT writes them (also understood by app/brain/phone.py)
    "वन": "one", "टू": "two", "थ्री": "three", "फोर": "four", "फ़ोर": "four", "फाइव": "five",
    "फ़ाइव": "five", "सिक्स": "six", "सेवन": "seven", "एट": "eight", "नाइन": "nine", "ज़ीरो": "zero", "जीरो": "zero",
}

# --- the letter table ------------------------------------------------------
CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    # with nukta (the dot below), precomposed or as letter + ़
    "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f", "य़": "y",
    "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r",
    "ढ़": "rh", "फ़": "f", "य़": "y",
}
CLUSTERS = {"क्ष": "ksh", "ज्ञ": "gy", "त्र": "tr", "श्र": "shr"}
# Vowel signs (after a consonant) and stand-alone vowels share one table.
VOWELS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ॅ": "e", "ॉ": "o",                       # ॅ ॉ (English sounds: कॉल)
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऍ": "e", "ऑ": "o",
}
FINAL_SHORT = {"aa": "a", "ee": "i", "oo": "u"}       # end of word: आपका -> aapka, सही -> sahi
_VIRAMA, _NUKTA = "्", "़"
_NASALS = "ँं"                               # ँ ं
_VISARGA = "ः"                                    # ः
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_DEVA_WORD = re.compile("[ऀ-ॣ०-ॿ]+")   # not the danda । ॥ (punctuation)
_IS_CONS = re.compile("[क-हक़-य़]")
_IS_MATRA = re.compile("[ा-ौ]")
_IS_VOWEL = re.compile("[ऄ-औॠॡ]")


def _syllables(word: str) -> list[dict]:
    """Split a word into units: consonant cluster (list of letters) + vowel + nasal."""
    units, i = [], 0
    while i < len(word):
        ch = word[i]
        u = {"cons": [], "vowel": None, "nasal": "", "silent": False}
        if _IS_CONS.match(ch):
            while True:
                letter = word[i]; i += 1
                if i < len(word) and word[i] == _NUKTA:
                    letter += _NUKTA; i += 1
                u["cons"].append(letter)
                # virama + another consonant = a cluster (क्य, न्य, स्त)
                if i + 1 < len(word) and word[i] == _VIRAMA and _IS_CONS.match(word[i + 1]):
                    i += 1
                    continue
                break
            if i < len(word) and word[i] == _VIRAMA:
                u["vowel"] = ""; i += 1                 # written with no vowel
            elif i < len(word) and _IS_MATRA.match(word[i]):
                u["vowel"] = word[i]; i += 1
            # else: vowel stays None = the inherent "a"
        elif _IS_VOWEL.match(ch):
            u["vowel"] = ch; i += 1
        else:
            i += 1                                     # a stray sign: skip it
            continue
        while i < len(word) and word[i] in _NASALS + _VISARGA:
            u["nasal"] += word[i]; i += 1
        units.append(u)
    return units


def _inherent(u: dict) -> bool:
    return bool(u["cons"]) and u["vowel"] is None


def _mark_silent_a(units: list[dict]) -> None:
    """Schwa deletion: which inherent "a"s are not pronounced."""
    if len(units) < 2:
        return
    last = units[-1]
    if _inherent(last) and len(last["cons"]) == 1 and not last["nasal"]:
        last["silent"] = True                          # रोहित -> rohit
    i = len(units) - 2
    while i >= 1:
        u, nxt = units[i], units[i + 1]
        # V C(a) C V -> V C C V, but not before a cluster (नमस्ते stays namaste)
        if (_inherent(u) and len(u["cons"]) == 1 and not u["nasal"]
                and not units[i - 1]["silent"] and not nxt["silent"]
                and len(nxt["cons"]) == 1):
            u["silent"] = True                         # करने -> karne
            i -= 2                                     # never two in a row
            continue
        i -= 1


def _spell_cluster(cons: list[str]) -> str:
    key = _VIRAMA.join(cons)
    if key in CLUSTERS:
        return CLUSTERS[key]
    return "".join(CONSONANTS.get(c, "") for c in cons)


def _spell_word(word: str) -> str:
    units = _syllables(word)
    _mark_silent_a(units)
    out = []
    for i, u in enumerate(units):
        last = i == len(units) - 1
        vowel = "a" if _inherent(u) else VOWELS.get(u["vowel"] or "", "")
        if u["silent"]:
            vowel = ""
        nasal = u["nasal"].replace(_VISARGA, "")
        if vowel in FINAL_SHORT and not nasal:
            if last:
                vowel = FINAL_SHORT[vowel]             # आपका -> aapka
            elif u["cons"] and not units[i + 1]["silent"]:
                vowel = FINAL_SHORT[vowel]             # open syllable: चाहेंगे -> chahenge
        if nasal:
            vowel = "ein" if (vowel == "e" and last) else vowel + "n"     # में -> mein, करें -> karein
        out.append(_spell_cluster(u["cons"]) + vowel + ("h" if _VISARGA in u["nasal"] else ""))
    w = "".join(out)
    return re.sub(r"ie$", "iye", w)                    # बताइए -> bataiye, कीजिए -> kijiye


def _convert(m: re.Match) -> str:
    word = m.group()
    if word in WORDS:
        return WORDS[word]
    return _spell_word(word)


def to_hinglish(text: str) -> str:
    """Convert every Devanagari word to Hinglish; leave everything else as it is."""
    out = _DEVA_WORD.sub(_convert, text.translate(_DEVA_DIGITS))
    out = out.replace("।", ".").replace("॥", ".")
    # Capitalise the first letter of each sentence ("Dr." is not a sentence end).
    out = re.sub(r"(^|(?<!Dr)[.?!]\s*)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)
    # The clinic's doctors' names: "Dr. Anil sharma" / "doctor anil sharma" -> "Anil Sharma".
    return _NAMES.sub(lambda m: m.group().capitalize(), out)


def _doctor_name_words() -> set[str]:
    from app.brain.clinic import DOCTORS
    return {w.lower() for d in DOCTORS.values() for w in d["name"].replace("Dr.", "").split()}


_NAMES = re.compile(r"\b(" + "|".join(sorted(_doctor_name_words(), key=len, reverse=True)) + r")\b")
