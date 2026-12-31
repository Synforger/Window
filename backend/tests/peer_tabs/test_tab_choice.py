"""Which tabs of the other machine are listed, and what their rows look like here."""
from backend.peer_tabs.tab_choice import choose_rows, listed_row, overview_row
from backend.tests.peer_tabs.conftest import peer_row

TIERS = ["normal", "tiers/A"]


def _chosen(rows: list[dict], tiers: list[str] = TIERS) -> list[str]:
    return [row["title"] for row in choose_rows(rows, "agent_home", tiers)]


def _row(number: int, title: str, **fields: object) -> dict:
    return peer_row(f"ses_{number:012x}", title=title, **fields)


def test_only_the_tier_tabs_of_the_agent_stand_for_a_tier():
    rows = [
        _row(1, "tier", tier_tab="tiers/A", tier="tiers/A"),
        _row(2, "child of nothing listed", tier_tab="tiers/A", child=True),
        _row(3, "fork of a closed tab", tier_tab="tiers/A", parent_id="ses_0000000000ff"),
        _row(4, "unmarked", tier="tiers/A"),
        _row(5, "other agent", tier_tab="tiers/A", agent_id="someone"),
        _row(6, "tier not asked for", tier_tab="tiers/B", tier="tiers/B"),
        _row(7, "api tab", tier_tab="tiers/A", kind="api"),
        peer_row("sessions", title="not a tab id", tier_tab="normal"),
    ]
    assert _chosen(rows) == ["tier"]


def test_the_marked_normal_tab_wins_over_older_unmarked_ones():
    rows = [_row(1, "old", tier="normal", created_at=1), _row(2, "marked", tier_tab="normal", created_at=9)]
    assert _chosen(rows) == ["marked"]


def test_without_a_mark_the_oldest_tab_working_in_normal_is_the_normal_one():
    rows = [
        _row(1, "newer", tier="normal", created_at=5),
        _row(2, "oldest", tier="normal", created_at=2),
        _row(3, "another tier's mark", tier="normal", tier_tab="tiers/B", created_at=1),
        _row(4, "tier unknown", created_at=0),
    ]
    assert _chosen(rows) == ["oldest"]


def test_at_most_one_tab_for_each_tier():
    rows = [_row(1, "second", tier_tab="tiers/A", created_at=8), _row(2, "first", tier_tab="tiers/A", created_at=3)]
    assert _chosen(rows, ["tiers/A", "tiers/A"]) == ["first"]


def test_every_child_and_fork_under_a_tier_tab_is_listed_after_the_tier_tabs():
    def under(number: int) -> str:
        return f"ses_{number:012x}"

    rows = [
        _row(5, "fork of the child", parent_id=under(3)),
        _row(1, "A", tier_tab="tiers/A", tier="tiers/A"),
        _row(2, "normal", tier="normal"),
        _row(3, "child", parent_id=under(1), child=True),
        _row(4, "fork", parent_id=under(1)),
        _row(6, "a tab of a tier not asked for", tier_tab="tiers/B"),
        _row(7, "its child", parent_id=under(6), child=True),
        _row(8, "api tab under A", parent_id=under(1), kind="api"),
    ]
    assert _chosen(rows) == ["normal", "A", "fork of the child", "child", "fork"]
    # what was kept is chosen again the same way
    assert _chosen(choose_rows(rows, "agent_home", TIERS)) == _chosen(rows)


def test_a_listed_row_keeps_its_parent_and_takes_this_machines_agent_and_pin():
    here = {"pin": None, "pin_folder": None}
    row = listed_row(_row(1, "t", parent_id="ses_000000000002", list_folder="agent_home/x"), "home", "agent_a", here)
    assert (row["peer"], row["agent_id"], row["parent_id"]) == ("home", "agent_a", "ses_000000000002")
    assert (row["pin"], row["pin_folder"], row["list_in_other"]) == (None, None, True)
    assert row["list_folder"] == "agent_a/x"


def test_an_unreachable_tab_shows_no_work():
    row = listed_row(_row(1, "t"), "home", "agent_a", {"pin": 1, "pin_folder": "f"})
    heard = {"busy": True, "waiting_input": True, "title": "t"}
    out = overview_row(row, heard, is_unreachable=True)
    assert (out["busy"], out["waiting_input"], out["unreachable"], out["peer"]) == (False, False, True, "home")
    assert overview_row(row, heard, is_unreachable=False)["busy"] is True
    assert overview_row(row, None, is_unreachable=False)["busy"] is False
    assert (out["pin"], out["pin_folder"]) == (1, "f")
