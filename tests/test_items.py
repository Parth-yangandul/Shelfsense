import json

import pytest
from botocore.exceptions import ClientError

import items


class FakeTable:
    def __init__(self):
        self.rows = {}

    def put_item(self, Item):
        self.rows[(Item["user_id"], Item["item_id"])] = Item

    def query(self, KeyConditionExpression, **kw):
        user = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [r for (u, _), r in self.rows.items() if u == user]}

    def _need(self, key):
        k = (key["user_id"], key["item_id"])
        if k not in self.rows:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "op")
        return k

    def update_item(self, Key, ExpressionAttributeNames, ExpressionAttributeValues, **kw):
        row = self.rows[self._need(Key)]
        for alias, name in ExpressionAttributeNames.items():
            row[name] = ExpressionAttributeValues[":" + alias[1:]]

    def get_item(self, Key, **kw):
        row = self.rows.get((Key["user_id"], Key["item_id"]))
        return {"Item": row} if row else {}

    def delete_item(self, Key, **kw):
        return {"Attributes": self.rows.pop(self._need(Key))}


@pytest.fixture(autouse=True)
def table(monkeypatch):
    fake = FakeTable()
    monkeypatch.setattr(items, "table", fake)
    return fake


def call(route, user="u1", body=None, item_id=None, query=None):
    event = {
        "routeKey": route,
        "requestContext": {"authorizer": {"jwt": {"claims": {"sub": user, "email": f"{user}@example.com"}}}},
        "queryStringParameters": query,
        "pathParameters": {"id": item_id} if item_id else None,
        "body": body if isinstance(body, str) or body is None else json.dumps(body),
    }
    res = items.handler(event, None)
    return res["statusCode"], json.loads(res["body"])


MILK = {"item_name": "Milk", "expiry_date": "2027-01-10", "quantity": "1 L"}


def test_add_then_list_only_own_items():
    assert call("POST /items", body=MILK)[0] == 201
    assert [i["item_name"] for i in call("GET /items")[1]] == ["Milk"]
    assert call("GET /items", user="u2")[1] == []


def test_user_id_in_body_is_ignored(table):
    call("POST /items", body={**MILK, "user_id": "victim"})
    assert [u for u, _ in table.rows] == ["u1"]


@pytest.mark.parametrize("body", [None, "not json", "[]", {}, {**MILK, "expiry_date": "tomorrow"}, {**MILK, "item_name": " "}])
def test_bad_input_is_400(body):
    assert call("POST /items", body=body)[0] == 400


def test_update_and_delete():
    item_id = call("POST /items", body=MILK)[1]["item_id"]
    assert call("PATCH /items/{id}", body={"quantity": "2 L"}, item_id=item_id)[0] == 200
    assert call("GET /items")[1][0]["quantity"] == "2 L"
    assert call("DELETE /items/{id}", item_id=item_id)[0] == 200
    assert call("GET /items")[1] == []


def test_cannot_touch_another_users_item():
    item_id = call("POST /items", body=MILK)[1]["item_id"]
    assert call("DELETE /items/{id}", user="u2", item_id=item_id)[0] == 404
    assert call("PATCH /items/{id}", user="u2", body={"quantity": "0"}, item_id=item_id)[0] == 404


def health(table_ok, table):
    def get_item(**kw):
        if not table_ok:
            raise RuntimeError("no table")
        return {}

    table.get_item = get_item
    res = items.handler({"routeKey": "GET /health"}, None)
    return res["statusCode"], json.loads(res["body"])


def test_health_ok_without_sign_in(table):
    assert health(True, table) == (200, {"status": "ok", "version": items.VERSION})


def test_health_degraded_when_table_unreachable(table):
    assert health(False, table)[0] == 503


def test_request_log_has_no_user_data(caplog):
    with caplog.at_level("INFO"):
        call("POST /items", body=MILK)
    record = next(r for r in caplog.records if r.message == "request")
    assert (record.route, record.status) == ("POST /items", 201)
    logged = str([r.__dict__ for r in caplog.records])
    assert "Milk" not in logged and "example.com" not in logged


def join(owner="u1", guest="u2"):
    code = call("POST /household/invite", user=owner)[1]["code"]
    assert call("POST /household/join", user=guest, body={"code": code})[0] == 200
    return code


def test_member_sees_the_same_items_until_leaving():
    call("POST /items", body=MILK)
    join()
    assert [i["item_name"] for i in call("GET /items", user="u2")[1]] == ["Milk"]
    assert len(call("GET /household", user="u2")[1]["members"]) == 2
    assert call("POST /household/leave", user="u2")[0] == 200
    assert call("GET /items", user="u2")[1] == []


def test_invite_works_once():
    code = join()
    assert call("POST /household/join", user="u3", body={"code": code})[0] == 404


def test_owner_with_members_cannot_leave_or_move():
    join()
    assert call("POST /household/leave")[0] == 400
    code = call("POST /household/invite", user="u3")[1]["code"]
    assert call("POST /household/join", body={"code": code})[0] == 400


def test_internal_rows_cannot_be_reached_as_items(table):
    join()
    assert call("DELETE /items/{id}", user="u2", item_id="member#u1")[0] == 404
    assert ("u1", "member#u1") in table.rows


def test_used_and_wasted_show_in_report():
    for outcome in ("used", "wasted"):
        item_id = call("POST /items", body=MILK)[1]["item_id"]
        assert call("DELETE /items/{id}", item_id=item_id, query={"outcome": outcome})[0] == 200
    assert call("GET /items")[1] == []
    assert call("GET /report")[1] == {"used": 1, "wasted": 1, "top_wasted": [["Milk", 1]]}


def test_shopping_list():
    entry = call("POST /shopping", body={"name": "Eggs"})[1]
    assert [e["name"] for e in call("GET /shopping")[1]] == ["Eggs"]
    assert call("DELETE /shopping/{id}", item_id=entry["id"])[0] == 200
    assert call("GET /shopping")[1] == []


def test_client_error_and_report_are_logged(caplog):
    status, _ = call("POST /client-errors", body={
        "type": "TypeError", "message": "x is undefined",
        "recent": ["GET /items 200", "GET /my-own-words 200"]})
    assert status == 202
    logged = next(r for r in caplog.records if r.getMessage() == "client error")
    assert (logged.levelname, logged.clientType, logged.recent) == ("ERROR", "TypeError", ["GET /items 200"])
    status, body = call("POST /reports", body={"text": "the date is wrong"})
    assert status == 202 and len(body["reference"]) == 12


@pytest.mark.parametrize("body", [{"text": "  "}, {"text": 5}, "not json", "[]"])
def test_bad_report_is_refused(body):
    assert call("POST /reports", body=body)[0] == 400
