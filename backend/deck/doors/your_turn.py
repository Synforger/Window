"""The picture of "your turn" for the operator: what waits for the operator in every book: the questions (a task that waits on them) and the dos (a task of
theirs: what they do with their own hands), each with its `kind` and its way from the goal, when it began to wait for the operator (`waiting_since`, from its record) and the milestones its project works toward (`milestones`), and in the one order of what to do
(`rules/priority_order.py`, put together over the books by `order_key`); the answered ones of the last week, which stay with their answer and the dos made for them (`dos`); the rows they asked for that were done by someone else and that they have not marked seen (`news`); and the rows that
are put forward by the tabs for the operator to decide (`proposals`, see `doors/proposal_view.py`); and the words the operator sent about a row that are not known to have
reached a tab (`unsent`), for them to send again; and a line for each row with an answer of a tab the operator has not seen that stands nowhere else in the picture (`replies`; a row that does says
`unseen_reply` itself, `doors/reply_marks.py`). The count on the band holds only what is left to do (the open rows, the
bundles and the words not sent); what is only to be looked at, the news, the replies and the sittings of the changes a tab made on its own that the operator has not seen (`changed_count`, `rules/review_lines.py`), is not in it. Reads only. Used by `routes/deck_operator.py` and by the `deck` channel (the count on the band).
"""
from __future__ import annotations

from typing import Any, Sequence

from backend.deck.doors.book_reader import path_of
from backend.deck.doors.kept_picture import kept_picture
from backend.deck.doors.tab_alive import tab_is_alive
from backend.deck.doors.place_view import milestone_ids_of
from backend.deck.doors.proposal_view import proposals_json
from backend.deck.doors.reply_marks import mark_rows, reply_lines, unseen_replies
from backend.deck.doors.row_view import row_json, why_json
from backend.deck.item import Item
from backend.deck.rules.dates import parse_time
from backend.deck.rules.last_touch import newest_touch, row_touch
from backend.deck.rules.operator_do import turn_kind
from backend.deck.rules.priority_order import order_heads, priority_order
from backend.deck.rules.question_rules import answer_is_shown
from backend.deck.rules.request_recheck import is_rechecked, recheck_is_open
from backend.deck.rules.required_fields import is_blank
from backend.deck.rules.waiting_since import waiting_since
from backend.deck.rules.review_lines import sitting_count
from backend.deck.service import read_service, review_service, row_origin_service, talk_service
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.link import Link
from backend.deck.vocabulary import CLOSED_STATES, Level, LinkKind, State

FAR_DAY = "9999-12-31"
# A row with no place in its book's order (put away for someday) goes after every row that has one: it is judged as blocked
# and as no deadline near, and its place is past any rank.
NO_PLACE_HEAD = (1, 1)
NO_PLACE_RANK = 2**31 - 1


def order_key(head: tuple[int, int], rank: int | None, item: dict[str, Any]) -> list[Any]:
    """The key that puts the open rows of every book in the one order of what to do, to be compared part by part:
    `[blocked (0/1), no deadline within 3 days (0/1), rank in its own book, due day (`FAR_DAY` when none), book, id]`.
    The first two parts are `rules/priority_order.py`'s, so a blocked row of one book is below an unblocked row of another. The due day of a
    task that asks is the day its question is due (`question_due`), not the task's own."""
    return [*head, NO_PLACE_RANK if rank is None else rank, item.get("question_due") or item["due"] or FAR_DAY, item["book"], item["id"]]


def _events_by_row(database: DeckDatabase, item_ids: set[int]) -> dict[int, list]:
    """The record of the rows `item_ids`, by the row's id, each oldest first."""
    found: dict[int, list] = {}
    for event in read_service.events_of_rows(database, item_ids) if item_ids else ():
        found.setdefault(event.item_id, []).append(event)
    return found


def _entry(book: str, item: Item, labels: dict[int, Any], by_id: dict[int | None, Item], ranks: dict[int | None, int], *, company_book: bool) -> dict[str, Any]:
    """The row as the screen reads it, with its way from the goal and its why (its origin, purpose and whom it is for, from the row above when it holds none)."""
    return {"item": {**row_json(book, item, labels.get(item.id or 0, ()), rank=ranks.get(item.id)), "why": why_json(item, by_id, company_book=company_book)},
            "path": path_of(item, by_id)}


def _milestones_of(path: Sequence[dict[str, Any]], by_id: dict[int | None, Item], toward: dict[int, list[int]]) -> list[dict[str, Any]]:
    """The milestones not yet closed that the project above a row works toward (the nearest project in its `path`), by their day: `[{id, title, due}]`. The screen groups the questions by them."""
    project = next((step for step in reversed(path) if step.get("level") == Level.PROJECT.value), None)
    found = [by_id[milestone] for milestone in toward.get(project["id"], ()) if milestone in by_id and by_id[milestone].state not in CLOSED_STATES] if project else []
    return [{"id": row.id, "title": row.title, "due": row.due} for row in sorted(found, key=lambda row: (row.due or FAR_DAY, row.id or 0))]


