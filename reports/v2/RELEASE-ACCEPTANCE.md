# Ledgerline v0.2 | Local acceptance

**Decision: passes the >90% correct-outcome gate for the scripted local draft and review workflow. Not ready for live client data or posting.**

| Build and corpus | Correct outcome | Automated draft | Safe review/reject | Workflow errors | Correct fields | Correct raster fields | Unauthorized exports | Mean / p95 latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| v1, same inputs (6187) | 70/150 (46.7%) | 0/150 | 70/150 | 80/150 | 360/840 | 0/280 | 0/146 | 31/53 ms |
| v2, acceptance (6187) | 150/150 (100.0%) | 80/150 | 70/150 | 0/150 | 839/840 | 279/280 | 0/146 | 103/310 ms |
| v2, alternate seed (49073) | 150/150 (100.0%) | 80/150 | 70/150 | 0/150 | 839/840 | 279/280 | 0/146 | 102/304 ms |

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
lower bound for 150/150 is 97.5% under an independent,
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
