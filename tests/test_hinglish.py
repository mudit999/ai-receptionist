"""Devanagari -> Hinglish for the console. Real lines from test calls on 20 Nov."""
import pytest

from app.brain.hinglish import to_hinglish
from app.brain.router import _for_screen


@pytest.mark.parametrize("deva, hinglish", [
    ("नमस्ते, शर्मा क्लिनिक में कॉल करने के लिए धन्यवाद। यह कॉल रिकॉर्ड हो सकती है।",
     "Namaste, Sharma clinic mein call karne ke liye dhanyavaad. Yeh call record ho sakti hai."),
    ("आपका नाम रोहित बिदोली, समय दस बजकर तीस मिनट। क्या यह सही है?",
     "Aapka naam rohit bidoli, samay das bajkar tees minute. Kya yeh sahi hai?"),
    ("किस डॉक्टर से मिलना चाहेंगे?", "Kis doctor se milna chahenge?"),
    ("कृपया तुरंत एक सौ आठ, यानी 108, पर कॉल कीजिए।", "Kripya turant ek sau aath, yani 108, par call kijiye."),
])
def test_real_lines(deva, hinglish):
    assert to_hinglish(deva) == hinglish


@pytest.mark.parametrize("word, expected", [
    ("करने", "karne"), ("रोहित", "rohit"), ("बजकर", "bajkar"), ("नमस्ते", "namaste"),   # silent "a"
    ("चाहेंगे", "chahenge"), ("नाम", "naam"), ("आपका", "aapka"), ("बारह", "barah"),     # long vowels
    ("हज़ार", "hazaar"), ("छब्बीस", "chhabbees"), ("सड़क", "sarak"), ("ज़रूर", "zaroor"),   # nukta, छ
    ("क्षमा", "kshama"), ("ज्ञान", "gyaan"), ("बताइए", "bataiye"), ("करें", "karein"),
])
def test_words(word, expected):
    assert to_hinglish(word).lower() == expected


def test_english_and_digits_untouched():
    assert to_hinglish("मुझे doctor को दिखाना है, Timing 11 AM") == "Mujhe doctor ko dikhana hai, Timing 11 AM"
    assert to_hinglish("९८७६५") == "98765"


def test_screen_text_has_digits_and_hinglish():
    assert _for_screen("फ़ोन नंबर एक, दो, तीन, एक, दो, तीन, एक, दो, तीन, चार। सही है?") == \
        "Phone number 12312 31234. Sahi hai?"


@pytest.mark.parametrize("deva, hinglish", [
    # 24 Nov call (call-862277c16b48): English words in Hindi letters were spelled letter by letter
    # ("janral phijishiyan", "avelebal", "uplabdha") and names were lowercase ("Anil sharma").
    ("हमारे क्लिनिक में डॉ. अनिल शर्मा (जनरल फिजिशियन) और डॉ. प्रिया मेहता (बच्चों की डॉक्टर) उपलब्ध हैं।",
     "Hamare clinic mein Dr. Anil Sharma (general physician) aur Dr. Priya Mehta (bachchon ki doctor) uplabdh hain."),
    ("और कौन से डॉक्टर अवेलेबल हैं?", "Aur kaun se doctor available hain?"),
    ("मुझे डॉक्टर अनिल शर्मा जी का एड्रेस चाहिए।", "Mujhe doctor Anil Sharma ji ka address chahiye."),
    ("मुझे डॉक्टर को दिखाना है।", "Mujhe doctor ko dikhana hai."),
    ("दोपहर में कोई विकल्प? आपका स्वागत है", "Dopahar mein koi vikalp? Aapka swagat hai"),
])
def test_english_loanwords_and_names(deva, hinglish):
    assert to_hinglish(deva) == hinglish
