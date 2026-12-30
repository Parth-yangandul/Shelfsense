import json

import pytest

import items
import recipes

EVENT = {"routeKey": "POST /recipes", "requestContext": {"authorizer": {"jwt": {"claims": {"sub": "u1"}}}}}


@pytest.fixture(autouse=True)
def kitchen(monkeypatch):
    monkeypatch.setattr(items, "household", lambda sub: sub)
    stock = [{"item_id": "1", "item_name": "Spinach", "expiry_date": "2099-01-01"}]
    monkeypatch.setattr(items, "rows", lambda k: stock)
    return stock


def post():
    res = recipes.handler(EVENT, None)
    return res["statusCode"], json.loads(res["body"])


def test_returns_model_recipes(monkeypatch):
    dish = {"title": "Soup", "uses": ["Spinach"], "steps": ["Boil"]}
    monkeypatch.setattr(recipes, "ask_model", lambda names: json.dumps({"recipes": [dish]}))
    assert post() == (200, {"recipes": [dish]})


@pytest.mark.parametrize("answer", ["sorry", "{}", '{"recipes": [{"title": 1}]}', '{"recipes": []}'])
def test_bad_model_answer_is_502(monkeypatch, answer):
    monkeypatch.setattr(recipes, "ask_model", lambda names: answer)
    assert post()[0] == 502


def test_nothing_in_date_is_400(kitchen):
    kitchen[0]["expiry_date"] = "2000-01-01"
    assert post()[0] == 400
