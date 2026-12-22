from market_skew import claude_cli
from market_skew.ui import views


def _page():
    return views.shell("picks", "Picks", "", None, [], "token", "auto", {})


def test_the_ask_box_is_only_there_when_claude_is_installed(monkeypatch):
    assert "data-chat-open" in _page()
    monkeypatch.setattr(claude_cli, "available", lambda: False)
    assert "data-chat-open" not in _page()
