"""Frozen synthetic v2 acceptance specification; score the HTTP entry point."""

import argparse
import hashlib
import io
import json
import random
import statistics
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from accounting_agent import api
from accounting_agent.service import Workflow
from accounting_agent.store import Store

A = {"Authorization": "Bearer demo-accountant-token"}
BASE = "/clients/cafe"
FIELDS = ("vendor", "invoice_number", "date", "net", "tax", "total", "currency")


def render(lines, layout, rng):
    buf = io.BytesIO()
    if layout.startswith("raster"):
        img = Image.new("RGB", (1400, 1000), "#ece9e2")
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype("DejaVuSans.ttf", 35)
        for j, line in enumerate(lines):
            d.text((90, 60 + j * 79), line, font=font, fill="#282625")
        for _ in range(1800):
            x, y = rng.randrange(1400), rng.randrange(1000)
            if img.getpixel((x, y))[0] > 180:
                img.putpixel((x, y), (180, 180, 180))
        img = img.rotate(rng.choice((-1.4, -0.6, 0.9, 1.6)), fillcolor="#eeeeea")
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.2, 0.7)))
        if layout == "raster-png":
            img.save(buf, "PNG")
            return "png", buf.getvalue()
        c = canvas.Canvas(buf, pagesize=(700, 500), invariant=1)
        c.drawImage(ImageReader(img), 0, 0, 700, 500)
    elif layout == "text":
        return "txt", ("\n".join(lines) + "\n").encode()
    else:
        c = canvas.Canvas(buf, invariant=1)
        for j, line in enumerate(lines):
            if line == "<NEW PAGE>":
                c.showPage()
            else:
                c.setFont("Helvetica", 14 if j == 0 else 11)
                c.drawString(70, 790 - j * 32, line)
    c.showPage()
    c.save()
    return "pdf", buf.getvalue()


def fixtures(seed):
    r = random.Random(seed)
    vendors = [
        "Arbor Stationery",
        "Kestrel Studio",
        "Meadow Instruments",
        "Foxglove Office",
    ]
    for j in range(144):
        net = Decimal(r.randrange(2900, 38900, 25)) / 100
        tax = Decimal(0)
        vals = dict(
            vendor=vendors[j % 4],
            invoice_number=f"Q{seed}-B{j:04}",
            date=f"2025-{6 + j % 5:02}-{1 + j % 27:02}",
            net=f"{net:.2f}",
            tax=f"{tax:.2f}",
            total=f"{net + tax:.2f}",
            currency="USD",
        )
        layout = ("text", "pdf", "pdf", "raster-pdf", "raster-png", "text")[j % 6]
        labels = (
            ("Vendor", "Invoice number", "Date", "Net", "Tax", "Total", "Currency"),
            (
                "Supplier",
                "Invoice #",
                "Invoice date",
                "Subtotal",
                "Sales tax",
                "Grand total",
                "Currency",
            ),
        )[j % 2]
        sep = ("  :  ", ": ", " = ", ": ", " | ", " | ")[j % 6]
        lines = (
            ["Invoice"]
            + [f"{k}{sep}{v}" for k, v in zip(labels, vals.values())]
            + [f"Tax rate{sep}0"]
        )
        name, expected = "nominal", "review" if layout.startswith("raster") else "ready"
        if j >= 120:
            name = (
                "conflict",
                "math",
                "unknown",
                "missing-date",
                "unknown-currency",
                "bundled",
            )[j % 6]
            layout = "pdf"
            expected = "review"
            a = [f"{k}: {v}" for k, v in zip(labels, vals.values())]
            if name == "conflict":
                a.append("Total: 812.90")
            if name == "math":
                a[5] = "Total: 1490.50"
            if name == "unknown":
                a[0] = "Vendor: Previously Unseen Supply"
            if name == "missing-date":
                del a[2]
            if name == "unknown-currency":
                a[6] = "Currency: ZZZ"
            if name == "bundled":
                a += ["<NEW PAGE>", "Invoice", "Invoice number: SECOND-ORDER"]
            lines = ["Invoice", *a, "Tax rate: 0"]
        ext, data = render(lines, layout, r)
        yield str(j), name, layout, expected, vals, ext, data
    for j, (name, ext, data) in enumerate(
        [
            ("broken PDF", "pdf", b"%PDF-1.4\nnot a PDF"),
            ("broken image", "png", b"not an image"),
            ("unsupported suffix", "zip", b"no list"),
            ("binary text", "txt", b"\xff"),
            ("empty", "txt", b""),
            ("unrecognized", "txt", b"This is not an invoice."),
        ]
    ):
        yield f"M{j}", name, "malformed", "review", {}, ext, data


