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

    def delete_item(self, Key, **kw):
        del self.rows[self._need(Key)]


@pytest.fixture(autouse=True)
def table(monkeypatch):
    fake = FakeTable()
    monkeypatch.setattr(items, "table", fake)
    return fake


def call(route, user="u1", body=None, item_id=None):
    event = {
        "routeKey": route,
        "requestContext": {"authorizer": {"jwt": {"claims": {"sub": user, "email": f"{user}@example.com"}}}},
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
