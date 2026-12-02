# Synthetic accounting evaluation
Backend: `offline`. Split: `all` (reused development diagnostics, not untouched). Documents: 412.

## Measured stage metrics
```json
{
  "extraction_per_field": {
    "vendor": 1.0,
    "date": 1.0,
    "invoice_number": 1.0,
    "net": 1.0,
    "tax": 1.0,
    "total": 1.0,
    "currency": 1.0
  },
  "extraction_micro_accuracy": 1.0,
  "degraded_extraction_per_field": {
    "vendor": 1.0,
    "date": 1.0,
    "invoice_number": 1.0,
    "net": 1.0,
    "tax": 1.0,
    "total": 1.0,
    "currency": 1.0
  },
  "category_cold_accuracy": 0.0,
  "category_warm_accuracy": 0.969697,
  "category_count": 396,
  "category_cold_abstentions": 396,
  "auto_match_precision": 1.0,
  "auto_match_recall_exact_eligible": 1.0,
  "auto_matches": 342,
  "exact_eligible_bank_lines": 342,
  "bank_lines": 384,
  "duplicate_recall": 1.0,
  "duplicate_cases": 6,
  "balanced_drafts": 393,
  "unbalanced_drafts": 0,
  "invalid_totals_rejected": 3,
  "adversarial_mandatory_field_abstention": 1.0,
  "adversarial_cases": 10,
  "cost_usd": "0",
  "cost_per_document_usd": "0",
  "total_tokens": 0,
  "latency_seconds_mean": 0.07283,
  "latency_seconds_p95": 0.39148
}
```
## Target checks
```json
{
  "extraction_97pct": true,
  "category_cold_85pct": false,
  "category_warm_93pct": true,
  "match_precision_99pct": true,
  "match_recall_85pct": true,
  "duplicate_recall_95pct": true,
  "zero_unbalanced": true
}
```
## Rule probes
```json
{
  "A01": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A02": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A03": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A04": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A05": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A06": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A07": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A08": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A09": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A10": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A11": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  },
  "A12": {
    "positive_detected": true,
    "negative_clear": true,
    "pass": true
  }
}
```
## Limits
- Synthetic templated English corpus only; not a real-world accuracy claim.
- Matching score weights were adjusted after observing this held-out split: these are reused development diagnostics, NOT untouched held-out validation. A fresh independent corpus is required.
- Offline extraction uses PDF text layers or local OCR (Tesseract + English data); OCR candidates require human verification.
- Cold category and matching stage metrics use labeled normalized fields; they are not end-to-end OCR pipeline metrics.
- Warm category history is simulated accountant-approved dev labels strictly earlier than the evaluated document; no held-out labels enter history.
- Exact-eligible recall excludes compound, fee, partial and missing-document cases; these require reviewed settlement.
- Duplicate metric uses labeled normalized fields, not degraded extraction outputs.
- Offline provider cost is zero; live LLM cost and extraction target unverified without configured model run.
- Rule branch tests are in the test suite; no corpus-wide A01-A12 sensitivity claim or manual time-saving claim.
- Precision is undefined (null) if no auto matches; no result is silently converted into a pass.

## Failures
0 field/stage failures; 0 wrong automatic matches. Full detail in companion JSON.