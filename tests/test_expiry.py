from datetime import date

import expiry

TODAY = date(2027, 1, 10)


def row(user, name, day):
    return {"user_id": user, "email": f"{user}@example.com", "item_id": name, "item_name": name, "expiry_date": day}


def test_alerts_today_one_day_and_three_days_grouped_by_user():
    rows = [
        row("a", "today", "2027-01-10"), row("a", "one", "2027-01-11"), row("a", "two", "2027-01-12"),
        row("b", "three", "2027-01-13"), row("b", "old", "2027-01-09"), row("c", "later", "2027-02-01"),
    ]
    mail = expiry.build_alerts(rows, TODAY)
    assert set(mail) == {"a@example.com", "b@example.com"}
    assert "today" in mail["a@example.com"] and "one" in mail["a@example.com"]
    assert "two" not in mail["a@example.com"]
    assert "three" in mail["b@example.com"] and "old" not in mail["b@example.com"]


def test_one_failed_email_does_not_stop_the_rest(monkeypatch):
    class Ses:
        def send_email(self, Destination, **kw):
            if Destination["ToAddresses"] == ["a@example.com"]:
                raise RuntimeError("not verified")

    monkeypatch.setattr(expiry, "ses", Ses())
    monkeypatch.setattr(expiry, "scan_all", lambda: [row("a", "x", "2027-01-10"), row("b", "y", "2027-01-10")])
    monkeypatch.setattr(expiry, "today_ist", lambda: TODAY)
    assert expiry.handler({}, None) == {"emails_sent": 1, "failed": 1}


def test_every_member_gets_the_kitchen_digest():
    members = [{"user_id": "a", "item_id": f"member#{m}", "email": f"{m}@example.com"} for m in "ab"]
    mail = expiry.build_alerts(members + [row("a", "milk", "2027-01-10")], TODAY)
    assert set(mail) == {"a@example.com", "b@example.com"}
