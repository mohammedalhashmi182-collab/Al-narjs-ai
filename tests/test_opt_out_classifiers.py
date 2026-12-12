"""Opt-out wording must classify as opt-out in both reply classifiers.

The WhatsApp outreach templates tell recipients «للايقاف ردّوا بكلمة: إيقاف»,
so a bare «إيقاف» (and its common variants) has to stop contact, while lookalike
phrases such as «إلغاء الطلب» (cancel the order) or «موقف السيارات» (the car
park) must not.
"""

from __future__ import annotations

import pytest

from src.services.funnel_replies import classify_reply
from src.services.intent_classify import classify_intent

OPT_OUT_TEXTS = [
    "إيقاف",
    "ايقاف",
    "إيقاف.",
    "لو سمحت إيقاف",
    "وقف",
    "إلغاء",
    "الغاء",
    "لا تراسلني",
    "STOP",
    "stop",
    "please stop",
    "unsubscribe",
    "إلغاء الاشتراك",
    "وقف الرسائل",
]

NOT_OPT_OUT_TEXTS = [
    "موقف السيارات وين؟",
    "إلغاء الطلب من فضلك",
    "وقفنا عند بابكم",
    "مهتم، كم السعر؟",
]


@pytest.mark.parametrize("text", OPT_OUT_TEXTS)
def test_intent_classifier_opt_out(text):
    assert classify_intent(text)[0] == "OPT_OUT"


@pytest.mark.parametrize("text", OPT_OUT_TEXTS)
def test_funnel_classifier_opt_out(text):
    assert classify_reply(text) == "opt_out"


@pytest.mark.parametrize("text", NOT_OPT_OUT_TEXTS)
def test_intent_classifier_not_opt_out(text):
    assert classify_intent(text)[0] != "OPT_OUT"


@pytest.mark.parametrize("text", NOT_OPT_OUT_TEXTS)
def test_funnel_classifier_not_opt_out(text):
    assert classify_reply(text) != "opt_out"
