import json
import logging
import os
import re
import secrets
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
log = logging.getLogger()
VERSION = os.environ.get("VERSION", "local")

FIELDS = ("item_name", "expiry_date", "quantity")
# only our own routes, so a caller cannot put their own words into what monitoring publishes
SAFE_CALL = re.compile(
    r"(GET|POST|PATCH|DELETE) /(items(/\{id\})?|shopping(/\{id\})?|household(/(invite|join|leave))?"
    r"|report|reports|recipes) \d{3}"
)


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


def rows(kitchen):
    """Everything stored for one kitchen."""
    found, kwargs = [], {"KeyConditionExpression": Key("user_id").eq(kitchen)}
    while True:
        page = table.query(**kwargs)
        found += page["Items"]
        if "LastEvaluatedKey" not in page:
            return found
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def food(found):
    return [r for r in found if "#" not in r["item_id"] and "expiry_date" in r]


def of_kind(found, prefix):
    return [r for r in found if r["item_id"].startswith(prefix)]


def household(sub):
    row = table.get_item(Key={"user_id": f"user#{sub}", "item_id": "household"}).get("Item")
    return row["household_id"] if row else sub


def text_field(event, name):
    try:
        value = json.loads(event.get("body") or "")[name].strip()
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        raise ValueError(f"{name} is required")
    if not value or len(value) > 100:
        raise ValueError(f"{name} must be 1 to 100 characters")
    return value


def add_member(kitchen, sub, email):
    table.put_item(Item={"user_id": kitchen, "item_id": f"member#{sub}", "email": email})


def household_request(route, event, sub, email):
    kitchen = household(sub)
    if route == "GET /household":
        members = [m["email"] for m in of_kind(rows(kitchen), "member#")]
        return reply(200, {"members": members or [email], "own": kitchen == sub})
    if route == "POST /household/invite":
        add_member(kitchen, sub, email)
        code = secrets.token_urlsafe(9)
        table.put_item(Item={"user_id": f"invite#{code}", "item_id": "invite",
                             "household_id": kitchen, "expires": int(time.time()) + 86400})
        return reply(201, {"code": code})
    if route == "POST /household/join":
        if kitchen == sub and any(m["item_id"] != f"member#{sub}" for m in of_kind(rows(sub), "member#")):
            raise ValueError("others use your kitchen, so you cannot join another")
        code = text_field(event, "code")
        invite = table.delete_item(  # delete first, so a code works once
            Key={"user_id": f"invite#{code}", "item_id": "invite"},
            ConditionExpression="attribute_exists(item_id)", ReturnValues="ALL_OLD",
        )["Attributes"]
        target = invite["household_id"]
        if invite["expires"] < time.time() or target == sub:
            raise ValueError("that code cannot be used")
        if kitchen != sub:
            table.delete_item(Key={"user_id": kitchen, "item_id": f"member#{sub}"})
        add_member(target, sub, email)
        table.put_item(Item={"user_id": f"user#{sub}", "item_id": "household", "household_id": target})
        return reply(200, {"message": "joined"})
    if route == "POST /household/leave":
        if kitchen == sub:
            raise ValueError("this is your own kitchen")
        table.delete_item(Key={"user_id": kitchen, "item_id": f"member#{sub}"})
        table.delete_item(Key={"user_id": f"user#{sub}", "item_id": "household"})
        return reply(200, {"message": "left"})
    return reply(404, {"message": "no such route"})


def report(kitchen):
    since = (datetime.now(timezone.utc).date() - timedelta(days=30)).isoformat()
    done = [r for r in of_kind(rows(kitchen), "outcome#") if r["day"] >= since]
    wasted = [r["item_name"] for r in done if r["outcome"] == "wasted"]
    return reply(200, {"used": len(done) - len(wasted), "wasted": len(wasted),
                       "top_wasted": [list(pair) for pair in Counter(wasted).most_common(5)]})


def client_request(route, event):
    """Log what the browser or the user tells us. Monitoring reads these lines."""
    try:
        data = json.loads(event.get("body") or "")
    except json.JSONDecodeError:
        raise ValueError("body must be JSON")
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")

    def short(name, limit):
        return data[name][:limit] if isinstance(data.get(name), str) else ""

    recent = data.get("recent") if isinstance(data.get("recent"), list) else []
    recent = [c for c in recent[-5:] if isinstance(c, str) and SAFE_CALL.fullmatch(c)]
    if route == "POST /client-errors":
        log.error("client error", extra={
            "source": "browser", "clientType": short("type", 40) or "Error",
            "userText": short("message", 300), "file": short("file", 40), "recent": recent})
        return reply(202, {"message": "recorded"})
    text = short("text", 1000).strip()
    if not text:
        raise ValueError("describe the problem")
    reference = uuid.uuid4().hex[:12]
    log.error("user report", extra={
        "source": "report", "reportId": reference, "userText": text, "recent": recent})
    return reply(202, {"reference": reference})


def items_request(event):
    claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
    sub = claims["sub"]  # never taken from the request
    email = claims.get("email", "")
    route = event["routeKey"]
    item_id = (event.get("pathParameters") or {}).get("id")
    try:
        if route in ("POST /client-errors", "POST /reports"):
            return client_request(route, event)
        if "/household" in route:
            return household_request(route, event, sub, email)
        kitchen = household(sub)
        if item_id and "#" in item_id:
            return reply(404, {"message": "not found"})
        key = {"user_id": kitchen, "item_id": item_id}
        if route == "GET /items":
            return reply(200, food(rows(kitchen)))
        if route == "POST /items":
            fields = clean(event.get("body"), require=("item_name", "expiry_date"))
            item = {
                "quantity": "",
                **fields,
                "user_id": kitchen,
                "item_id": str(uuid.uuid4()),
                "email": email,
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
            outcome = (event.get("queryStringParameters") or {}).get("outcome")
            if outcome not in (None, "used", "wasted"):
                raise ValueError("outcome must be used or wasted")
            old = table.delete_item(Key=key, ConditionExpression="attribute_exists(item_id)",
                                    ReturnValues="ALL_OLD")["Attributes"]
            if outcome:  # no outcome means it was added by mistake
                day = datetime.now(timezone.utc).date().isoformat()
                table.put_item(Item={"user_id": kitchen, "item_id": f"outcome#{day}#{item_id}",
                                     "outcome": outcome, "item_name": old["item_name"], "day": day})
            return reply(200, {"message": "deleted"})
        if route == "GET /report":
            return report(kitchen)
        if route == "GET /shopping":
            return reply(200, [{"id": r["item_id"][5:], "name": r["name"]} for r in of_kind(rows(kitchen), "shop#")])
        if route == "POST /shopping":
            name, new_id = text_field(event, "name"), str(uuid.uuid4())
            table.put_item(Item={"user_id": kitchen, "item_id": f"shop#{new_id}", "name": name})
            return reply(201, {"id": new_id, "name": name})
        if route == "DELETE /shopping/{id}":
            table.delete_item(Key={"user_id": kitchen, "item_id": f"shop#{item_id}"},
                              ConditionExpression="attribute_exists(item_id)")
            return reply(200, {"message": "deleted"})
        return reply(404, {"message": "no such route"})
    except ValueError as exc:
        return reply(400, {"message": str(exc)})
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return reply(404, {"message": "not found"})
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
