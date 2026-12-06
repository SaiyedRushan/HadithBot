"""db.save_telegram_chat: which Supabase call it makes, checked without Supabase."""

import db


class FakeQuery:
    def __init__(self, calls, kind, payload, **kw):
        self.calls = calls
        self.call = {"kind": kind, "payload": payload, "filters": [], **kw}
        calls.append(self.call)

    def eq(self, column, value):
        self.call["filters"].append((column, value))
        return self

    def execute(self):
        return self


class FakeTable:
    def __init__(self, calls):
        self.calls = calls

    def upsert(self, payload, on_conflict=None):
        return FakeQuery(self.calls, "upsert", payload, on_conflict=on_conflict)

    def update(self, payload):
        return FakeQuery(self.calls, "update", payload)


class FakeClient:
    def __init__(self):
        self.calls = []

    def table(self, name):
        assert name == db.TELEGRAM_CHATS
        return FakeTable(self.calls)


def test_a_setting_change_updates_the_row_instead_of_upserting(monkeypatch):
    """A partial upsert fails on chat_type NOT NULL even when the row exists
    (found pressing a settings button against the real table)."""
    fake = FakeClient()
    monkeypatch.setattr(db, "supabase", fake)
    db.save_telegram_chat(42, "-100", {"hadiths_per_day": 2})
    (call,) = fake.calls
    assert call["kind"] == "update"
    assert call["payload"]["hadiths_per_day"] == 2
    assert "chat_type" not in call["payload"]
    assert call["filters"] == [("bot_id", 42), ("chat_id", "-100")]


def test_saving_the_chat_type_creates_the_row_if_it_is_missing(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(db, "supabase", fake)
    db.save_telegram_chat(42, -100, {"chat_type": "group", "chat_title": "Test"})
    (call,) = fake.calls
    assert call["kind"] == "upsert"
    assert call["on_conflict"] == "bot_id,chat_id"
    assert call["payload"]["bot_id"] == 42 and call["payload"]["chat_id"] == "-100"
