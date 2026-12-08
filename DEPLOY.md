# Deploy / Run in Production

## Option A: Run locally (simplest for first customers)
Use for demos and manual weekly scans.
```powershell
cd C:\Users\palla\aws-cost-saver
.\.venv\Scripts\Activate.ps1
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

## Option B: Windows Task Scheduler (weekly report)
1. Edit `.env` with SMTP + REPORT_TO.
2. Create a scheduled task (weekly, Monday 9:00 IST):
   - Program: `C:\Users\palla\aws-cost-saver\.venv\Scripts\python.exe`
   - Args: `scan_cli.py --email`
   - Start in: `C:\Users\palla\aws-cost-saver`

## Option C: Small Linux VM (EC2/Lightsail) for a hosted dashboard
```bash
sudo apt update && sudo apt install -y python3-venv
git clone <your-repo> cloudsaver && cd cloudsaver
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # set DEMO_MODE=false, regions, SMTP
uvicorn app:app --host 0.0.0.0 --port 8000
```
Put behind nginx + HTTPS + basic auth (or VPN). Use an IAM role with the read-only policy instead of static keys.

## Production checklist
- [ ] DEMO_MODE=false
- [ ] IAM role/user uses `iam-policy-readonly.json` (least privilege)
- [ ] Dashboard behind auth (basic auth / VPN / SSO) ? do NOT expose publicly
- [ ] SMTP configured; test with `python scan_cli.py --demo --email`
- [ ] Weekly schedule set (Task Scheduler / cron)
- [ ] Verify numbers against a real bill before claiming "verified savings"
- [ ] For Azure: add AZURE_SUBSCRIPTION_ID + `az login` / service principal creds and use `azure_scanner.py`