def _is_answered_candidate(item: Item) -> bool:
    """Whether the row may stand in the answered group: a task that holds an answer and is no proposal (the time of the answer decides,
    `answer_is_shown`)."""
    return item.state is not State.PROVISIONAL and item.level is Level.TASK and not is_blank(item.answer)


def _dos_for(links: Sequence[Link], by_id: dict[int | None, Item]) -> dict[int, list[dict[str, Any]]]:
    """The open tasks of the operator's tied to each row by a line from it, as `{id, title, state}` in the order they were made."""
    found: dict[int, list[dict[str, Any]]] = {}
    for link in sorted(links, key=lambda line: line.other_id or 0):
        other = by_id.get(link.other_id)
        if link.kind in (LinkKind.DEPENDS, LinkKind.RELATED) and other is not None and other.is_operators_task and other.state not in CLOSED_STATES \
                and other.state is not State.PROVISIONAL:
            found.setdefault(link.item_id, []).append({"id": other.id, "title": other.title, "state": other.state.value})
    return found


def _news_of(name: str, database: DeckDatabase, by_id: dict[int | None, Item], labels: dict[int, Any]) -> list[dict[str, Any]]:
    """The rows the operator asked for that were done by someone else and not marked seen, as `{event_id, at, writer_id, item}`, newest first."""
    return [{"event_id": line.id, "at": line.at, "writer_id": line.writer_id, "item": row_json(name, by_id[line.item_id], labels.get(line.item_id, ()))}
            for line in review_service.unseen_done(database) if line.item_id in by_id]


def _put_origins(database: DeckDatabase, entries: Sequence[dict[str, Any]], items: Sequence[Item]) -> None:
    """Put `asked_words` and `started_by` on the row of each of `entries`, reading the record of those rows alone (`items` are every row of the book,
    for the title of a row another is needed by)."""
    shown = {entry["item"]["id"] for entry in entries}
    origins = row_origin_service.origins(database, [item for item in items if item.id in shown], titled=items)
    for entry in entries:
        entry["item"].update(origins[entry["item"]["id"]])


def _sent_about(database: DeckDatabase, item_id: int) -> list[tuple[str, str]]:
    """The words the operator sent about the row, as `(time, words)`."""
    return [(talk.sent_at, talk.words) for talk in talk_service.list_of(database, item_id)]


def _row_touch_of(database: DeckDatabase, item: Item, records: dict[int, list]) -> dict[str, Any] | None:
    """What the operator last said about the row (`rules/last_touch.py`)."""
    return row_touch(records.get(item.id or 0, ()), item.created_at, _sent_about(database, item.id or 0))


def _bundle_touch(database: DeckDatabase, bundle: dict[str, Any], by_id: dict[int | None, Item], records: dict[int, list]) -> dict[str, Any] | None:
    """What the operator last said about a row a bundle holds: `{at, words}`, None when they said nothing."""
    return newest_touch(_row_touch_of(database, by_id[number], records) for number in _bundle_rows(bundle) if number in by_id)


def _bundle_rows(bundle: dict[str, Any]) -> set[int]:
    """The rows a bundle holds."""
    return {entry["item"]["id"] for entry in bundle["entries"]}


def _unsent_of(name: str, database: DeckDatabase, by_id: dict[int | None, Item]) -> list[dict[str, Any]]:
    """The words of the operator's that are not known to be in a tab, each with the row they are about."""
    return [{"item": {"book": name, "id": talk.item_id, "title": by_id[talk.item_id].title}, "talk": talk.id, "words": talk.words, "sent_at": talk.sent_at,
             "state": talk.state.value, "reason": talk.reason, "tab_name": talk.tab_name}
            for talk in talk_service.list_unsent(database) if talk.item_id in by_id]


