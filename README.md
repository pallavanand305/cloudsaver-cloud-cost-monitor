# CloudSaver ? AWS & Azure Cost Waste Monitor for Indian Startups

A simple, India-first cloud cost waste monitor. It scans your AWS (or Azure) account, flags idle/oversized resources, and shows exactly how many **rupees** you can save ? with the exact fix.

Built for Indian startup CTOs/founders who don't need a $500/month FinOps tool.

## What it detects (AWS)
- **Idle EC2** (avg CPU < 3% over 14 days) and **underutilized EC2** (right-size candidates)
- **Stopped EC2 instances** lingering (attached EBS still costs money)
- **Unattached EBS volumes** + **old EBS snapshots** (> 90 days)
- **Unassociated Elastic IPs**
- **Idle load balancers** (no targets / 0 requests) and **possibly idle NAT Gateways**
- **Idle / underutilized RDS** (CPU + connections)
- **S3** buckets missing lifecycle policies (large Standard storage) and empty buckets
- **Cost Explorer** month-to-date spend + top services (when enabled)

**Azure (MVP/demo + basic live):** idle/stopped VMs, unattached managed disks, unassociated public IPs, oversized SQL/App Service (demo), old snapshots.

## How it works
- Uses cloud **read-only** APIs (`Describe/List/GetMetricStatistics` etc.). It never modifies resources.
- Estimates monthly savings in USD and converts to INR (configurable rate).
- Dashboard + JSON API + printable/PDF savings report + weekly email report.
- Runs in **DEMO_MODE** with realistic sample data (no cloud creds needed).

## Quick start (demo)
```powershell
cd cloudsaver-cloud-cost-monitor
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn app:app --reload --port 8000
```
Open http://localhost:8000 and click **Demo AWS** / **Demo Azure**.

## Connect real AWS (read-only)
1. Create an IAM user/role with the policy in `iam-policy-readonly.json` (read-only).
2. Configure credentials (`aws configure` or `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` in `.env`).
3. Edit `.env`:
   ```env
   CLOUD_PROVIDER=aws
   DEMO_MODE=false
   AWS_REGIONS=ap-south-1
   USD_TO_INR=84
   COMPANY_NAME=Acme Labs
   ```
4. Run the scan from the dashboard or: `python scan_cli.py --live --provider aws`

## Azure (live, basic)
Set `CLOUD_PROVIDER=azure`, `AZURE_SUBSCRIPTION_ID`, and authenticate (`az login` or service principal env vars). For full Azure coverage install the Azure SDKs listed in `azure_scanner.py`.

## Weekly "You can save ?X" email report
Set SMTP values in `.env` (`REPORT_TO`, `SMTP_HOST/PORT/USER/PASS/FROM`), then:
```powershell
python scan_cli.py --email --provider aws
```
Schedule weekly via Windows Task Scheduler (see `DEPLOY.md`) or the included GitHub Actions workflow (`.github/workflows/weekly-scan.yml`) with repo secrets.

## Reports & API
- `GET /` dashboard
- `POST /api/scan?demo=false&provider=aws` run scan (JSON)
- `GET /api/report` latest saved report
- `GET /report/print` printable savings report (Save as PDF)
- `POST /email-report` email the latest report
- `GET /health` health check

## Pricing model (suggested)
- **20% of verified monthly savings** (aligns incentives), or
- **?3,000??15,000/month** flat depending on cloud spend/size.

## Notes / honesty
- Savings are **estimates** based on observed utilization and public pricing; confirm before deleting/downsizing. Verify against the actual bill.
- The scanner is **read-only**; it never terminates or modifies resources.
- Deploy behind auth (VPN/SSO/basic auth) and prefer an IAM role over static keys. See `DEPLOY.md` and `SALES_KIT.md`.

## Project structure
```
app.py                 # FastAPI dashboard + API
scanner.py             # AWS scanning logic + demo data
azure_scanner.py       # Azure scanner (demo + basic live)
scan_cli.py            # CLI for cron/Task Scheduler
templates/             # Dashboard + printable report UI
static/                # Styles
iam-policy-readonly.json
SALES_KIT.md           # outreach + pricing
DEPLOY.md              # deploy/scheduling checklist
```
