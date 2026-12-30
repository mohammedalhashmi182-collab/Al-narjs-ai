# Free Arabic models for Al Narjis — comparison (30 Dec 2026)

Test set: 10 real Al Narjis Arabic texts (5 Reel captions from gb103-batch1, 3 blog articles, 1 demo product description, 1 outreach email) with typical errors injected (hamza, ة/ه, ى/ي, alef forms, split words like «بل ليل», «بلوقت»), plus 3 short Saudi-dialect customer replies.

Proofreading score = average word-level match to the corrected gold text (1.000 = identical). Dialect and latency judged by reading the outputs.

| Model | Free access used | Free limits (observed) | Proofread score | Dialect replies | Avg latency | Notes |
|---|---|---|---|---|---|---|
| Groq openai/gpt-oss-120b | Existing GROQ_API_KEY | 100 requests/day, 8K tokens/min | **0.960** | Good Saudi, but promised «زيادة المبيعات» and invented call-answering features | ~0.6 s | Best proofreader: fixed almost every error, kept dialect, no rewrites |
| Groq qwen/qwen3.8-27b (current primary) | Existing GROQ_API_KEY | 100 requests/day, 8K tokens/min | 0.938 | **Best natural Saudi** («إذا تبي»، «اللي») | ~0.5 s | Left several errors unfixed (متي، يبقا، بداء، بلوقت، وارد) |
| Gemini 3.6 Flash | Existing GEMINI_API_KEY | free tier, shared per project | 0.945 | Replies came back cut off mid-sentence | ~20 s | Slow; dropped a sentence in one text |
| Gemini 3.5 Flash Lite | Existing GEMINI_API_KEY | free tier | 0.939 | Mixed Egyptian («يا فندم»), typo «النت» | ~3 s | Changed «يشتري» to «يشري», «السلام عليكم» to «وعليكم السلام» |
| Gemma 4 26B (Gemini API) | Existing GEMINI_API_KEY | free tier | partial | mostly unavailable | ~20 s | 503 "high demand" or empty on 7 of 13 calls |
| Groq ALLaM-2-7B (SDAIA) | Existing GROQ_API_KEY | 100 requests/day | 0.828 | Formal, not Saudi; typo «نتيحة»; advised hiring staff | ~0.4 s | Rewrote texts, turned dialect into formal Arabic, 4K context |

Not reachable for free from Render:
- OpenRouter free models (Gemma 4, GLM 5.3, Nemotron 3.5): no OpenRouter key on the service; free tier needs a new key and is capped at about 50 requests/day.
- Hugging Face Inference Providers: free accounts get no monthly credits (official pricing page, checked Dec 2026).
- Jais, Fanar: no free API key available to the service.
- xAI and Moonshot keys exist but are paid usage, so not used for this.

Benchmarks: OALL v2 is frozen (last model Nov 2025) and ranks older Qwen2.5-72B models; it does not cover the 2026 models above, so the decision rests on the Al Narjis test set.

## Decision

- Proofreader: **Groq openai/gpt-oss-120b**, fallback Gemini 3.5 Flash Lite, then deterministic rule fixes. Added as a final pass on agent replies, demo-bot chat replies, proposal summaries and outreach drafts.
- Primary generator for Arabic replies: kept **qwen/qwen3.8-27b**, because it wrote the most natural Saudi dialect and its mistakes are caught by the proofreader. Switching generation to gpt-oss-120b would also share its 100 requests/day with proofreading.

## Integrated proofreader on the same 10 texts

Word match to gold: P1 1.000, P2 0.941, P3 0.977, P4 1.000, P5 1.000, P6 0.977, P7 0.947, P8 1.000, P9 0.964, P10 0.956. Average **0.976**. Remaining differences are mostly style (الذي/اللي, shadda on جرّب) and «لسا» kept as written.
