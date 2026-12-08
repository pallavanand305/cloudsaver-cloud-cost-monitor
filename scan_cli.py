from __future__ import annotations

import argparse
import json
import os

from dotenv import load_dotenv

from app import run_scan, send_email_report, format_inr


def main():
    parser = argparse.ArgumentParser(description="CloudSaver CLI - scan cloud and print/email savings report")
    parser.add_argument("--demo", action="store_true", help="Run with demo data (no cloud creds needed)")
    parser.add_argument("--live", action="store_true", help="Force live scan (ignore DEMO_MODE)")
    parser.add_argument("--email", action="store_true", help="Email the report using SMTP settings from .env")
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    parser.add_argument("--provider", default=os.getenv("CLOUD_PROVIDER", "aws"), choices=["aws", "azure"], help="Cloud provider (default: aws)")
    args = parser.parse_args()

    load_dotenv()
    demo = None
    if args.demo:
        demo = True
    if args.live:
        demo = False

    report = run_scan(demo=demo, provider=args.provider)
    total = format_inr(report.get("total_monthly_savings_inr", 0))
    annual = format_inr(report.get("annual_savings_inr", 0))
    print(f"CloudSaver scan complete ({'DEMO' if report.get('demo') else 'LIVE'}) [{report.get('provider','aws').upper()}]")
    print(f"Regions: {', '.join(report.get('regions', []))}")
    print(f"Findings: {report.get('finding_count', 0)}")
    print(f"Potential savings: Rs {total}/month (Rs {annual}/year)")
    print()
    for f in report.get("findings", [])[:10]:
        print(f"- [{f['severity'].upper()}] {f['service']} {f['resource_id']}: Rs {format_inr(f['monthly_savings_inr'])}/mo")
        print(f"  Fix: {f['fix']}")
    if report.get("errors"):
        print("\nWarnings:")
        for e in report["errors"]:
            print(f"- {e}")

    if args.email:
        print()
        print(send_email_report(report))

    if args.json:
        print()
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
