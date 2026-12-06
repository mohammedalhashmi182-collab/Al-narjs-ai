"""Al-Narjis OS: the owner's agent team as one in-process pipeline.

Adapted from the owner's Gemini plan (Dec 2026) onto the real platform:

* ``team``        - the six roles, their skills and who hands off to whom.
* ``llm``         - model calls through ``ModelProvider`` (its fallback chain)
                    plus a bounded retry; every caller has a deterministic path.
* ``audit``       - every agent decision goes to the append-only Decision log.
* ``money_gate``  - the ONLY reason the team stops for the owner: money.
* ``crawler``     - SSRF-safe, robots-aware, small crawl of a public website.
* ``analyst``     - evidence-based client profile from the crawled pages.
* ``bot_factory`` - knowledge base + grounded reply bot + live demo link.
* ``proposal``    - branded proposal, catalog prices only, reflection loop.
* ``hunter``      - global lead discovery from free public sources.
* ``orchestrator``- the CEO agent: shared state, delegation, persistence.

Nothing in this package sends a message to anyone, charges money or changes a
price. Sending stays with the owner's existing outbox and approval flow.
"""
