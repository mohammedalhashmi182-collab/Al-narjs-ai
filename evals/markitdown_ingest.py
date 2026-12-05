"""Offline helper: turn a client's file (docx, pdf, pptx, xlsx, html) into Markdown the agents can read.

Not part of the web process (markitdown is installed only in the offline/CI environment: see requirements-offline.txt).
Usage: python evals/markitdown_ingest.py client-brief.pdf > brief.md
"""
import sys


def to_markdown(path: str) -> str:
    from markitdown import MarkItDown  # optional, offline only

    return MarkItDown(enable_plugins=False).convert(path).text_content


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: markitdown_ingest.py <file>")
    sys.stdout.write(to_markdown(sys.argv[1]))
