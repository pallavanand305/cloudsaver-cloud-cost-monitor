from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

# Azure scanner: works in demo mode without creds.
# For live mode, install: pip install azure-identity azure-mgmt-compute azure-mgmt-resource azure-mgmt-monitor azure-mgmt-costmanagement azure-mgmt-advisor
# and authenticate via `az login` or service principal env vars (AZURE_CLIENT_ID/TENANT_ID/SECRET).


def demo_azure_report(usd_to_inr: float = 84.0) -> dict[str, Any]:
    sample = [
        {"service":"Virtual Machines","resource_id":"vm-dev-api-01","region":"centralindia","issue":"Idle VM","detail":"Standard_B2s running with avg CPU 2.1% over 14 days.","monthly_savings_inr":round(24.82*usd_to_inr,2),"monthly_savings_usd":24.82,"severity":"high","fix":"Stop/deallocate if unused, or use auto-shutdown schedule for dev/test.","confidence":"high"},
        {"service":"Managed Disks","resource_id":"disk-old-jenkins-osdisk","region":"centralindia","issue":"Unattached managed disk","detail":"128 GB Premium SSD unattached.","monthly_savings_inr":round(19.71*usd_to_inr,2),"monthly_savings_usd":19.71,"severity":"high","fix":"Snapshot if needed, then delete the disk.","confidence":"high"},
        {"service":"Public IP","resource_id":"pip-staging-01","region":"centralindia","issue":"Unassociated Public IP","detail":"Static public IP not associated to any NIC/load balancer.","monthly_savings_inr":round(3.65*usd_to_inr,2),"monthly_savings_usd":3.65,"severity":"high","fix":"Delete the public IP if not needed.","confidence":"high"},
        {"service":"SQL Database","resource_id":"sql-prod-old / db-analytics","region":"centralindia","issue":"Underutilized SQL DB","detail":"S3 tier, avg DTU 8% over 14 days.","monthly_savings_inr":round(36.5*usd_to_inr,2),"monthly_savings_usd":36.5,"severity":"medium","fix":"Downgrade to S1/S0 or switch to serverless/vCore auto-pause for intermittent workloads.","confidence":"medium"},
        {"service":"App Service Plan","resource_id":"asp-staging-premium","region":"centralindia","issue":"Oversized App Service Plan","detail":"P1v3 plan with <10% CPU/memory; only 1 small app hosted.","monthly_savings_inr":round(58.4*usd_to_inr,2),"monthly_savings_usd":58.4,"severity":"medium","fix":"Move to P0v3/S1 or consolidate apps into a shared plan.","confidence":"medium"},
        {"service":"Snapshots","resource_id":"12 old snapshots","region":"centralindia","issue":"Old snapshots (>90 days)","detail":"12 snapshots totaling ~260 GB older than 90 days.","monthly_savings_inr":round(13.0*usd_to_inr,2),"monthly_savings_usd":13.0,"severity":"low","fix":"Review retention; delete snapshots no longer needed.","confidence":"medium"},
    ]
    total_usd = sum(f["monthly_savings_usd"] for f in sample)
    total_inr = sum(f["monthly_savings_inr"] for f in sample)
    by_service = {}
    for f in sample:
        by_service[f["service"]] = by_service.get(f["service"], 0) + f["monthly_savings_inr"]
    return {
        "provider": "azure",
        "account_id": "demo-subscription-0000",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "regions": ["centralindia"],
        "usd_to_inr": usd_to_inr,
        "total_monthly_savings_usd": round(total_usd, 2),
        "total_monthly_savings_inr": round(total_inr, 2),
        "annual_savings_inr": round(total_inr * 12, 2),
        "finding_count": len(sample),
        "by_service_inr": {k: round(v, 2) for k, v in sorted(by_service.items(), key=lambda x: -x[1])},
        "findings": sample,
        "errors": [],
        "billing": {"available": False, "note": "Azure Cost Management integration: add service principal + CostManagementReader role for live spend data."},
        "demo": True,
    }


