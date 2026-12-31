"""What a task says it needs first: rows (`--depends`), nothing (`--no-depends`) or nothing yet; a task a tab makes says one of the two, a task
made for another (`--needed-by`) goes beside it, and a task that has said neither is marked and listed, never refused."""
from __future__ import annotations

import pytest

from backend.deck.refused import Refused
from backend.deck.rules.priority_order import order_heads
from backend.deck.service import follow_service, item_service, link_service, read_service
from backend.deck.vocabulary import OPERATOR, EventKind, LinkKind, Mark, State
from backend.tests.deck.builders import DO_STORY, HUMAN, build_tree, estimated, goal, project, tab, task

ALPHA = tab("alpha", "tab-alpha")


def _new(**changes):
    """A task as a tab writes it before it has said what it needs first."""
    return estimated(task(**{"no_depends": False, **changes}))


def _codes(call) -> list[str]:
    with pytest.raises(Refused) as refused:
        call()
    return list(refused.value.codes)


def _needs(database, item_id: int) -> list[int]:
    return [link.other_id for link in read_service.links_of(database, item_id) if link.kind is LinkKind.DEPENDS and link.item_id == item_id]


def _marked(database, item_id: int) -> bool:
    return Mark.DEPENDS_UNWRITTEN in read_service.marks_of_all(database).get(item_id, [])


def test_a_task_a_tab_makes_says_what_it_needs_first_and_the_operator_is_not_asked(database) -> None:
    ids = build_tree(database)
    assert _codes(lambda: item_service.make_item(database, ALPHA, _new(parent_id=ids["project"]))) == ["missing_field:depends"]
    by_hand = item_service.make_item(database, HUMAN, _new(parent_id=ids["project"])).item
    assert by_hand.no_depends is False and _marked(database, by_hand.id)
    declared = item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"], no_depends=True))).item
    assert declared.no_depends is True and not _marked(database, declared.id)
    after = item_service.make_item(database, ALPHA, _new(parent_id=ids["project"]), depends=[declared.id]).item
    assert _needs(database, after.id) == [declared.id] and not _marked(database, after.id)
    assert _codes(lambda: item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"], no_depends=True)), depends=[declared.id])) == [
        "depends_and_no_depends"]


def test_a_line_takes_the_declaration_back_and_cutting_the_last_line_leaves_it_unwritten(database) -> None:
    ids = build_tree(database)
    first = item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"]))).item.id
    second = item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"]))).item.id
    line = link_service.add_link(database, ALPHA, second, LinkKind.DEPENDS, first)
    assert read_service.get_item(database, second).no_depends is False and not _marked(database, second)
    assert [event.payload["no_depends"] for event in read_service.events_of(database, second)
            if event.kind is EventKind.FIELDS_CHANGED and "no_depends" in event.payload] == [{"from": True, "to": False}]
    assert _codes(lambda: item_service.update_item(database, ALPHA, second, {"no_depends": True})) == ["no_depends_with_lines"]
    link_service.remove_link(database, ALPHA, line.id)
    assert _marked(database, second)
    assert item_service.update_item(database, ALPHA, second, {"no_depends": True}).item.no_depends is True and not _marked(database, second)
    drawn = item_service.update_item(database, ALPHA, second, {}, depends=[first]).item
    assert drawn.no_depends is False and _needs(database, second) == [first]


def test_only_an_open_task_of_a_tab_is_marked_and_listed_and_nothing_is_refused_for_it(database) -> None:
    ids = build_tree(database)
    unwritten = item_service.make_item(database, HUMAN, _new(parent_id=ids["project"], title="unwritten")).item.id
    quiet = [item_service.make_item(database, HUMAN, _new(parent_id=ids["project"], **changes)).item.id for changes in (
        dict(assignee=OPERATOR), dict(state=State.PROVISIONAL), dict(state=State.SOMEDAY, due=None, start_planned=None))]
    listed = {found.item.id for found in follow_service.rows_off_the_rules(database) if "missing_field:depends" in found.codes}
    assert unwritten in listed and not listed & set(quiet)
    assert _marked(database, unwritten) and not any(_marked(database, item_id) for item_id in quiet)
    assert item_service.update_item(database, ALPHA, unwritten, {"next_step": "read it"}).item.next_step == "read it"


def test_the_declaration_is_not_written_on_a_theme(database) -> None:
    assert _codes(lambda: item_service.make_item(database, HUMAN, goal(no_depends=True))) == ["no_depends_only_task_or_project"]


