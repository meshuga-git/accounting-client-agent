"""Local synthetic demo API. Bearer grants select permitted clients server-side."""

import hashlib
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictBool, StrictInt

from .bank_import import import_csv, import_ofx
from .extraction import extract_document
from .integrity import checked_bytes, verify_document
from .providers import Provider
from .service import CLIENTS, Workflow

app = FastAPI(title="Ledgerline • synthetic review-first accounting", version="0.2.0")
provider = Provider() if os.getenv("ACCOUNTING_LLM_API_KEY") else None
workflow = Workflow(provider=provider)
executor = ThreadPoolExecutor(max_workers=2)
STORAGE = Path(os.getenv("LEDGERLINE_STORAGE", "data/uploads")).resolve()
# Production authentication and deployment intentionally out of scope.
GRANTS = json.loads(
    os.getenv(
        "LEDGERLINE_TOKENS",
        json.dumps(
            {
                "demo-accountant-token": {
                    "reviewer": "demo-accountant",
                    "clients": list(CLIENTS),
                    "role": "accountant",
                },
                "demo-cafe-token": {"reviewer": "demo-cafe", "clients": ["cafe"]},
            }
        ),
    )
)


@app.on_event("startup")
def startup():
    workflow.seed()
    STORAGE.mkdir(parents=True, exist_ok=True)
    for cid in CLIENTS:
        resume = []
        with workflow.store.transaction(cid) as tx:
            for job in tx.list("job"):
                if job["status"] not in ("queued", "running"):
                    continue
                if (
                    job.get("backend") == "offline"
                    and job.get("suffix") in SOURCE_TYPES
                ):
                    job["status"] = "queued"
                    resume.append(job["id"])
                else:
                    job["status"] = "failed"
                    job["error"] = (
                        "Worker interrupted; resubmit source. No posting occurred."
                    )
                tx.put("job", job["id"], job)
        for identifier in resume:
            executor.submit(process_job, cid, identifier)


