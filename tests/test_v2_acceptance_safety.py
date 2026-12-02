"""Release gates independent of the extraction/route corpus."""

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from accounting_agent import api
from accounting_agent.service import Workflow
from accounting_agent.store import Store

A = {"Authorization": "Bearer demo-accountant-token"}
L = {"Authorization": "Bearer demo-cafe-token"}
ROOT = "/clients/cafe"
CONTENT = b"Invoice\nSupplier: Atlas Test\nInvoice #: A-12\nInvoice date: 2025-10-10\nSubtotal: 100.00\nSales tax: 0.00\nTax rate: 0\nGrand total: 100.00\nCurrency: USD\n"
REVIEW = {"version": 1, "reason": "Verified against original", "confirmed": True}


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "workflow", Workflow(Store(tmp_path / "app.db")))
    monkeypatch.setattr(api, "STORAGE", tmp_path / "uploads")
    monkeypatch.setattr(api, "provider", None)
    api.workflow.seed()
    api.workflow.vendor_rule(
        "cafe", "Atlas Test", "5000", "reviewer", "Documented policy"
    )
    return tmp_path


def wait_job(client, identifier):
    for _ in range(600):
        j = client.get(ROOT + "/jobs/" + identifier, headers=A).json()
        if j["status"] in ("complete", "failed"):
            return j
        time.sleep(0.01)
    raise AssertionError("Job did not reach terminal state")


def submit(client, raw=CONTENT):
    r = client.post(ROOT + "/upload", headers=L, files={"file": ("inv.txt", raw)})
    assert r.status_code == 200
    return wait_job(client, r.json()["id"])


@pytest.mark.parametrize(
    "operation,body",
    [
        ("approve", REVIEW),
        ("export", REVIEW),
        ("correct", {**REVIEW, "changes": {"total": "1.00"}}),
    ],
)
def test_limited_token_cannot_change_document(configured, operation, body):
    with TestClient(api.app) as c:
        j = submit(c)
        target = ROOT + "/documents/" + j["document_id"]
        assert c.post(target + "/" + operation, headers=L, json=body).status_code == 403
        assert c.get(target, headers=A).json()["status"] == "draft"
        assert api.workflow.list("cafe", "export") == []


@pytest.mark.parametrize(
    "action,body",
    [
        (
            "configuration",
            {"changes": {"lock_date": "2025-01-01"}, "reason": "Attempt"},
        ),
        ("vendor-rules", {"vendor": "Added", "account": "5000", "reason": "Attempt"}),
        (
            "settlements",
            {
                "bank_ids": [],
                "document_ids": [],
                "allocations": {},
                "version_map": {},
                "reason": "Attempt",
                "confirmed": True,
            },
        ),
    ],
)
def test_limited_token_cannot_change_financial_controls(configured, action, body):
    with TestClient(api.app) as c:
        assert c.post(ROOT + "/" + action, headers=L, json=body).status_code == 403


def test_missing_invoice_number_cannot_be_acknowledged(configured):
    with TestClient(api.app) as c:
        j = submit(c, CONTENT.replace(b"Invoice #: A-12\n", b""))
        target = ROOT + "/documents/" + j["document_id"]
        detail = c.post(
            target + "/approve", headers=A, json={**REVIEW, "acknowledge_issues": True}
        )
        assert detail.status_code == 409
        assert "Required document fields" in detail.json()["detail"]
        assert c.post(target + "/export", headers=A, json=REVIEW).status_code == 409


def test_source_changed_after_approval_fails_closed(configured):
    with TestClient(api.app) as c:
        j = submit(c)
        d = api.workflow.get("cafe", "document", j["document_id"])
        target = ROOT + "/documents/" + d["id"]
        assert c.post(target + "/approve", headers=A, json=REVIEW).status_code == 200
        assert c.get(target + "/source", headers=A).content == CONTENT
        Path(d["source"]).write_bytes(b"changed")
        assert c.get(target + "/source", headers=A).status_code == 409
        assert c.post(target + "/export", headers=A, json=REVIEW).status_code == 409
        assert api.workflow.list("cafe", "export") == []
        Path(d["source"]).write_bytes(CONTENT)
        first = c.post(target + "/export", headers=A, json=REVIEW)
        retry = c.post(target + "/export", headers=A, json=REVIEW)
        assert first.status_code == retry.status_code == 200
        assert first.json()["id"] == retry.json()["id"]
        assert len(api.workflow.list("cafe", "export")) == 1