def scan_azure(subscription_id: str, usd_to_inr: float = 84.0) -> dict[str, Any]:
    """Best-effort live Azure scan. Requires azure-* packages and credentials."""
    try:
        from azure.identity import DefaultAzureCredential
        from azure.mgmt.compute import ComputeManagementClient
        from azure.mgmt.resource import ResourceManagementClient
        from azure.mgmt.monitor import MonitorManagementClient
    except Exception as e:
        return {
            "provider": "azure",
            "account_id": subscription_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "regions": [],
            "usd_to_inr": usd_to_inr,
            "total_monthly_savings_usd": 0,
            "total_monthly_savings_inr": 0,
            "annual_savings_inr": 0,
            "finding_count": 0,
            "by_service_inr": {},
            "findings": [],
            "errors": [f"Azure SDK not installed. Run: pip install azure-identity azure-mgmt-compute azure-mgmt-resource azure-mgmt-monitor azure-mgmt-advisor. ({e})"],
            "billing": {"available": False},
            "demo": False,
        }

    cred = DefaultAzureCredential()
    compute = ComputeManagementClient(cred, subscription_id)
    resource = ResourceManagementClient(cred, subscription_id)
    monitor = MonitorManagementClient(cred, subscription_id)
    findings = []
    errors = []
    regions = set()

    # Unattached disks
    try:
        for disk in compute.disks.list():
            regions.add(disk.location)
            if (disk.disk_state == "Unattached") or (not disk.managed_by):
                size = float(disk.disk_size_gb or 0)
                sku = (disk.sku.name if disk.sku else "Standard_LRS")
                rate = 0.05 if "Standard" in sku else 0.15
                monthly_usd = size * rate
                findings.append({
                    "service":"Managed Disks","resource_id":disk.name,"region":disk.location,
                    "issue":"Unattached managed disk","detail":f"{int(size)} GB {sku} disk is unattached.",
                    "monthly_savings_inr":round(monthly_usd*usd_to_inr,2),"monthly_savings_usd":round(monthly_usd,2),
                    "severity":"high","fix":"Snapshot if needed, then delete the disk.","confidence":"high"
                })
    except Exception as e:
        errors.append(f"Disks: {e}")

    # Deallocated/stopped VMs and basic idle check
    try:
        for vm in compute.virtual_machines.list_all():
            regions.add(vm.location)
            # get instance view for power state
            try:
                iv = compute.virtual_machines.instance_view(resource_group_name=vm.id.split('/')[4], vm_name=vm.name)
                statuses = {s.code for s in (iv.statuses or [])}
                power = next((s for s in statuses if s.startswith("PowerState/")), "")
            except Exception:
                power = ""
            if power in ("PowerState/deallocated", "PowerState/stopped"):
                findings.append({
                    "service":"Virtual Machines","resource_id":vm.name,"region":vm.location,
                    "issue":"Stopped/deallocated VM with attached disks","detail":f"VM {vm.name} is {power.split('/')[-1]}. OS/data disks may still incur charges.",
                    "monthly_savings_inr":0,"monthly_savings_usd":0,"severity":"medium",
                    "fix":"If not needed, delete the VM and its unattached disks/NICs/public IPs.","confidence":"high"
                })
    except Exception as e:
        errors.append(f"VMs: {e}")

    # Unassociated public IPs
    try:
        net = __import__("azure.mgmt.network", fromlist=["NetworkManagementClient"]).NetworkManagementClient(cred, subscription_id)
        for ip in net.public_ip_addresses.list_all():
            regions.add(ip.location)
            if not ip.ip_configuration:
                monthly_usd = 3.65
                findings.append({
                    "service":"Public IP","resource_id":ip.name,"region":ip.location,
                    "issue":"Unassociated Public IP","detail":f"Public IP {ip.ip_address or ''} is not associated.",
                    "monthly_savings_inr":round(monthly_usd*usd_to_inr,2),"monthly_savings_usd":monthly_usd,
                    "severity":"high","fix":"Delete the public IP if not needed.","confidence":"high"
                })
    except Exception as e:
        errors.append(f"Public IPs: {e}")

    total_usd = sum(f["monthly_savings_usd"] for f in findings)
    total_inr = sum(f["monthly_savings_inr"] for f in findings)
    by_service = {}
    for f in findings:
        by_service[f["service"]] = by_service.get(f["service"], 0) + f["monthly_savings_inr"]
    return {
        "provider": "azure",
        "account_id": subscription_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "regions": sorted(regions) or ["centralindia"],
        "usd_to_inr": usd_to_inr,
        "total_monthly_savings_usd": round(total_usd, 2),
        "total_monthly_savings_inr": round(total_inr, 2),
        "annual_savings_inr": round(total_inr * 12, 2),
        "finding_count": len(findings),
        "by_service_inr": {k: round(v, 2) for k, v in sorted(by_service.items(), key=lambda x: -x[1])},
        "findings": sorted(findings, key=lambda x: -x["monthly_savings_inr"]),
        "errors": errors,
        "billing": {"available": False, "note": "Add azure-mgmt-costmanagement + CostManagementReader for live spend."},
        "demo": False,
    }
