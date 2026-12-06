"""Offline prompt tuning with DSPy for the opening line of a Freelancer bid (run by a person or CI, never by the web app).

It only uses a model key that already exists (GEMINI_API_KEY); with no key it exits. The metric is our own critic plus
"mentions the client's need", so a tuned prompt can never learn to invent prices or offers. Output: evals/tuned_prompt.json
for a human to review before anything is copied into the code.
Run: pip install -r requirements-offline.txt && GEMINI_API_KEY=... python evals/dspy_tune.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

TRAIN = [  # real brief shapes only; add real briefs (title -> need) as the team collects them
    ("Chatbot for customer support", "answer FAQs and capture leads"),
    ("WhatsApp reply bot", "reply to customers on WhatsApp"),
    ("AI assistant for bookings", "handle booking questions and hand off to a person"),
]


def metric(example, pred, trace=None) -> float:
    from src.services.narjis_os import critic

    line = (pred.opening or "").strip()
    return float(bool(line) and not critic.review("outreach", line) and any(w in line.lower() for w in example.need.lower().split()[:3]))


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("no GEMINI_API_KEY: nothing to tune")
    import dspy

    dspy.configure(lm=dspy.LM("gemini/gemini-2.0-flash", api_key=os.environ["GEMINI_API_KEY"]))
    program = dspy.Predict("title, need -> opening")
    train = [dspy.Example(title=t, need=n).with_inputs("title", "need") for t, n in TRAIN]
    tuned = dspy.BootstrapFewShot(metric=metric, max_bootstrapped_demos=2).compile(program, trainset=train)
    tuned.save(os.path.join(os.path.dirname(__file__), "tuned_prompt.json"))
    print(json.dumps({"saved": "evals/tuned_prompt.json", "demos": len(tuned.demos)}))


if __name__ == "__main__":
    main()