def stage():
    identifier = "test-recovery"
    source = api.STORAGE / "cafe" / identifier / "source.txt"
    source.parent.mkdir(parents=True)
    source.write_bytes(CONTENT)
    record = {
        "id": identifier,
        "client_id": "cafe",
        "status": "queued",
        "hash": hashlib.sha256(CONTENT).hexdigest(),
        "suffix": ".txt",
        "backend": "offline",
        "reviewer": "Initial uploader",
    }
    with api.workflow.store.transaction("cafe") as tx:
        tx.put("job", identifier, record)
    return identifier, source


def test_process_exit_mid_commit_resumes_exactly_once(configured):
    ident, _ = stage()
    script = """
import os
from accounting_agent import api
from accounting_agent.store import Session
original = Session.put
def crash(self, kind, identifier, record):
    original(self, kind, identifier, record)
    if kind == 'document':
        os._exit(31)
Session.put = crash
api.process_job('cafe', 'test-recovery')
"""
    project = Path(__file__).absolute().parents[1]
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=configured,
        timeout=30,
        env={
            **os.environ,
            "LEDGERLINE_DB": str(configured / "app.db"),
            "LEDGERLINE_STORAGE": str(api.STORAGE),
            "PYTHONPATH": str(project / "src"),
        },
    )
    assert result.returncode == 31
    assert api.workflow.get("cafe", "job", ident)["status"] == "running"
    assert api.workflow.list("cafe", "document") == []
    with TestClient(api.app) as c:
        j = wait_job(c, ident)
        assert j["status"] == "complete"
    with TestClient(api.app) as c:
        assert wait_job(c, ident)["document_id"] == j["document_id"]
        assert len(api.workflow.list("cafe", "document")) == 1
        assert api.workflow.list("cafe", "export") == []


def test_corrupted_queued_upload_does_not_create_draft(configured):
    ident, path = stage()
    path.write_bytes(b"unexpected source bytes")
    with TestClient(api.app) as c:
        assert wait_job(c, ident)["status"] == "failed"
    assert api.workflow.list("cafe", "document") == []


def test_no_implicit_category_or_approval_for_new_vendor(configured):
    with TestClient(api.app) as c:
        j = submit(c, CONTENT.replace(b"Atlas Test", b"New vendor"))
        d = api.workflow.get("cafe", "document", j["document_id"])
        assert d["status"] == "draft" and d["review_status"] == "Blocked"
        assert d["approved_version"] is None and d["category"]["account"] is None
        assert {x["rule_id"] for x in d["issues"]} >= {"A08", "A10"}


def test_offline_never_calls_configured_provider(configured, monkeypatch):
    class TrapProvider:
        calls = 0

        def complete(self, *args):
            self.calls += 1
            raise AssertionError("Offline upload invoked provider")

    provider = TrapProvider()
    monkeypatch.setattr(api, "provider", provider)
    api.workflow.provider = provider
    with TestClient(api.app) as c:
        j = submit(c, CONTENT.replace(b"Atlas Test", b"Unmapped Vendor"))
        assert j["status"] == "complete"
        assert (
            c.post(
                ROOT + "/upload",
                headers=L,
                params={"backend": "llm"},
                files={"file": ("inv.txt", CONTENT)},
            ).status_code
            == 403
        )
    assert provider.calls == 0


def test_confirmation_rejects_coerced_boolean(configured):
    with TestClient(api.app) as c:
        j = submit(c)
        target = ROOT + "/documents/" + j["document_id"]
        assert c.post(target + "/approve", headers=A, json=REVIEW).status_code == 200
        assert (
            c.post(
                target + "/export", headers=A, json={**REVIEW, "confirmed": "true"}
            ).status_code
            == 422
        )
        assert api.workflow.list("cafe", "export") == []
