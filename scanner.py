from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


USD_TO_INR_DEFAULT = 84.0


@dataclass
class Finding:
    service: str
    resource_id: str
    region: str
    issue: str
    detail: str
    monthly_savings_inr: float
    monthly_savings_usd: float
    severity: str
    fix: str
    confidence: str = "medium"  # low/medium/high

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.service,
            "resource_id": self.resource_id,
            "region": self.region,
            "issue": self.issue,
            "detail": self.detail,
            "monthly_savings_inr": round(self.monthly_savings_inr, 2),
            "monthly_savings_usd": round(self.monthly_savings_usd, 2),
            "severity": self.severity,
            "fix": self.fix,
            "confidence": self.confidence,
        }


class AWSScanner:
    def __init__(self, regions: list[str], usd_to_inr: float):
        self.regions = regions
        self.usd_to_inr = usd_to_inr
        self.cfg = Config(retries={"max_attempts": 5, "mode": "standard"})

    def _session(self) -> boto3.Session:
        # Uses env vars / shared config / instance role automatically.
        return boto3.Session()

    def scan_all(self) -> dict[str, Any]:
        findings: list[Finding] = []
        errors: list[str] = []
        account_id = None
        try:
            ident = self._session().client("sts", config=self.cfg).get_caller_identity()
            account_id = ident.get("Account")
        except (BotoCoreError, ClientError) as e:
            errors.append(f"STS: {e}")

        for region in self.regions:
            for name, fn in [("EC2", self.scan_ec2), ("EBS", self.scan_ebs), ("EIP", self.scan_eip),
                             ("RDS", self.scan_rds), ("ELB", self.scan_elb), ("NAT", self.scan_nat)]:
                try:
                    findings.extend(fn(region))
                except (BotoCoreError, ClientError) as e:
                    errors.append(f"{region} {name}: {e}")
        try:
            findings.extend(self.scan_s3())
        except (BotoCoreError, ClientError) as e:
            errors.append(f"S3: {e}")

        billing = {}
        try:
            billing = self.scan_cost_explorer()
        except (BotoCoreError, ClientError) as e:
            errors.append(f"CostExplorer: {e}")
            billing = {"available": False, "note": "Cost Explorer not accessible. Add ce:GetCostAndUsage permission."}

        total_usd = sum(f.monthly_savings_usd for f in findings)
        total_inr = sum(f.monthly_savings_inr for f in findings)
        by_service: dict[str, float] = {}
        for f in findings:
            by_service[f.service] = by_service.get(f.service, 0) + f.monthly_savings_inr
        return {
            "provider": "aws",
            "account_id": account_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "regions": self.regions,
            "usd_to_inr": self.usd_to_inr,
            "total_monthly_savings_usd": round(total_usd, 2),
            "total_monthly_savings_inr": round(total_inr, 2),
            "annual_savings_inr": round(total_inr * 12, 2),
            "finding_count": len(findings),
            "by_service_inr": {k: round(v, 2) for k, v in sorted(by_service.items(), key=lambda x: -x[1])},
            "findings": [f.to_dict() for f in sorted(findings, key=lambda x: -x.monthly_savings_inr)],
            "errors": errors,
            "billing": billing,
        }

    def _cw(self, region: str):
        return self._session().client("cloudwatch", region_name=region, config=self.cfg)

    def _ec2(self, region: str):
        return self._session().client("ec2", region_name=region, config=self.cfg)

    def _rds(self, region: str):
        return self._session().client("rds", region_name=region, config=self.cfg)

    def _elb(self, region: str):
        return self._session().client("elbv2", region_name=region, config=self.cfg)

    def _s3(self):
        return self._session().client("s3", config=self.cfg)

    def _avg_metric(self, region: str, namespace: str, metric: str, dim_name: str, dim_value: str, days: int = 14, stat: str = "Average") -> float | None:
        cw = self._cw(region)
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        resp = cw.get_metric_statistics(
            Namespace=namespace, MetricName=metric,
            Dimensions=[{"Name": dim_name, "Value": dim_value}],
            StartTime=start, EndTime=end, Period=86400, Statistics=[stat],
        )
        points = resp.get("Datapoints", [])
        if not points:
            return None
        return sum(p[stat] for p in points) / len(points)

    def _sum_metric(self, region: str, namespace: str, metric: str, dim_name: str, dim_value: str, days: int = 14, stat: str = "Sum") -> float | None:
        cw = self._cw(region)
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=days)
        resp = cw.get_metric_statistics(
            Namespace=namespace, MetricName=metric,
            Dimensions=[{"Name": dim_name, "Value": dim_value}],
            StartTime=start, EndTime=end, Period=86400, Statistics=[stat],
        )
        points = resp.get("Datapoints", [])
        if not points:
            return None
        return sum(p[stat] for p in points)

    def _ec2_monthly_usd(self, instance_type: str) -> float:
        hourly = {
            "t2.micro": 0.0146, "t2.small": 0.0292, "t2.medium": 0.0584, "t2.large": 0.1168,
            "t3.micro": 0.0104, "t3.small": 0.0208, "t3.medium": 0.0416, "t3.large": 0.0832, "t3.xlarge": 0.1664, "t3.2xlarge": 0.3328,
            "t3a.micro": 0.0094, "t3a.small": 0.0188, "t3a.medium": 0.0376, "t3a.large": 0.0752, "t3a.xlarge": 0.1504,
            "t4g.micro": 0.0084, "t4g.small": 0.0168, "t4g.medium": 0.0336, "t4g.large": 0.0672,
            "m5.large": 0.096, "m5.xlarge": 0.192, "m5.2xlarge": 0.384,
            "m6i.large": 0.096, "m6i.xlarge": 0.192, "m6g.large": 0.077, "m6g.xlarge": 0.154,
            "c5.large": 0.085, "c5.xlarge": 0.17, "c6i.large": 0.085, "c6g.large": 0.068,
            "r5.large": 0.126, "r5.xlarge": 0.252, "r6g.large": 0.101,
        }
        if instance_type in hourly:
            return hourly[instance_type] * 730
        family = instance_type.split(".")[0]
        family_hourly = {"t2": 0.03, "t3": 0.04, "t3a": 0.035, "t4g": 0.03, "m5": 0.12, "m6i": 0.12, "m6g": 0.1, "c5": 0.1, "c6i": 0.1, "c6g": 0.08, "r5": 0.15, "r6g": 0.12}
        return family_hourly.get(family, 0.08) * 730

    def scan_ec2(self, region: str) -> list[Finding]:
        ec2 = self._ec2(region)
        findings: list[Finding] = []
        reservations = ec2.describe_instances().get("Reservations", [])
        for res in reservations:
            for inst in res.get("Instances", []):
                state = inst.get("State", {}).get("Name")
                iid = inst["InstanceId"]
                itype = inst.get("InstanceType", "unknown")
                name = next((t["Value"] for t in inst.get("Tags", []) if t.get("Key") == "Name"), "")
                label = f"{iid}" + (f" ({name})" if name else "")
                if state == "stopped":
                    launch = inst.get("LaunchTime")
                    age_days = (datetime.now(timezone.utc) - launch).days if launch else None
                    if age_days is None or age_days >= 7:
                        findings.append(Finding(
                            service="EC2", resource_id=label, region=region,
                            issue="Stopped instance lingering",
                            detail=f"{itype} stopped for {age_days if age_days is not None else 'unknown'} days. Attached EBS still costs money.",
                            monthly_savings_inr=0, monthly_savings_usd=0, severity="medium",
                            fix="Confirm if needed. If not, terminate the instance and delete unattached volumes/snapshots.",
                            confidence="high"
                        ))
                    continue
                if state != "running":
                    continue
                avg_cpu = self._avg_metric(region, "AWS/EC2", "CPUUtilization", "InstanceId", iid, days=14)
                monthly_usd = self._ec2_monthly_usd(itype)
                if avg_cpu is None:
                    findings.append(Finding(
                        service="EC2", resource_id=label, region=region,
                        issue="No CPU metrics (possible idle/agent issue)",
                        detail=f"{itype} is running but CloudWatch CPU data is missing for 14 days.",
                        monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                        severity="medium",
                        fix="Verify the workload is real. If unused, stop or terminate. If used, ensure CloudWatch agent/metrics are enabled.",
                        confidence="low"
                    ))
                elif avg_cpu < 3.0:
                    findings.append(Finding(
                        service="EC2", resource_id=label, region=region,
                        issue="Idle EC2 instance",
                        detail=f"{itype} running with avg CPU {avg_cpu:.2f}% over 14 days.",
                        monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                        severity="high",
                        fix="Stop/terminate if unused, or schedule downtime (e.g., stop nights/weekends) for non-prod.",
                        confidence="high"
                    ))
                elif avg_cpu < 15.0:
                    savings_usd = monthly_usd * 0.5
                    findings.append(Finding(
                        service="EC2", resource_id=label, region=region,
                        issue="Underutilized EC2 (right-size candidate)",
                        detail=f"{itype} running with avg CPU {avg_cpu:.2f}% over 14 days.",
                        monthly_savings_inr=savings_usd * self.usd_to_inr, monthly_savings_usd=savings_usd,
                        severity="medium",
                        fix="Downsize one instance step (e.g., xlarge->large) or move to Graviton/burstable after validating memory/network.",
                        confidence="medium"
                    ))
        return findings

    def scan_ebs(self, region: str) -> list[Finding]:
        ec2 = self._ec2(region)
        findings: list[Finding] = []
        vols = ec2.describe_volumes().get("Volumes", [])
        gb_rate = {"gp2": 0.0912, "gp3": 0.08, "io1": 0.125, "io2": 0.125, "st1": 0.045, "sc1": 0.015, "standard": 0.05}
        for v in vols:
            vid = v["VolumeId"]
            state = v.get("State")
            vtype = v.get("VolumeType", "gp2")
            size = float(v.get("Size", 0))
            monthly_usd = size * gb_rate.get(vtype, 0.09)
            name = next((t["Value"] for t in v.get("Tags", []) if t.get("Key") == "Name"), "")
            label = f"{vid}" + (f" ({name})" if name else "")
            if state == "available":
                findings.append(Finding(
                    service="EBS", resource_id=label, region=region,
                    issue="Unattached EBS volume",
                    detail=f"{size:.0f} GB {vtype} volume is not attached to any instance.",
                    monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                    severity="high", fix="Snapshot if needed for backup, then delete the volume.", confidence="high"
                ))
        snaps = ec2.describe_snapshots(OwnerIds=["self"]).get("Snapshots", [])
        cutoff = datetime.now(timezone.utc) - timedelta(days=90)
        old = [s for s in snaps if s.get("StartTime") and s["StartTime"] < cutoff]
        if old:
            total_gb = sum(float(s.get("VolumeSize", 0)) for s in old)
            monthly_usd = total_gb * 0.05
            findings.append(Finding(
                service="EBS Snapshot", resource_id=f"{len(old)} snapshots", region=region,
                issue="Old EBS snapshots (>90 days)",
                detail=f"{len(old)} snapshots totaling ~{total_gb:.0f} GB are older than 90 days.",
                monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                severity="low", fix="Review retention policy; delete snapshots no longer needed or move to archive tier.", confidence="medium"
            ))
        return findings

    def scan_eip(self, region: str) -> list[Finding]:
        ec2 = self._ec2(region)
        findings: list[Finding] = []
        for a in ec2.describe_addresses().get("Addresses", []):
            if not a.get("AssociationId"):
                alloc = a.get("AllocationId") or a.get("PublicIp", "eip")
                monthly_usd = 0.005 * 730
                findings.append(Finding(
                    service="EIP", resource_id=alloc, region=region,
                    issue="Unassociated Elastic IP",
                    detail=f"Public IP {a.get('PublicIp','')} is allocated but not attached to a running instance.",
                    monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                    severity="high", fix="Release the Elastic IP if not needed, or associate it with the intended resource.", confidence="high"
                ))
        return findings

    def scan_elb(self, region: str) -> list[Finding]:
        elb = self._elb(region)
        findings: list[Finding] = []
        lbs = elb.describe_load_balancers().get("LoadBalancers", [])
        for lb in lbs:
            arn = lb.get("LoadBalancerArn", "")
            name = lb.get("LoadBalancerName", arn.split("/")[-1])
            lb_type = lb.get("Type", "application")
            # check target groups
            tgs = elb.describe_target_groups(LoadBalancerArn=arn).get("TargetGroups", []) if arn else []
            empty = True
            for tg in tgs:
                health = elb.describe_target_health(TargetGroupArn=tg["TargetGroupArn"]).get("TargetHealthDescriptions", [])
                if any(h.get("TargetHealth", {}).get("State") in ("healthy", "initial", "unhealthy") for h in health):
                    # has registered targets; check if any healthy
                    if any(h.get("TargetHealth", {}).get("State") == "healthy" for h in health):
                        empty = False
                        break
                    # registered but none healthy - still waste
                    empty = True
                else:
                    # no registered targets
                    pass
            # also detect via request count
            dim_value = arn.split("loadbalancer/")[-1] if "loadbalancer/" in arn else ""
            req = self._sum_metric(region, "AWS/ApplicationELB", "RequestCount", "LoadBalancer", dim_value, days=7) if dim_value and lb_type == "application" else None
            monthly_usd = 0.0225 * 730 if lb_type == "application" else 0.0225 * 730
            if (not tgs) or (tgs and all(len(elb.describe_target_health(TargetGroupArn=tg["TargetGroupArn"]).get("TargetHealthDescriptions", [])) == 0 for tg in tgs)):
                findings.append(Finding(
                    service="ALB", resource_id=name, region=region,
                    issue="Load balancer with no targets",
                    detail=f"{lb_type} load balancer '{name}' has no registered targets.",
                    monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                    severity="high", fix="Delete the load balancer if unused. Also remove orphan target groups and listeners.", confidence="high"
                ))
            elif req is not None and req == 0:
                findings.append(Finding(
                    service="ALB", resource_id=name, region=region,
                    issue="Idle load balancer (0 requests)",
                    detail=f"{lb_type} load balancer '{name}' received 0 requests in the last 7 days.",
                    monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                    severity="medium", fix="Confirm no traffic is expected. If unused, delete the load balancer.", confidence="medium"
                ))
        return findings

    def scan_nat(self, region: str) -> list[Finding]:
        ec2 = self._ec2(region)
        findings: list[Finding] = []
        nats = ec2.describe_nat_gateways(Filters=[{"Name": "state", "Values": ["available"]}]).get("NatGateways", [])
        for nat in nats:
            nid = nat.get("NatGatewayId", "nat")
            name = next((t["Value"] for t in nat.get("Tags", []) if t.get("Key") == "Name"), "")
            label = f"{nid}" + (f" ({name})" if name else "")
            # NAT GW is ~$0.048/hr + data; flag for review if bytes are very low
            bytes_out = self._sum_metric(region, "AWS/NATGateway", "BytesOutToDestination", "NatGatewayId", nid, days=7)
            monthly_usd = 0.048 * 730
            if bytes_out is not None and bytes_out < 1_000_000:  # <1MB in 7 days
                findings.append(Finding(
                    service="NAT Gateway", resource_id=label, region=region,
                    issue="Possibly idle NAT Gateway",
                    detail=f"NAT Gateway processed <1MB outbound in 7 days but costs ~${monthly_usd:.0f}/mo base.",
                    monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                    severity="medium", fix="If no private-subnet egress is needed, delete the NAT Gateway and use a NAT instance or VPC endpoints.", confidence="medium"
                ))
        return findings

    def scan_rds(self, region: str) -> list[Finding]:
        rds = self._rds(region)
        findings: list[Finding] = []
        dbs = rds.describe_db_instances().get("DBInstances", [])
        rds_monthly = {
            "db.t3.micro": 0.017 * 730, "db.t3.small": 0.034 * 730, "db.t3.medium": 0.068 * 730,
            "db.t4g.micro": 0.016 * 730, "db.t4g.small": 0.032 * 730, "db.t4g.medium": 0.064 * 730, "db.t4g.large": 0.129 * 730,
            "db.m5.large": 0.171 * 730, "db.m5.xlarge": 0.342 * 730, "db.r5.large": 0.24 * 730,
            "db.m6g.large": 0.152 * 730, "db.r6g.large": 0.214 * 730,
        }
        for db in dbs:
            dbid = db["DBInstanceIdentifier"]
            cls = db.get("DBInstanceClass", "unknown")
            status = db.get("DBInstanceStatus", "")
            multi_az = db.get("MultiAZ", False)
            monthly_usd = rds_monthly.get(cls, 0.1 * 730) * (2 if multi_az else 1)
            if status != "available":
                continue
            avg_cpu = self._avg_metric(region, "AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", dbid, days=14)
            avg_conn = self._avg_metric(region, "AWS/RDS", "DatabaseConnections", "DBInstanceIdentifier", dbid, days=14)
            if avg_cpu is not None and avg_cpu < 5.0 and (avg_conn is None or avg_conn < 1.0):
                findings.append(Finding(
                    service="RDS", resource_id=dbid, region=region,
                    issue="Idle RDS instance",
                    detail=f"{cls} ({'Multi-AZ' if multi_az else 'Single-AZ'}) avg CPU {avg_cpu:.2f}%, avg connections {0 if avg_conn is None else avg_conn:.2f} over 14 days.",
                    monthly_savings_inr=monthly_usd * self.usd_to_inr, monthly_savings_usd=monthly_usd,
                    severity="high", fix="Snapshot and delete if unused. For dev/staging, stop during off-hours (automate; RDS auto-restarts after 7 days).", confidence="high"
                ))
            elif avg_cpu is not None and avg_cpu < 20.0:
                savings_usd = monthly_usd * 0.5
                findings.append(Finding(
                    service="RDS", resource_id=dbid, region=region,
                    issue="Underutilized RDS (right-size candidate)",
                    detail=f"{cls} avg CPU {avg_cpu:.2f}% over 14 days.",
                    monthly_savings_inr=savings_usd * self.usd_to_inr, monthly_savings_usd=savings_usd,
                    severity="medium", fix="Downsize instance class or move to Graviton (db.t4g/m6g/r6g) for better price-performance.", confidence="medium"
                ))
        return findings

    def scan_s3(self) -> list[Finding]:
        s3 = self._s3()
        findings: list[Finding] = []
        buckets = s3.list_buckets().get("Buckets", [])
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=30)
        for b in buckets:
            name = b["Name"]
            try:
                loc = s3.get_bucket_location(Bucket=name).get("LocationConstraint") or "us-east-1"
            except (BotoCoreError, ClientError):
                loc = "us-east-1"
            region = "us-east-1" if loc == "us-east-1" else loc
            cw_reg = self._session().client("cloudwatch", region_name=region, config=self.cfg)
            try:
                size_resp = cw_reg.get_metric_statistics(
                    Namespace="AWS/S3", MetricName="BucketSizeBytes",
                    Dimensions=[{"Name": "BucketName", "Value": name}, {"Name": "StorageType", "Value": "StandardStorage"}],
                    StartTime=start, EndTime=end, Period=86400, Statistics=["Average"],
                )
                pts = size_resp.get("Datapoints", [])
                size_bytes = max((p["Average"] for p in pts), default=0)
            except (BotoCoreError, ClientError):
                size_bytes = 0
            size_gb = size_bytes / (1024 ** 3)
            has_lifecycle = True
            try:
                s3.get_bucket_lifecycle_configuration(Bucket=name)
            except ClientError as e:
                code = e.response.get("Error", {}).get("Code", "")
                if code in ("NoSuchLifecycleConfiguration", "NoSuchLifecycle"):
                    has_lifecycle = False
            except BotoCoreError:
                has_lifecycle = True
            if size_gb > 50 and not has_lifecycle:
                savings_usd = size_gb * 0.30 * 0.015
                findings.append(Finding(
                    service="S3", resource_id=name, region=region,
                    issue="Large bucket without lifecycle policy",
                    detail=f"~{size_gb:.1f} GB in Standard storage with no lifecycle rules.",
                    monthly_savings_inr=savings_usd * self.usd_to_inr, monthly_savings_usd=savings_usd,
                    severity="medium", fix="Add lifecycle rule: transition to Standard-IA after 30 days and Glacier/Deep Archive after 90+ days for cold data.", confidence="medium"
                ))
            if 0 <= size_gb < 0.001:
                try:
                    count_resp = cw_reg.get_metric_statistics(
                        Namespace="AWS/S3", MetricName="NumberOfObjects",
                        Dimensions=[{"Name": "BucketName", "Value": name}, {"Name": "StorageType", "Value": "AllStorageTypes"}],
                        StartTime=start, EndTime=end, Period=86400, Statistics=["Average"],
                    )
                    cpts = count_resp.get("Datapoints", [])
                    objects = max((p["Average"] for p in cpts), default=-1)
                except (BotoCoreError, ClientError):
                    objects = -1
                if objects == 0:
                    findings.append(Finding(
                        service="S3", resource_id=name, region=region,
                        issue="Empty S3 bucket",
                        detail="Bucket appears empty (0 objects). May be unused.",
                        monthly_savings_inr=0, monthly_savings_usd=0, severity="low",
                        fix="Confirm it's not needed (e.g., for future deploys/log targets) then delete.", confidence="medium"
                    ))
        return findings

    def scan_cost_explorer(self) -> dict[str, Any]:
        # Cost Explorer API is global (us-east-1)
        ce = self._session().client("ce", region_name="us-east-1", config=self.cfg)
        today = datetime.now(timezone.utc).date()
        start = today.replace(day=1).isoformat()
        end = today.isoformat()
        # month-to-date
        mtd = ce.get_cost_and_usage(
            TimePeriod={"Start": start, "End": end},
            Granularity="MONTHLY",
            Metrics=["UnblendedCost"],
        )
        mtd_usd = 0.0
        for r in mtd.get("ResultsByTime", []):
            mtd_usd += float(r.get("Total", {}).get("UnblendedCost", {}).get("Amount", 0))
        # last 30 days by service
        last30_start = (today - timedelta(days=30)).isoformat()
        by_svc = ce.get_cost_and_usage(
            TimePeriod={"Start": last30_start, "End": end},
            Granularity="MONTHLY",
            Metrics=["UnblendedCost"],
            GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
        )
        services = []
        for r in by_svc.get("ResultsByTime", []):
            for g in r.get("Groups", []):
                amt = float(g.get("Metrics", {}).get("UnblendedCost", {}).get("Amount", 0))
                if amt > 0.5:
                    services.append({"service": g["Keys"][0], "usd": round(amt, 2), "inr": round(amt * self.usd_to_inr, 2)})
        services.sort(key=lambda x: -x["usd"])
        # daily trend (last 14 days)
        d_start = (today - timedelta(days=14)).isoformat()
        daily = ce.get_cost_and_usage(
            TimePeriod={"Start": d_start, "End": end},
            Granularity="DAILY",
            Metrics=["UnblendedCost"],
        )
        trend = []
        for r in daily.get("ResultsByTime", []):
            amt = float(r.get("Total", {}).get("UnblendedCost", {}).get("Amount", 0))
            trend.append({"date": r["TimePeriod"]["Start"], "usd": round(amt, 2), "inr": round(amt * self.usd_to_inr, 2)})
        return {
            "available": True,
            "mtd_usd": round(mtd_usd, 2),
            "mtd_inr": round(mtd_usd * self.usd_to_inr, 2),
            "last_30d_by_service": services[:10],
            "daily_trend": trend,
            "currency_note": f"Converted at 1 USD = INR {self.usd_to_inr}",
        }


