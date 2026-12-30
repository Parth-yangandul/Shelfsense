import json
import logging
import os
import time
import uuid
from datetime import date, datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
log = logging.getLogger()
VERSION = os.environ.get("VERSION", "local")

FIELDS = ("item_name", "expiry_date", "quantity")


def reply(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def clean(raw, require):
    """Return validated fields, or raise ValueError with a message safe to show."""
    try:
        data = json.loads(raw or "")
    except json.JSONDecodeError:
        raise ValueError("body must be JSON")
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")
    out = {}
    for field in FIELDS:
        if field not in data:
            continue
        value = data[field]
        if not isinstance(value, str) or len(value) > 100:
            raise ValueError(f"{field} must be text up to 100 characters")
        out[field] = value.strip()
    missing = [f for f in require if not out.get(f)]
    if missing:
        raise ValueError(f"missing: {', '.join(missing)}")
    if "item_name" in out and not out["item_name"]:
        raise ValueError("item_name cannot be empty")
    if "expiry_date" in out:
        try:
            date.fromisoformat(out["expiry_date"])
        except ValueError:
            raise ValueError("expiry_date must be YYYY-MM-DD")
    if not out:
        raise ValueError("no fields to change")
    return out


def items_request(event):
    claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
    user = claims["sub"]  # never taken from the request
    route = event["routeKey"]
    item_id = (event.get("pathParameters") or {}).get("id")
    key = {"user_id": user, "item_id": item_id}
    try:
        if route == "GET /items":
            rows, kwargs = [], {"KeyConditionExpression": Key("user_id").eq(user)}
            while True:
                page = table.query(**kwargs)
                rows += page["Items"]
                if "LastEvaluatedKey" not in page:
                    return reply(200, rows)
                kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        if route == "POST /items":
            fields = clean(event.get("body"), require=("item_name", "expiry_date"))
            item = {
                "quantity": "",
                **fields,
                "user_id": user,
                "item_id": str(uuid.uuid4()),
                "email": claims.get("email", ""),
                "added_on": datetime.now(timezone.utc).date().isoformat(),
            }
            table.put_item(Item=item)
            return reply(201, item)
        if route == "PATCH /items/{id}":
            fields = clean(event.get("body"), require=())
            table.update_item(
                Key=key,
                UpdateExpression="SET " + ", ".join(f"#{n} = :{n}" for n in fields),
                ExpressionAttributeNames={f"#{n}": n for n in fields},
                ExpressionAttributeValues={f":{n}": v for n, v in fields.items()},
                ConditionExpression="attribute_exists(item_id)",
            )
            return reply(200, {"message": "updated"})
        if route == "DELETE /items/{id}":
            table.delete_item(Key=key, ConditionExpression="attribute_exists(item_id)")
            return reply(200, {"message": "deleted"})
        return reply(404, {"message": "no such route"})
    except ValueError as exc:
        return reply(400, {"message": str(exc)})
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return reply(404, {"message": "item not found"})
        raise  # Lambda logs it and returns 500 without leaking details


def health():
    try:
        table.get_item(Key={"user_id": "health", "item_id": "health"})
    except Exception:
        log.exception("health check failed")
        return reply(503, {"status": "degraded", "version": VERSION})
    return reply(200, {"status": "ok", "version": VERSION})


def handler(event, context):
    start = time.monotonic()
    route = event["routeKey"]
    response = health() if route == "GET /health" else items_request(event)
    log.info("request", extra={
        "route": route, "status": response["statusCode"],
        "duration_ms": round((time.monotonic() - start) * 1000), "version": VERSION,
    })
    return response