def identity(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    if token not in GRANTS:
        raise HTTPException(401, "Unknown demo credential")
    return GRANTS[token]


def authorized(cid, user):
    if cid not in user["clients"]:
        raise HTTPException(403, "Client outside credential grants")


def accountant(user):
    if user.get("role") != "accountant":
        raise HTTPException(403, "Accountant role required")


def call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except KeyError as exc:
        raise HTTPException(404, "Not found in authorized client") from exc
    except (ValueError, PermissionError) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/health")
def health():
    return {
        "status": "ok",
        "synthetic_only": True,
        "database": "postgresql_rls" if workflow.store.url else "sqlite_local_not_rls",
        "posting": "disabled",
    }


@app.get("/clients")
def clients(user=Depends(identity)):
    return [call(workflow.client, cid) for cid in user["clients"]]


@app.get("/clients/{cid}/documents")
def documents(cid: str, user=Depends(identity)):
    authorized(cid, user)
    return call(workflow.list, cid, "document")


@app.get("/clients/{cid}/documents/{identifier}")
def document(cid: str, identifier: str, user=Depends(identity)):
    authorized(cid, user)
    return call(workflow.get, cid, "document", identifier)


@app.get("/clients/{cid}/audit")
def audit(cid: str, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(workflow.list, cid, "audit")


@app.get("/clients/{cid}/jobs/{identifier}")
def job(cid: str, identifier: str, user=Depends(identity)):
    authorized(cid, user)
    return call(workflow.get, cid, "job", identifier)


async def upload_bytes(file):
    raw = await file.read(20_000_001)
    if len(raw) > 20_000_000:
        raise HTTPException(413, "20 MB upload limit")
    return raw


SOURCE_TYPES = (".pdf", ".png", ".jpg", ".jpeg", ".txt")


def process_job(cid, identifier):
    with workflow.store.transaction(cid) as tx:
        job = tx.get("job", identifier)
        if job["status"] != "queued":
            return
        job["status"] = "running"
        tx.put("job", identifier, job)
    try:
        if job["suffix"] not in SOURCE_TYPES:
            raise ValueError("Unsupported source type")
        path = STORAGE / cid / identifier / ("source" + job["suffix"])
        checked_bytes(path, job["hash"])
        extraction = extract_document(
            path,
            cid,
            backend=job["backend"],
            provider=provider,
            render_dir=path.parent / "renders",
        )
        workflow.ingest(
            cid,
            {
                **extraction["values"],
                "type": extraction["type"],
                "direction": "credit_note"
                if extraction["type"] == "credit_note"
                else "expense",
            },
            extraction=extraction,
            source=str(path),
            reviewer=job["reviewer"],
            job_id=identifier,
            allow_provider=job["backend"] != "offline",
        )
    except Exception as exc:
        with workflow.store.transaction(cid) as tx:
            failed = tx.get("job", identifier)
            if failed["status"] == "running":
                failed.update(
                    status="failed",
                    error=type(exc).__name__
                    + ": processing failed closed; source preserved for review",
                )
                tx.put("job", identifier, failed)


@app.post("/clients/{cid}/upload")
async def upload(
    cid: str,
    file: UploadFile = File(...),
    backend: str = "offline",
    user=Depends(identity),
):
    authorized(cid, user)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SOURCE_TYPES:
        raise HTTPException(415, "PDF/image/text only")
    if backend not in ("offline", "llm", "vision"):
        raise HTTPException(400, "Unknown extraction backend")
    if backend != "offline":
        accountant(user)
        if provider is None:
            raise HTTPException(409, "No model credentials configured")
    raw = await upload_bytes(file)
    identifier = str(uuid.uuid4())
    folder = STORAGE / cid / identifier
    folder.mkdir(parents=True)
    path = folder / ("source" + suffix)
    temporary = path.with_suffix(".part")
    with temporary.open("xb") as destination:
        destination.write(raw)
        destination.flush()
        os.fsync(destination.fileno())
    temporary.replace(path)
    record = {
        "id": identifier,
        "client_id": cid,
        "status": "queued",
        "hash": hashlib.sha256(raw).hexdigest(),
        "suffix": suffix,
        "backend": backend,
        "reviewer": user["reviewer"],
    }
    with workflow.store.transaction(cid) as tx:
        tx.put("job", identifier, record)
    executor.submit(process_job, cid, identifier)
    return record


@app.get("/clients/{cid}/documents/{identifier}/source")
def source(cid: str, identifier: str, page: int | None = None, user=Depends(identity)):
    authorized(cid, user)
    doc = call(workflow.get, cid, "document", identifier)
    ref = doc.get("source")
    digest = doc.get("hash")
    if page is not None:
        rendered = next(
            (
                p
                for p in doc.get("extraction", {}).get("pages", [])
                if p["number"] == page
            ),
            {},
        )
        ref, digest = rendered.get("image_ref"), rendered.get("image_sha256")
    if not ref:
        raise HTTPException(404, "Source unavailable")
    path = Path(ref).resolve()
    if not path.is_file():
        raise HTTPException(404, "Source unavailable")
    # Path selected from stored document only, not user path. It must also be
    # under this tenant's upload tree or explicit synthetic corpus document tree.
    roots = [
        STORAGE / cid,
        Path("data/corpus/documents").resolve() / cid,
        Path("demo_data/documents").resolve() / cid,
    ]
    if not any(path.is_relative_to(root) for root in roots):
        raise HTTPException(403, "Source path outside configured synthetic storage")
    call(verify_document, doc)
    data = call(checked_bytes, path, digest)
    media = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".txt": "text/plain",
    }
    return Response(
        data,
        media_type=media.get(path.suffix, "application/octet-stream"),
        headers={"X-Content-Type-Options": "nosniff"},
    )


class Review(BaseModel):
    version: StrictInt = Field(gt=0)
    reason: str = Field(min_length=1)
    acknowledge_issues: StrictBool = False
    confirmed: StrictBool = False


class Correction(Review):
    changes: dict


@app.post("/clients/{cid}/documents/{identifier}/correct")
def correct(cid: str, identifier: str, body: Correction, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(
        workflow.correct,
        cid,
        identifier,
        body.changes,
        body.version,
        user["reviewer"],
        body.reason,
    )


@app.post("/clients/{cid}/documents/{identifier}/approve")
def approve(cid: str, identifier: str, body: Review, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(
        workflow.approve,
        cid,
        identifier,
        body.version,
        user["reviewer"],
        body.reason,
        body.acknowledge_issues,
    )


@app.post("/clients/{cid}/documents/{identifier}/export")
def export(cid: str, identifier: str, body: Review, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(
        workflow.export,
        cid,
        identifier,
        body.version,
        user["reviewer"],
        body.reason,
        body.confirmed,
    )


@app.post("/clients/{cid}/bank")
async def bank(cid: str, file: UploadFile = File(...), user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    raw = await upload_bytes(file)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".csv", ".ofx"):
        raise HTTPException(415, "CSV or XML OFX only")
    rows = call(import_csv if suffix == ".csv" else import_ofx, raw, cid)
    return {"rows": call(workflow.import_bank, cid, rows, user["reviewer"])}


@app.get("/clients/{cid}/matches")
def matches(cid: str, user=Depends(identity)):
    authorized(cid, user)
    return call(workflow.matches, cid)


class Settlement(BaseModel):
    bank_ids: list[str]
    document_ids: list[str]
    allocations: dict[str, str]
    version_map: dict[str, StrictInt]
    reason: str
    confirmed: StrictBool = False
    difference_account: str | None = None


@app.post("/clients/{cid}/settlements")
def settlement(cid: str, body: Settlement, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(
        workflow.settle,
        cid,
        body.bank_ids,
        body.document_ids,
        body.allocations,
        body.version_map,
        user["reviewer"],
        body.reason,
        body.difference_account,
        body.confirmed,
    )


class Configuration(BaseModel):
    changes: dict
    reason: str


@app.post("/clients/{cid}/configuration")
def configuration(cid: str, body: Configuration, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(workflow.configure, cid, body.changes, user["reviewer"], body.reason)


class VendorRule(BaseModel):
    vendor: str
    account: str
    reason: str


@app.post("/clients/{cid}/vendor-rules")
def vendor_rule(cid: str, body: VendorRule, user=Depends(identity)):
    authorized(cid, user)
    accountant(user)
    return call(
        workflow.vendor_rule,
        cid,
        body.vendor,
        body.account,
        user["reviewer"],
        body.reason,
    )
