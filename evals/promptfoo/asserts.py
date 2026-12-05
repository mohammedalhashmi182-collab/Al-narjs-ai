"""promptfoo assertion: the team's own critic must find nothing wrong with the text."""
import os
import sys

os.environ.setdefault("SECRET_KEY", "offline-eval-placeholder-not-a-real-key-0123456789")
os.environ.setdefault("OWNER_PASSWORD", "offline-eval-placeholder")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.services.narjis_os import critic  # noqa: E402


def get_assert(output, context):
    issues = critic.review("outreach", output)
    return {"pass": not issues, "score": 0 if issues else 1, "reason": "critic: " + (", ".join(issues) or "clean")}
