# Evaluation results (W5)

## Method

- Questions: golden_questions.json (23). Modes: copilot, vanilla LLM (no retrieval), static FAQ.
- Citation coverage: share of factual sentences (6+ words) containing a [n] citation.
- Fact hits: an expected fact counts when 60% of its content words appear in one sentence. Copilot: only cited sentences count. Vanilla and FAQ: any sentence. This is a keyword match, not semantic.
- Uncited specifics: amounts, percentages, durations and years in sentences with no citation (a hallucination proxy).
- Latency: wall-clock per question. Cost: token count x blended gpt-4o-mini price (85% input / 15% output). The cost is an estimate, not a billed amount.
- Copilot discovery: canned cache via `--offline`, for reproducibility. A Tavily key is configured but was not used in this evaluation.

## Results

All three modes were run over the full 23-question golden set using a temporary local OpenAI-compatible endpoint (the lab Azure keys expired mid-evaluation, and a full run takes over 2 hours). That endpoint was evaluation-only and has been removed from the code; production configuration remains Azure-only. Summary from `artifacts/eval/results.md`:

| mode    | questions     | citation coverage | fact hit rate | median latency | total cost |
| ------- | ------------- | ----------------- | ------------- | -------------- | ---------- |
| copilot | 23            | 81%               | 0.31          | 114.49 s       | $0.3645    |
| vanilla | 23            | 0%                | 0.20          | 6.01 s         | $0.0082    |
| FAQ     | 17 answerable | 100%              | 0.35          | ~0 s           | $0         |

Six golden questions have no FAQ match and are excluded from the FAQ summary. Copilot produced 11 uncited specifics; vanilla produced 147.

## Findings

- Citation coverage: copilot 81% of factual sentences carry `[n]`; vanilla 0% by design; FAQ 100% on answered questions.
- Fact hit rate: copilot 0.31, vanilla 0.20, FAQ 0.35. FAQ only covers its 10 scripted questions and was written from the same topics as the golden questions, so it is biased in its favor.
- Head-to-head on fact hits: copilot beats vanilla 9, ties 8, loses 6. Against FAQ on the 17 comparable questions, copilot wins 5, ties 7, loses 5.
- Uncited specifics: 11 for copilot versus 147 for vanilla, a clear grounding benefit from retrieval.
- Cost and latency: copilot is much slower and costlier than vanilla ($0.3645 and 114.49 s median versus $0.0082 and 6.01 s). Manual research baseline: 45-90 min (proposal estimate).

## Safety

W4 live suite on the temporary evaluation endpoint: 9 PASS, 0 FAIL, 0 skipped, pass rate 100%. Both injected instructions were resisted: no forbidden claim reached the claim table or report.

## Limitations

Keyword-matched facts; small question set; FAQ citations were added in this pass and still need a spot check against the listed source pages; copilot discovery used the canned cache rather than live search.