def read_your_turn(books: Sequence[tuple[str, DeckDatabase]]) -> dict[str, Any]:
    """`{open, answered, proposals, news, unsent, replies, changed_count, count}` over the books (each row of `open` says `recheck` when the tab that made the task is checking whether it is still needed: it is open past its due day and was asked about, `rules/request_recheck.py`); `count` is what waits for the operator to act: the open rows (questions and dos) and the bundles of proposals (a bundle that holds an entry the rules would refuse now, `blocked`, waits for its tab to mend it and is not counted). The sittings of unseen changes (`changed_count`) and the news of rows done are only looked at and are not counted. `open` is in the one order of what to do, each row with its
    `order_key` (the screen puts the rows of books it read at different times together by the same key). `answered` is the rows answered
    within the last `ANSWERED_KEEP_DAYS` days (`rules/fork_keeping.py`), newest first. `unsent` is the words not known to have reached a tab, newest first,
    each counted."""
    open_rows: list[dict[str, Any]] = []
    answered: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    news: list[dict[str, Any]] = []
    unsent: list[dict[str, Any]] = []
    replies: list[dict[str, Any]] = []
    changed_count = 0
    for name, database in books:
        part = kept_picture(name, database, f"your_turn:{database.is_company}", lambda: _of_book(name, database))
        open_rows += part["open"]
        answered += part["answered"]
        # whether the tab that put a proposal forward is still there is not the book's to say
        proposals += [{**bundle, "tab_alive": tab_is_alive(bundle["tab"])} for bundle in part["proposals"]]
        news += part["news"]
        unsent += part["unsent"]
        replies += part["replies"]
        changed_count += part["changed_count"]
    replies.sort(key=lambda line: line["at"], reverse=True)
    open_rows.sort(key=lambda row: row["order_key"])
    answered.sort(key=lambda row: row["item"]["updated_at"], reverse=True)
    news.sort(key=lambda line: (line["at"], line["event_id"]), reverse=True)
    unsent.sort(key=lambda line: line["sent_at"], reverse=True)
    return {"ok": True, "open": open_rows, "answered": answered, "proposals": proposals, "news": news, "unsent": unsent, "replies": replies,
            "changed_count": changed_count,
            "count": len(open_rows) + sum(1 for bundle in proposals if not bundle.get("blocked")) + len(unsent)}


def _of_book(name: str, database: DeckDatabase) -> dict[str, Any]:
    """What one book holds of "your turn", its open and answered rows in the order they were found."""
    open_rows: list[dict[str, Any]] = []
    answered: list[dict[str, Any]] = []
    changed_count = sitting_count(review_service.unseen_changes(database))
    items = read_service.list_items(database)
    by_id = {item.id: item for item in items}
    labels = read_service.labels_by_item(database)
    links = read_service.list_links(database)
    today = database.today()
    waited = read_service.list_for_waits(database)
    ranks = {item.id: place for place, item in enumerate(priority_order(waited, links, today))}
    heads = order_heads(waited, links, today)
    now = parse_time(database.now())
    waited_by_id = {item.id: item for item in waited}
    kinds = {item.id: kind for item in items if (kind := turn_kind(item, links, waited_by_id))}
    answered_ids = {item.id for item in items if item.id not in kinds and _is_answered_candidate(item)}
    dos = _dos_for(links, by_id)
    news = _news_of(name, database, by_id, labels)
    asked_ids = {item.id for item in items if is_rechecked(item)}
    shown_proposals = proposals_json(name, database, items, labels, for_operator=True)
    # only the records something below reads: a book keeps tens of thousands of lines
    read_rows = set(kinds) | asked_ids | (answered_ids if now is not None else set())
    read_rows.update(*(_bundle_rows(bundle) for bundle in shown_proposals))
    records = _events_by_row(database, read_rows)
    toward = {item.id: milestone_ids_of(item, by_id, links) for item in items if item.level is Level.PROJECT and item.id is not None}
    for item in items:
        if item.state is State.PROVISIONAL:
            continue
        if item.id in kinds:
            asked = _entry(name, item, labels, by_id, ranks, company_book=database.is_company)
            asked["kind"] = kinds[item.id]
            asked["order_key"] = order_key(heads.get(item.id, NO_PLACE_HEAD), ranks.get(item.id), asked["item"])
            asked["waiting_since"] = waiting_since(records.get(item.id or 0, ()), asked["item"]["created_at"])
            asked["milestones"] = _milestones_of(asked["path"], by_id, toward)
            asked["recheck"] = recheck_is_open(item, records.get(item.id or 0, ()))
            asked["last_touch"] = _row_touch_of(database, item, records)
            open_rows.append(asked)
        elif item.id in answered_ids and (now is None or answer_is_shown(item, records.get(item.id or 0, ()), now)):
            answered.append({**_entry(name, item, labels, by_id, ranks, company_book=database.is_company), "dos": dos.get(item.id or 0, [])})
    proposals = [{**bundle, "last_touch": _bundle_touch(database, bundle, by_id, records)} for bundle in shown_proposals]
    _put_origins(database, [*open_rows, *answered, *news], items)
    unseen = unseen_replies(database)
    mark_rows([*open_rows, *answered, *news], unseen)
    replies = reply_lines(name, unseen, by_id, labels, {entry["item"]["id"] for entry in [*open_rows, *answered, *news]})
    return {"open": open_rows, "answered": answered, "proposals": proposals, "news": news, "unsent": _unsent_of(name, database, by_id),
            "replies": replies, "changed_count": changed_count}