def demo_report(regions: list[str], usd_to_inr: float) -> dict[str, Any]:
    # Realistic sample so the product demos without AWS creds.
    sample = [
        Finding("EC2","i-0a12bc34d56e78901 (staging-api)","ap-south-1","Idle EC2 instance","t3.medium running with avg CPU 1.8% over 14 days.", 2550, 30.37, "high","Stop/terminate if unused, or schedule downtime for non-prod.", "high"),
        Finding("EC2","i-0be98fa76c54d3210 (old-jenkins)","ap-south-1","Idle EC2 instance","m5.large running with avg CPU 0.9% over 14 days.", 5880, 70.0, "high","Terminate and move CI to on-demand runners or a smaller spot instance.", "high"),
        Finding("EC2","i-0c111122223333444 (worker)","ap-south-1","Underutilized EC2 (right-size candidate)","t3.xlarge running with avg CPU 9.4% over 14 days.", 5107, 60.8, "medium","Downsize to t3.large or t3a.large after validating memory/network.", "medium"),
        Finding("EBS","vol-0abc1234def567890","ap-south-1","Unattached EBS volume","120 GB gp3 volume is not attached to any instance.", 806, 9.6, "high","Snapshot if needed for backup, then delete the volume.", "high"),
        Finding("EBS","vol-0099aa88bb77cc66d","ap-south-1","Unattached EBS volume","50 GB gp2 volume is not attached to any instance.", 383, 4.56, "high","Snapshot if needed for backup, then delete the volume.", "high"),
        Finding("EIP","eipalloc-0a1b2c3d4e5f6a7b","ap-south-1","Unassociated Elastic IP","Public IP 13.234.10.55 is allocated but not attached to a running instance.", 307, 3.65, "high","Release the Elastic IP if not needed.", "high"),
        Finding("RDS","prod-postgres-old","ap-south-1","Underutilized RDS (right-size candidate)","db.m5.large avg CPU 12.3% over 14 days.", 5243, 62.42, "medium","Downsize to db.t4g.large or db.m6g.large (Graviton) for ~30-40% better price.", "medium"),
        Finding("ALB","staging-lb","ap-south-1","Load balancer with no targets","application load balancer 'staging-lb' has no registered targets.", 1381, 16.43, "high","Delete the load balancer if unused. Also remove orphan target groups and listeners.", "high"),
        Finding("NAT Gateway","nat-0a9b8c7d6e5f4a3b2 (old-vpc)","ap-south-1","Possibly idle NAT Gateway","NAT Gateway processed <1MB outbound in 7 days but costs ~$35/mo base.", 2943, 35.04, "medium","If no private-subnet egress is needed, delete the NAT Gateway or use VPC endpoints.", "medium"),
        Finding("S3","acme-app-logs","ap-south-1","Large bucket without lifecycle policy","~420.0 GB in Standard storage with no lifecycle rules.", 159, 1.89, "medium","Add lifecycle rule: transition to Standard-IA after 30 days, Glacier after 90 days.", "medium"),
        Finding("EBS Snapshot","14 snapshots","ap-south-1","Old EBS snapshots (>90 days)","14 snapshots totaling ~380 GB are older than 90 days.", 1596, 19.0, "low","Review retention policy; delete snapshots no longer needed.", "medium"),
    ]
    for f in sample:
        f.monthly_savings_inr = round(f.monthly_savings_usd * usd_to_inr, 2)
    total_usd = sum(f.monthly_savings_usd for f in sample)
    total_inr = sum(f.monthly_savings_inr for f in sample)
    by_service: dict[str, float] = {}
    for f in sample:
        by_service[f.service] = by_service.get(f.service, 0) + f.monthly_savings_inr

    billing = {
        "available": True,
        "mtd_usd": 842.50,
        "mtd_inr": round(842.50 * usd_to_inr, 2),
        "last_30d_by_service": [
            {"service": "Amazon Elastic Compute Cloud", "usd": 410.20, "inr": round(410.20 * usd_to_inr, 2)},
            {"service": "Amazon RDS", "usd": 186.40, "inr": round(186.40 * usd_to_inr, 2)},
            {"service": "Amazon S3", "usd": 62.10, "inr": round(62.10 * usd_to_inr, 2)},
            {"service": "Amazon VPC (NAT/transfer)", "usd": 58.30, "inr": round(58.30 * usd_to_inr, 2)},
            {"service": "Elastic Load Balancing", "usd": 44.80, "inr": round(44.80 * usd_to_inr, 2)},
            {"service": "CloudWatch", "usd": 18.70, "inr": round(18.70 * usd_to_inr, 2)},
            {"service": "Others", "usd": 62.00, "inr": round(62.00 * usd_to_inr, 2)},
        ],
        "daily_trend": [
            {"date": (datetime.now(timezone.utc).date() - timedelta(days=13-i)).isoformat(),
             "usd": v, "inr": round(v * usd_to_inr, 2)}
            for i, v in enumerate([24.1,25.3,23.8,27.2,26.5,28.1,29.0,27.4,26.8,28.9,30.2,27.6,26.1,28.4])
        ],
        "currency_note": f"Converted at 1 USD = INR {usd_to_inr}",
    }

    return {
        "provider": "aws",
        "account_id": "123456789012 (demo)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "regions": regions,
        "usd_to_inr": usd_to_inr,
        "total_monthly_savings_usd": round(total_usd, 2),
        "total_monthly_savings_inr": round(total_inr, 2),
        "annual_savings_inr": round(total_inr * 12, 2),
        "finding_count": len(sample),
        "by_service_inr": {k: round(v, 2) for k, v in sorted(by_service.items(), key=lambda x: -x[1])},
        "findings": [f.to_dict() for f in sample],
        "errors": [],
        "billing": billing,
        "demo": True,
    }
