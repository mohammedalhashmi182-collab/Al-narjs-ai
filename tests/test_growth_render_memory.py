"""Film encode must stay inside the 512Mi web instance."""
from __future__ import annotations

import inspect
from collections import Counter
from datetime import date

from src.services.narjis_os import growth_content as content


def test_render_avoids_the_fps_filter_that_oom_killed_ffmpeg():
    source = inspect.getsource(content.render)
    command = source.split("subprocess.run", 1)[1]
    assert '"-vf"' not in command and "'-vf'" not in command
    assert '"-r"' in command
    assert "ultrafast" in command
    assert "stillimage" in command
    assert "fps=25" not in command


def test_render_produces_a_small_mp4_clip():
    post = content.plan(date(2026, 12, 24), "tiktok", Counter(), 7)
    clip = content.render(post["frames"])
    assert clip[4:8] == b"ftyp" or clip[:3] == b"\x00\x00\x00" or b"ftyp" in clip[:32]
    assert 1_000 < len(clip) < 2_000_000
