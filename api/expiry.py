import logging
import os
from datetime import date, datetime, timedelta, timezone

import boto3

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
ses = boto3.client("ses")
log = logging.getLogger()

IST = timezone(timedelta(hours=5, minutes=30))
WHEN = {0: "today", 1: "tomorrow", 3: "in 3 days"}


def today_ist():
    return datetime.now(IST).date()


def build_alerts(rows, today):
    """Map each email address to the text of its digest."""
    members = {}
    for row in rows:
        if row["item_id"].startswith("member#") and row.get("email"):
            members.setdefault(row["user_id"], set()).add(row["email"])
    lines = {}
    for row in rows:
        if "expiry_date" not in row:
            continue
        days = (date.fromisoformat(row["expiry_date"]) - today).days
        if days not in WHEN:
            continue
        # a kitchen nobody has shared has no member rows
        for email in members.get(row["user_id"]) or filter(None, [row.get("email")]):
            lines.setdefault(email, []).append(f"- {row['item_name']}: expires {WHEN[days]}")
    return {email: "Use these soon:\n" + "\n".join(sorted(v)) for email, v in lines.items()}


def scan_all():
    # ponytail: full table scan, fine for a POC; add a date index if the table grows
    rows, kwargs = [], {}
    while True:
        page = table.scan(**kwargs)
        rows += page["Items"]
        if "LastEvaluatedKey" not in page:
            return rows
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def handler(event, context):
    sent = failed = 0
    for email, text in build_alerts(scan_all(), today_ist()).items():
        try:
            ses.send_email(
                Source=os.environ["SENDER_EMAIL"],
                Destination={"ToAddresses": [email]},
                Message={"Subject": {"Data": "ShelfSense: items expiring"}, "Body": {"Text": {"Data": text}}},
            )
            sent += 1
        except Exception:
            log.exception("alert email failed")  # no address in the log
            failed += 1
    log.info("expiry run", extra={"emails_sent": sent, "failed": failed, "version": os.environ.get("VERSION", "local")})
    return {"emails_sent": sent, "failed": failed}
