# Sales Kit - CloudSaver

## Ideal customer
- Indian startup (seed to Series B) spending ?50k??10L/month on AWS.
- No dedicated FinOps; infra managed by CTO/founding engineer.
- Buyer: CTO / Founder / Head of Engineering. Reach on LinkedIn, Twitter/X, startup Slack/WhatsApp groups.

## The offer (lead magnet)
**Free 10-minute AWS Waste Scan (read-only).**
Deliverable: a PDF report showing ?You can save ?X/month on AWS? with exact fixes per resource. No access to modify anything.

## Pricing
- Option A (align incentives): **20% of verified monthly savings** for 2 months, then ?5,000/month.
- Option B (flat): **?3,000/month** (<?1L AWS spend), **?7,000/month** (?1L??5L), **?15,000/month** (?5L+).
- One-time cleanup: **?15,000??40,000** for audit + fixing with the team.

## LinkedIn DM (connection request / first message)
Hi <Name> ? I built a small tool for Indian startups that scans AWS for idle/oversized resources and shows savings in ? (not $).

I can run a free read-only scan on <Company>'s AWS and send a 1-page report: ?You can save ?X/month? + exact fixes. Takes 10 min, no access to change anything.

Worth it? If yes, I?ll share a read-only IAM policy.

## LinkedIn post
Indian startups leak money on AWS silently.

Common wastes I see:
- idle EC2s (staging/old Jenkins) running 24x7
- unattached EBS volumes after instance termination
- Elastic IPs not attached
- oversized RDS on default instance sizes
- S3 buckets with no lifecycle rules

I built CloudSaver ? a read-only AWS scan that gives a simple report: ?You can save ?X/month? with the exact fix per resource. Built for India (?, ap-south-1), not a $500/mo FinOps tool.

I?m offering a free scan for 5 startups this week. Comment ?SCAN? or DM me and I?ll send the read-only setup.

## Follow-up after scan
Subject: <Company> AWS scan ? ?X/month potential savings

Hi <Name>,

Ran the read-only scan on <account/region>. Found <N> issues worth ~?X/month (?Y/year).

Top 3 quick wins:
1. <resource> ? <issue> ? save ?X/mo ? fix: <fix>
2. ...
3. ...

Attached is the full report with exact fixes. Want me to walk your engineer through applying these (30 min)? I can also set up a weekly ?You can save ?X? report.

## Objection handling
- ?We already use Cost Explorer.? -> Cost Explorer shows spend; this shows *what to change* (idle/unused/right-size) with ? impact per resource.
- ?Security concern.? -> Read-only IAM policy (Describe/List/GetMetrics only). No write actions. Can run in your own VPC.
- ?Savings are estimates.? -> Correct ? we mark confidence and verify against the bill after changes. Pricing can be % of verified savings.
- ?Too small.? -> Even ?20k/month = ?2.4L/year; setup takes 10 minutes.
