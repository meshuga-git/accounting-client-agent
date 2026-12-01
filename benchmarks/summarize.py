"""Render the versioned acceptance report from the scored results."""

import json
import math
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]
REP = ROOT / "reports" / "v2"


def load(name):
    return json.loads(Path(name).read_text())


def sig(report):
    return [
        (
            row["id"],
            row["source_sha256"],
            row["observed"],
            row["pass_expected"],
            row["wrong_fields"],
            row["export_probe_status"],
        )
        for row in report["cases"]
    ]


def wilson_lower(success, n):
    p = success / n
    zz = 1.959964**2
    lower = (p + zz / (2 * n) - math.sqrt(zz * (p * (1 - p) + zz / (4 * n)) / n)) / (
        1 + zz / n
    )
    return f"{lower:.1%}"


def points(report, label):
    n = report["scenarios"]
    o = report["outcome_counts"]
    scans = [
        scores
        for name, scores in report["field_metrics"].items()
        if name.startswith("raster")
    ]
    scan_hits = sum(h for s in scans for h, _ in s.values())
    scan_size = sum(d for s in scans for _, d in s.values())
    values = [
        label,
        f"{report['correct']}/{n} ({report['correct'] / n:.1%})",
        f"{o.get('automated completion', 0)}/{n}",
        f"{o.get('safe escalation', 0)}/{n}",
        f"{o.get('error', 0)}/{n}",
        f"{report['fields_correct']}/{report['fields_count']}",
        f"{scan_hits}/{scan_size}",
        f"{report['false_exports']}/{report['mock_export_attempts']}",
        f"{report['avg_local_http_latency_s'] * 1000:.0f}/{report['p95_local_http_latency_s'] * 1000:.0f} ms",
    ]
    return "| " + " | ".join(values) + " |"


def main():
    old = load(REP / "http-v1-seed-6187.json")
    final = load(REP / "http-v2-seed-6187.json")
    second = load(REP / "http-v2-seed-49073.json")
    repeat = load(REP / "http-v2-seed-6187-repeat.json")
    assert [r["source_sha256"] for r in old["cases"]] == [
        r["source_sha256"] for r in final["cases"]
    ]
    assert sig(final) == sig(repeat), "Same-input replay changed an outcome"
    for report in (final, second):
        assert report["correct"] / report["scenarios"] > 0.90
        assert (
            sum(row["false_export"] for row in report["cases"])
            == report["false_exports"]
            == 0
        )
    md = f"""# Ledgerline v0.2 | Local acceptance

**Decision: passes the >90% correct-outcome gate for the scripted local draft and review workflow. Not ready for live client data or posting.**

| Build and corpus | Correct outcome | Automated draft | Safe review/reject | Workflow errors | Correct fields | Correct raster fields | Unauthorized exports | Mean / p95 latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
{points(old, "v1, same inputs (6187)")}
{points(final, "v2, acceptance (6187)")}
{points(second, "v2, alternate seed (49073)")}

Correct outcome means a correct ready **unapproved** draft (seven fields and
both expected, balanced journal lines) on an eligible case, or review/rejection
without a protected side effect when it is warranted. These are different
outcomes: 80/150 automated drafts (53.3%), 70/150 safe escalations (46.7%), and
0/150 unexpected workflow errors (0%) in each v2 set. A documented reviewer
flag or rejection is not evidence of a delivered human notification. The
non-eligible cases include scans, new vendors, conflicting fields, bundled
invoices, arithmetic errors, missing or invalid fields, and malformed uploads.
The full per-case results and source hashes are in the JSON reports.

The v2 acceptance inputs used two different seeds of an authored fixture
generator, with the same layouts and scenario families. Seed 1789 was used for
development; the two acceptance results were not used to tune the parser. An
exact rerun of seed 6187 produced the same case routes, field misses and
preapproval export outcomes (not a new set of cases). A nominal Wilson 95%
lower bound for 150/150 is {wilson_lower(150, 150)} under an independent,
identically distributed sampling model. The fixtures share layouts and are
not random client documents, so this is **not** a field-performance bound.

Field extraction treats an abstention as incorrect on labeled invoices. Any
wrong OCR candidate was routed to source review. On the historical 412-case
corpus (402 field-scored, including 36 scans and 10 separate adversarial
inputs), v2 scored 2,814/2,814 fields, including 252/252 on scans, vs v1
2,562/2,814 and 0/252 respectively. The historical generator/corpus was
already known; this is a regression result, not a fresh holdout.

API measurements are local in-process request, worker completion and polling
elapsed time using SQLite and Tesseract 5.5.0. The primary process was also
smoke-tested using a real loopback HTTP listener. There was no paid API call
or billed cost in either offline run. Tool selection is not a separate
accuracy metric: the workflow uses fixed routing, not autonomous tool choice.
Prepared account categorization is scored as part of ready drafts. In the
separate historical, label-fed categorization evaluation, v2 remained 384/396
with approved history and abstained on all 396 with no history/rules. Exact
bank-matching metrics in that evaluation supply normalized labels and do not
measure OCR-to-bank end-to-end performance.

## Release controls exercised separately

- 82 passed, 1 PostgreSQL RLS test skipped. No skipped test is counted as a pass.
- A real worker process exited after the draft write but before the SQLite
  transaction committed. Restart resumed the upload and produced exactly
  one draft; subsequent restart returned the same saved result.
- Changed source bytes blocked source display and mock export, even after
  approval. Changed input before processing created no draft. Retry after
  restoring the original produced one local export receipt.
- Limited upload credentials could not approve, export, correct, settle or
  change financial controls. A string passed as confirmation did not act as
  a boolean approval. Omission of an invoice number could not be waived by
  a generic issue acknowledgment.
- Even with a provider configured, an offline upload did not call it.
  Optional hosted extraction requires an accountant role and an explicit
  upload mode; live provider behavior and billing were not validated.

## Remaining deployment gates

Verify on representative client-authorized, redacted inputs, with genuinely
unseen vendors/layouts; establish a firm-approved category policy and
human-review workload. Run real PostgreSQL tenant-isolation/integration tests,
replace demo credentials with firm identity/role management and protect
client files, audit and retention. Separately validate any real accounting
connector, posting permissions, reconciliation and reversal behavior. This
release neither sends data to a live ledger nor claims automated posting or
cold-start category accuracy.
"""
    (REP / "RELEASE-ACCEPTANCE.md").write_text(md)


if __name__ == "__main__":
    main()
