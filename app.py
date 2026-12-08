
from __future__ import annotations

import json
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from scanner import AWSScanner, demo_report
from azure_scanner import demo_azure_report, scan_azure

load_dotenv()

BASE = Path(__file__).parent
DATA_DIR = BASE / "data"
DATA_DIR.mkdir(exist_ok=True)
REPORT_PATH = DATA_DIR / "latest_report.json"

app = FastAPI(title="CloudSaver - AWS Cost & Waste Monitor for Indian Startups")
templates = Jinja2Templates(directory=str(BASE / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")


def settings() -> dict[str, Any]:
    regions = [r.strip() for r in os.getenv("AWS_REGIONS", os.getenv("AWS_REGION", "ap-south-1")).split(",") if r.strip()]
    return {
        "regions": regions,
        "usd_to_inr": float(os.getenv("USD_TO_INR", "84")),
        "company_name": os.getenv("COMPANY_NAME", "Your Startup"),
        "demo_mode": os.getenv("DEMO_MODE", "true").lower() == "true",
        "report_to": os.getenv("REPORT_TO", ""),
        "smtp_host": os.getenv("SMTP_HOST", ""),
        "smtp_port": int(os.getenv("SMTP_PORT", "587")),
        "smtp_user": os.getenv("SMTP_USER", ""),
        "smtp_pass": os.getenv("SMTP_PASS", ""),
        "smtp_from": os.getenv("SMTP_FROM", os.getenv("SMTP_USER", "")),
        "provider": os.getenv("CLOUD_PROVIDER", "aws").lower(),
        "azure_subscription_id": os.getenv("AZURE_SUBSCRIPTION_ID", ""),
    }


def load_report() -> dict[str, Any] | None:
    if REPORT_PATH.exists():
        return json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    return None


def save_report(report: dict[str, Any]) -> None:
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")


def run_scan(demo: bool | None = None, provider: str | None = None) -> dict[str, Any]:
    s = settings()
    use_demo = s["demo_mode"] if demo is None else demo
    prov = (provider or s.get("provider") or "aws").lower()
    if prov == "azure":
        if use_demo:
            report = demo_azure_report(s["usd_to_inr"])
        else:
            sub = s.get("azure_subscription_id") or ""
            report = scan_azure(sub, s["usd_to_inr"]) if sub else {**demo_azure_report(s["usd_to_inr"]), "demo": False, "errors": ["Set AZURE_SUBSCRIPTION_ID in .env for live Azure scan."]}
    else:
        if use_demo:
            report = demo_report(s["regions"], s["usd_to_inr"])
        else:
            scanner = AWSScanner(regions=s["regions"], usd_to_inr=s["usd_to_inr"])
            report = scanner.scan_all()
    report["company_name"] = s["company_name"]
    report["demo"] = use_demo
    report["provider"] = prov
    save_report(report)
    return report


def format_inr(amount: float) -> str:
    # Indian grouping
    s = f"{amount:,.0f}"
    # convert 1,234,567 to 12,34,567
    parts = s.replace(",", "")
    if len(parts) <= 3:
        return parts
    last3 = parts[-3:]
    rest = parts[:-3]
    groups = []
    while len(rest) > 2:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.insert(0, rest)
    return ",".join(groups) + "," + last3


def build_email_body(report: dict[str, Any]) -> str:
    total = format_inr(report.get("total_monthly_savings_inr", 0))
    annual = format_inr(report.get("annual_savings_inr", 0))
    lines = [
        f"CloudSaver Weekly AWS Waste Report - {report.get('company_name','')}",
        f"Generated: {report.get('generated_at')}",
        f"Account: {report.get('account_id','n/a')} | Regions: {', '.join(report.get('regions', []))}",
        "",
        f"Potential savings: Rs {total} / month (Rs {annual} / year)",
        f"Issues found: {report.get('finding_count', 0)}",
        "",
        "Top actions:",
    ]
    for i, f in enumerate(report.get("findings", [])[:10], 1):
        lines.append(f"{i}. [{f['severity'].upper()}] {f['service']} {f['resource_id']} ({f['region']})")
        lines.append(f"   Issue: {f['issue']}")
        lines.append(f"   Save: Rs {format_inr(f['monthly_savings_inr'])}/month")
        lines.append(f"   Fix: {f['fix']}")
        lines.append("")
    billing = report.get("billing") or {}
    if billing.get("available"):
        lines.append(f"Current month-to-date AWS spend (Cost Explorer): Rs {format_inr(billing.get('mtd_inr',0))}")
        lines.append("")
    if report.get("errors"):
        lines.append("Scan notes:")
        for e in report["errors"]:
            lines.append(f"- {e}")
    lines.append("This scan is read-only. Reply to this email to get these fixes applied.")
    lines.append("CloudSaver - AWS cost & waste monitor for Indian startups")
    return "\n".join(lines)


def send_email_report(report: dict[str, Any]) -> str:
    s = settings()
    required = [s["smtp_host"], s["smtp_user"], s["smtp_pass"], s["smtp_from"], s["report_to"]]
    if not all(required):
        return "Email not configured. Set SMTP_HOST/SMTP_USER/SMTP_PASS/SMTP_FROM/REPORT_TO in .env."
    msg = EmailMessage()
    total = format_inr(report.get("total_monthly_savings_inr", 0))
    msg["Subject"] = f"CloudSaver: You can save Rs {total}/month on AWS"
    msg["From"] = s["smtp_from"]
    msg["To"] = s["report_to"]
    msg.set_content(build_email_body(report))
    with smtplib.SMTP(s["smtp_host"], s["smtp_port"], timeout=30) as smtp:
        smtp.starttls()
        smtp.login(s["smtp_user"], s["smtp_pass"])
        smtp.send_message(msg)
    return f"Report emailed to {s['report_to']}"


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    report = load_report()
    s = settings()
    return templates.TemplateResponse("index.html", {
        "request": request,
        "report": report,
        "settings": s,
        "format_inr": format_inr,
    })


@app.post("/scan")
async def scan(request: Request):
    form = await request.form()
    demo_raw = form.get("demo")
    demo = None
    if demo_raw is not None:
        demo = str(demo_raw).lower() == "true"
    provider = form.get("provider")
    run_scan(demo=demo, provider=provider)
    return RedirectResponse(url="/", status_code=303)


@app.get("/api/report")
def api_report():
    report = load_report()
    if not report:
        return JSONResponse({"error": "No report yet. Run /scan first."}, status_code=404)
    return report


@app.post("/api/scan")
def api_scan(demo: bool = False, provider: str = "aws"):
    return run_scan(demo=demo, provider=provider)


@app.post("/email-report")
def email_report():
    report = load_report() or run_scan()
    status = send_email_report(report)
    return HTMLResponse(f"<html><body style='font-family:system-ui;padding:24px'><p>{status}</p><p><a href='/'>Back to dashboard</a></p></body></html>")


@app.get("/report/print", response_class=HTMLResponse)
def print_report(request: Request):
    report = load_report() or run_scan()
    s = settings()
    return templates.TemplateResponse("report.html", {
        "request": request,
        "report": report,
        "settings": s,
        "format_inr": format_inr,
    })


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}