@pytest.mark.parametrize("assignee", ["beta", OPERATOR])
@pytest.mark.parametrize("under", ["project", "theme"])
@pytest.mark.parametrize("says", ["no_depends", "depends"])
def test_a_task_made_for_another_goes_beside_it_says_what_it_needs_and_the_other_depends_on_it(database, assignee: str, under: str, says: str) -> None:
    ids = build_tree(database)
    parent = ids["project"] if under == "project" else ids["goal"]
    origin = item_service.make_item(database, ALPHA, estimated(task(parent_id=parent, title="origin", due="2026-12-18"))).item
    before = item_service.make_item(database, ALPHA, estimated(task(parent_id=parent, title="before"))).item.id
    asked = _new(parent_id=None, title="asked", assignee=assignee, due=None, start_planned=None, no_depends=says == "no_depends",
                 **(DO_STORY if assignee == OPERATOR else {}))
    made = item_service.make_item(database, ALPHA, asked, needed_by=origin.id, depends=[before] if says == "depends" else []).item
    assert (made.parent_id, made.due, made.start_planned) == (parent, "2026-12-18", origin.start_planned)
    assert _needs(database, origin.id) == [made.id] and _needs(database, made.id) == ([before] if says == "depends" else [])
    assert read_service.get_item(database, origin.id).no_depends is False
    assert read_service.events_of(database, made.id)[0].payload["needed_by"] == origin.id


def test_a_day_written_for_a_task_made_for_another_wins_over_the_one_copied(database) -> None:
    ids = build_tree(database)
    origin = item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"], due="2026-12-18"))).item
    made = item_service.make_item(database, ALPHA, estimated(task(parent_id=None, due="2026-12-16", start_planned="2026-12-02")), needed_by=origin.id).item
    assert (made.due, made.start_planned) == ("2026-12-16", "2026-12-02")


def test_a_task_made_for_one_with_no_parent_is_given_a_parent(database) -> None:
    ids = build_tree(database)
    loose = item_service.create_item(database, HUMAN, task(parent_id=ids["project"])).id
    with database.transaction() as connection:
        connection.execute("UPDATE items SET parent_id = NULL WHERE id = ?", (loose,))
    assert _codes(lambda: item_service.make_item(database, ALPHA, estimated(task(parent_id=None)), needed_by=loose)) == ["missing_field:parent"]
    assert item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"])), needed_by=loose).item.parent_id == ids["project"]


def test_needed_by_is_refused_for_what_is_not_a_task_and_for_another_parent(database) -> None:
    ids = build_tree(database)
    other = item_service.create_item(database, HUMAN, project(parent_id=ids["goal"], title="other")).id
    assert _codes(lambda: item_service.make_item(database, ALPHA, estimated(task()), needed_by=999)) == ["not_found:needed_by"]
    assert _codes(lambda: item_service.make_item(database, ALPHA, estimated(task(parent_id=None)), needed_by=ids["project"])) == ["needed_by_only_task"]
    assert _codes(lambda: item_service.make_item(database, ALPHA, estimated(task(parent_id=other)), needed_by=ids["task"])) == ["needed_by_sets_parent"]


def test_a_refused_line_makes_no_row(database) -> None:
    ids = build_tree(database)
    origin = item_service.make_item(database, ALPHA, estimated(task(parent_id=ids["project"]))).item.id
    before = len(read_service.list_items(database))
    assert _codes(lambda: item_service.make_item(database, ALPHA, _new(parent_id=None), needed_by=origin, depends=[origin])) == ["dependency_loop"]
    assert len(read_service.list_items(database)) == before


def test_a_closed_row_out_of_sight_no_longer_holds_the_row_that_needed_it(database) -> None:
    ids = build_tree(database)
    first = item_service.make_item(database, HUMAN, task(parent_id=ids["project"])).item.id
    waiting = item_service.make_item(database, ALPHA, _new(parent_id=ids["project"]), depends=[first]).item.id
    item_service.move_state(database, HUMAN, first, State.CANCELLED, reason="not needed")
    with database.transaction() as connection:
        connection.execute("UPDATE items SET hidden_at = ? WHERE id = ?", (database.now(), first))
    heads = order_heads(read_service.list_for_waits(database), read_service.list_links(database), database.today())
    assert heads[waiting][0] == 0