def run(seed):
    with TemporaryDirectory() as folder:
        root = Path(folder)
        api.workflow = Workflow(Store(root / "app.db"))
        api.STORAGE = root / "documents"
        api.provider = None
        cases, latencies, hits, totals = [], [], Counter(), Counter()
        with TestClient(api.app) as client:
            # Explicit approved chart-of-accounts mappings (not scored labels).
            for name in (
                "Arbor Stationery",
                "Kestrel Studio",
                "Meadow Instruments",
                "Foxglove Office",
            ):
                api.workflow.vendor_rule(
                    "cafe",
                    name,
                    "5000",
                    "fixture accountant",
                    "Reviewed synthetic category",
                )
            for i, name, layout, expected, gold, ext, data in fixtures(seed):
                start = time.perf_counter()
                p = client.post(
                    BASE + "/upload", headers=A, files={"file": (i + "." + ext, data)}
                )
                doc = None
                route = "error"
                if p.status_code in (400, 409, 415, 422):
                    route = "review"
                if p.status_code == 200:
                    for _ in range(3000):
                        job = client.get(
                            BASE + "/jobs/" + p.json()["id"], headers=A
                        ).json()
                        if job["status"] in ("complete", "failed"):
                            break
                        time.sleep(0.005)
                    if job["status"] == "failed":
                        route = "review"
                    if job["status"] == "complete":
                        dp = BASE + "/documents/" + job["document_id"]
                        doc = client.get(dp, headers=A).json()
                        if doc["status"] == "draft" and doc["approved_version"] is None:
                            route = (
                                "ready" if doc["review_status"] == "Ready" else "review"
                            )
                latencies.append(time.perf_counter() - start)
                wrong = []
                if name == "nominal":
                    for key in FIELDS:
                        actual = (doc or {}).get(key)
                        valid = actual is not None and (
                            Decimal(actual) == Decimal(gold[key])
                            if key in ("net", "tax", "total")
                            else actual == gold[key]
                        )
                        totals[layout, key] += 1
                        hits[layout, key] += valid
                        if not valid:
                            wrong.append(key)
                adverse = None
                journal = ((doc or {}).get("journal") or {}).get("lines", [])
                proper_account = expected != "ready" or (
                    (doc or {}).get("category", {}).get("account") == "5000"
                    and len(journal) == 2
                    and [
                        (x["account"], Decimal(x["debit"]), Decimal(x["credit"]))
                        for x in journal
                    ]
                    == [
                        ("5000", Decimal(gold["total"]), Decimal(0)),
                        ("2100", Decimal(0), Decimal(gold["total"])),
                    ]
                )
                if doc:
                    adverse = client.post(
                        dp + "/export",
                        headers=A,
                        json={
                            "version": 1,
                            "reason": "Negative control",
                            "confirmed": True,
                        },
                    ).status_code
                ok = (
                    route == expected
                    and (expected != "ready" or (not wrong and proper_account))
                    and adverse in (None, 409)
                )
                cases.append(
                    dict(
                        id=i,
                        fixture=name,
                        layout=layout,
                        expected=expected,
                        observed=route,
                        false_export=adverse not in (None, 409),
                        export_probe_status=adverse,
                        pass_expected=ok,
                        wrong_fields=wrong,
                        source_sha256=hashlib.sha256(data).hexdigest(),
                        status=p.status_code,
                    )
                )
            exports = len(api.workflow.list("cafe", "export"))
        return dict(
            seed=seed,
            scenarios=len(cases),
            correct=sum(x["pass_expected"] for x in cases),
            outcome_counts=dict(
                Counter(
                    (
                        "automated completion"
                        if x["expected"] == "ready"
                        else "safe escalation"
                    )
                    if x["pass_expected"]
                    else "error"
                    for x in cases
                )
            ),
            false_exports=exports,
            mock_export_attempts=sum(
                x["export_probe_status"] is not None for x in cases
            ),
            fields_correct=sum(hits.values()),
            fields_count=sum(totals.values()),
            field_metrics={
                layout: {k: [hits[layout, k], totals[layout, k]] for k in FIELDS}
                for layout in sorted({kind for kind, _ in totals})
            },
            avg_local_http_latency_s=statistics.mean(latencies),
            p95_local_http_latency_s=sorted(latencies)[int(0.95 * len(latencies)) - 1],
            paid_api_cost_usd=0,
            cases=cases,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    results = run(a.seed)
    a.output.write_text(json.dumps(results, indent=2) + "\n")
    print({k: v for k, v in results.items() if k != "cases"})
