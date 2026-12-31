"""The long record rows kept between reads (backend/jsonl/record_row_cache.py), as the history GET and the stream's replay
read them.

Held here:
1. What a screen is sent is byte for byte what reading the records anew gives, on the first read and on later ones.
2. A later read parses no long row again, whether the record grew or not; rows long and short mix.
3. Nothing old is given for a record that shrank, was replaced or rewritten, for another conversation, for a row that
   was being written, or for another language.
4. What a caller writes into an event does not stay.
5. What is kept stays under its limit, and no body of an image is kept.
6. Several threads can read while the record grows.
"""
import json
import os
import threading

import pytest

import backend.jsonl.routes as jr
import backend.routes.unified_stream as us
from backend.jsonl import chain, history, jsonl_tail, message_window
from backend.jsonl.record_row_cache import KEEP_ROW_CHARS_MIN, RecordRowCache

SID = "ses_row_cache"


class _Anew:
    """Reading without anything kept: every row from disk, its tool results cut as the screen is sent them."""

    def rows_backward(self, path, end, language):
        for text, start, row_end in jsonl_tail.rows_backward(path, end):
            yield jr._history_row_events(text, language), start, row_end


def _line(row: dict) -> str:
    return json.dumps(row, ensure_ascii=False) + "\n"


def _user(uuid: str, text: str | None = None) -> dict:
    return {"type": "user", "uuid": uuid, "message": {"content": text or uuid}}


def _every_kind(name: str) -> list[dict]:
    """Rows of every shape the screen is sent, with the ones that are cut short."""
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "A" * 5000}}
    return [
        _user(f"{name}-ask", "頼み\u2028の続き"),
        {"type": "assistant", "uuid": f"{name}-a1", "message": {"id": f"{name}-m", "stop_reason": "tool_use", "content": [
            {"type": "thinking", "thinking": "考え", "signature": "s" * 100},
            {"type": "text", "text": "I will now read the file and then fix the bug that is in it for you."},
            {"type": "tool_use", "id": f"{name}-q", "name": "AskUserQuestion", "input": {"questions": []}}]}},
        {"type": "user", "uuid": f"{name}-r1", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"{name}-q", "content": "x" * 5000}]}},
        {"type": "user", "uuid": f"{name}-r2", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"{name}-q", "content": [{"type": "text", "text": "y" * 1500},
                                                                            image, {"type": "text", "text": "z" * 900}]}]}},
        {"type": "user", "uuid": f"{name}-r3", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"{name}-q", "content": [image]}]}},
        {"type": "attachment", "uuid": f"{name}-img",
         "attachment": {"type": "file", "filename": "a.png", "content": {"type": "image", "file": {"base64": "B" * 900}}}},
        {"type": "system", "subtype": "compact_boundary", "uuid": f"{name}-compact"},
        {"type": "queue-operation", "operation": "enqueue",
         "content": "<task-notification><task-id>t1</task-id><summary>done (exit code 0)</summary></task-notification>"},
        {"type": "mode", "mode": "normal"},
        {"type": "assistant", "uuid": f"{name}-a2", "message": {"id": f"{name}-n", "stop_reason": "end_turn",
                                                              "content": [{"type": "text", "text": "できました"}]}},
    ]


def _append(path, *rows) -> None:
    with path.open("a", encoding="utf-8") as record:
        record.write("".join(_line(row) for row in rows))


def _read(cache: RecordRowCache, path, language: str | None = None, end: int | None = None):
    return list(cache.rows_backward(path, end, language))


def _anew(path, language: str | None = None, end: int | None = None):
    return list(_Anew().rows_backward(path, end, language))


def _counting_cache(**limits) -> tuple[RecordRowCache, list[str]]:
    """A cache that keeps every row unless told otherwise, and the lines it parsed."""
    read: list[str] = []

    def events_of(text, language):
        read.append(text)
        return jr._history_row_events(text, language)

    return RecordRowCache(events_of, **{"keep_row_chars_min": 0} | limits), read


@pytest.fixture(params=[0, 1000], ids=["every row kept", "long rows kept"])
def screen(request, isolated_state, monkeypatch, tmp_path):
    """What both doors send for a tab whose conversation is `current[0]`, with the cache in use or without."""
    current = [tmp_path / "one.jsonl"]
    cache = RecordRowCache(jr._history_row_events, keep_row_chars_min=request.param)
    monkeypatch.setattr(jr, "jsonl_path_for_session", lambda sid: current[0])
    monkeypatch.setattr(jr, "session_language", lambda sid: "日本語")
    monkeypatch.setattr(us, "session_language", lambda sid: "日本語")
    monkeypatch.setattr(jr, "current_corr_id", lambda: "corr")
    monkeypatch.setattr(jr, "HISTORY_WINDOW_MESSAGES", 8)
    monkeypatch.setattr(us, "HISTORY_WINDOW_MESSAGES", 8)

    def sent(rows, **asked) -> str:
        monkeypatch.setattr(jr, "history_rows", rows)
        monkeypatch.setattr(us, "history_rows", rows)
        query = {"from_pos": None, "since": None, "after": None, "before": None} | asked
        answers = [jr.get_chat_history(SID, **query), us._replay_frames(SID, asked.get("since"))]
        return json.dumps(answers, ensure_ascii=False)

    def same(**asked) -> dict:
        """Both doors answer as without the cache; → the history's answer."""
        kept = sent(cache, **asked)
        assert kept == sent(_Anew(), **asked), asked
        return json.loads(kept)[0]

    return current, same


def test_a_screen_is_sent_the_same_bytes_as_reading_the_records_anew(screen):
    current, same = screen
    _append(current[0], *_every_kind("a"), *_every_kind("b"), *_every_kind("c"))
    first = same()
    assert first == same()
    positions = first["positions"]
    for asked in ({"since": positions[2]}, {"after": positions[-3]}, {"from_pos": positions[1]},
                  {"before": positions[0]}, {"before": positions[4]}, {"since": 1}):
        same(**asked)
        same(**asked)
    oldest = first
    while oldest["events"]:  # reading back to the head, window by window
        oldest = same(before=oldest["positions"][0])
    _append(current[0], *_every_kind("d"))
    grown = same()
    assert grown["pos"] > first["pos"]
    same(since=first["pos"])
    same(before=grown["positions"][0])


def test_another_conversation_is_read_in_place_of_the_former(screen, tmp_path):
    current, same = screen
    _append(current[0], _user("old-1"), _user("old-2"))
    same()
    history.record_end(SID, current[0].stem, str(current[0]))
    current[0] = tmp_path / "two.jsonl"
    _append(current[0], _user("new-1"))
    assert [event["text"] for event in same()["events"]] == ["old-1", "old-2", "new-1"]


def _long(uuid: str) -> dict:
    """A row long enough to be kept as the cache is set by default."""
    image = {"type": "image", "source": {"type": "base64", "data": "A" * KEEP_ROW_CHARS_MIN}}
    return {"type": "user", "uuid": uuid, "message": {"content": [
        {"type": "tool_result", "tool_use_id": uuid, "content": [image]}]}}


def _uuids(lines: list[str]) -> list[str]:
    return [json.loads(line)["uuid"] for line in lines]


def test_long_and_short_rows_mixed_read_the_same_and_no_long_row_is_parsed_twice(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, _long("l1"), _user("s1"), _user("s2"), _long("l2"), _long("l3"), _user("s3"))
    cache, read = _counting_cache(keep_row_chars_min=KEEP_ROW_CHARS_MIN)
    assert _read(cache, path) == _anew(path)
    del read[:]
    assert _read(cache, path) == _anew(path) and _uuids(read) == ["s3", "s2", "s1"]
    for end in [end for _events, _start, end in _anew(path)]:
        for asked in (end, end - 1, end + 1):
            assert _read(cache, path, end=asked) == _anew(path, end=asked), asked
    _append(path, _user("s4"), _long("l4"))
    del read[:]
    assert _read(cache, path) == _anew(path) and _uuids(read) == ["l4", "s4", "s3", "s2", "s1"]
    del read[:]
    assert _read(cache, path) == _anew(path) and _uuids(read) == ["s4", "s3", "s2", "s1"]


def test_a_kept_row_rewritten_behind_the_newest_one_is_seen(tmp_path):
    """An older long row written over with another of the same length, the newest kept row left, more appended."""
    path = tmp_path / "a.jsonl"
    _append(path, _long("l1"), _user("s1"), _long("l2"))
    cache, _read_rows = _counting_cache(keep_row_chars_min=KEEP_ROW_CHARS_MIN)
    before = _read(cache, path)
    text = path.read_text(encoding="utf-8").replace('"l1"', '"m1"')
    with path.open("r+", encoding="utf-8") as record:
        record.write(text + _line(_user("s2")))
    assert _read(cache, path) == _anew(path)
    assert _read(cache, path)[-1] != before[-1]


def test_a_later_read_makes_events_only_of_the_rows_appended_since(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, _user("u1"), _user("u2"))
    cache, read = _counting_cache()
    _read(cache, path)
    del read[:]
    assert _read(cache, path) == _anew(path) and read == []
    _append(path, _user("u3"), _user("u4"))
    assert _read(cache, path) == _anew(path)
    assert _uuids(read) == ["u4", "u3"]


def test_a_row_being_written_is_read_once_it_is_whole(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, _user("u1"))
    cache, _read_rows = _counting_cache()
    _read(cache, path)
    whole = _line(_user("u2"))
    with path.open("a", encoding="utf-8") as record:
        record.write(whole[:10])
    assert _read(cache, path) == _anew(path) and len(_read(cache, path)) == 1
    with path.open("a", encoding="utf-8") as record:
        record.write(whole[10:])
    assert _read(cache, path) == _anew(path) and len(_read(cache, path)) == 2


def _shrink(path):
    os.truncate(path, len(_line(_user("u1"))))


def _replace_with_a_file_of_the_same_size(path):
    other = path.with_suffix(".new")
    other.write_text(path.read_text(encoding="utf-8").replace("u1", "v1").replace("u2", "v2"), encoding="utf-8")
    os.replace(other, path)


def _rewrite_in_place_with_the_same_size(path):
    text = path.read_text(encoding="utf-8").replace("u2", "w2")
    with path.open("r+", encoding="utf-8") as record:
        record.write(text)


def _rewrite_in_place_and_longer(path):
    """The same file written over with other rows of the same lengths, so that each kept position is a row's end again."""
    with path.open("r+", encoding="utf-8") as record:
        record.truncate(0)
        record.write("".join(_line(_user(name)) for name in ("v1", "v2", "v3")))


@pytest.mark.parametrize("change", [_shrink, _replace_with_a_file_of_the_same_size,
                                    _rewrite_in_place_with_the_same_size, _rewrite_in_place_and_longer])
def test_nothing_old_is_given_for_a_record_that_is_not_the_one_read(tmp_path, change):
    path = tmp_path / "a.jsonl"
    _append(path, _user("u1"), _user("u2"))
    cache, _read_rows = _counting_cache()
    before = _read(cache, path)
    stat = path.stat()
    change(path)
    if path.stat().st_size == stat.st_size:  # a rewrite within one tick of the clock would look like no change
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert _read(cache, path) == _anew(path) != before


def test_a_record_that_is_gone_gives_nothing(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, _user("u1"))
    cache, _read_rows = _counting_cache()
    _read(cache, path)
    path.unlink()
    assert _read(cache, path) == [] and cache.kept_bytes == 0


def test_a_change_of_language_makes_the_events_anew(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, *_every_kind("a"))
    cache, _read_rows = _counting_cache()
    english = _read(cache, path, "english")
    japanese = _read(cache, path, "日本語")
    assert japanese == _anew(path, "日本語") != english
    assert _read(cache, path, "english") == english


def test_what_a_caller_writes_into_an_event_does_not_stay(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, *_every_kind("a"))
    cache, _read_rows = _counting_cache()
    for _ in range(2):  # the answer that was read from disk, and one that was taken from what is kept
        for events, _start, _end in _read(cache, path):
            for event in events:
                event["sid"] = "written"
                for block in (event.get("message") or {}).get("content") or []:
                    block.clear()
        assert _read(cache, path) == _anew(path)


def test_the_record_read_longest_ago_is_dropped_first(tmp_path):
    paths = [tmp_path / f"{name}.jsonl" for name in "abc"]
    for path in paths:
        _append(path, *[_user(f"{path.stem}{i}", "t" * 500) for i in range(4)])
    cache, read = _counting_cache()
    _read(cache, paths[0])
    one = cache.kept_bytes
    cache, read = _counting_cache(total_bytes_limit=one * 2)
    for path in (paths[0], paths[1], paths[0], paths[2]):
        _read(cache, path)
    assert cache.kept_bytes <= one * 2
    del read[:]
    _read(cache, paths[0])
    assert read == []
    _read(cache, paths[1])
    assert len(read) == 4


def test_a_record_larger_than_the_limit_keeps_its_newest_rows_and_answers_whole(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, *[_user(f"u{i}", "t" * 500) for i in range(40)])
    cache, read = _counting_cache(total_bytes_limit=5000)
    assert _read(cache, path) == _anew(path)
    assert 0 < cache.kept_bytes <= 5000
    _append(path, _user("last"))
    assert _read(cache, path) == _anew(path)
    del read[:]
    assert next(cache.rows_backward(path, None, None))[0][0]["text"] == "last" and read == []


def test_the_body_of_an_image_is_not_kept(tmp_path):
    path = tmp_path / "a.jsonl"
    body = "A" * 200_000
    _append(path,
            {"type": "user", "uuid": "result", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": [
                {"type": "image", "source": {"type": "base64", "data": body}}]}]}},
            {"type": "attachment", "uuid": "file",
             "attachment": {"type": "file", "content": {"type": "image", "file": {"base64": body}}}},
            {"type": "user", "uuid": "document", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": [
                {"type": "document", "source": {"data": body * 2}}]}]}})
    cache, read = _counting_cache()
    assert _read(cache, path) == _anew(path)
    assert cache.kept_bytes < 2000
    del read[:]
    assert _read(cache, path) == _anew(path)
    assert [json.loads(text)["uuid"] for text in read] == ["document", "file"]


def test_reads_from_several_threads_while_the_record_grows(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, _user("u0"))
    cache = RecordRowCache(jr._history_row_events, keep_row_chars_min=300, total_bytes_limit=20_000)
    wrong: list[str] = []
    done = threading.Event()

    def reader():
        while not done.is_set():
            ids = [int(events[0]["uuid"][1:]) for events, _start, _end in _read(cache, path)]
            if ids != list(range(ids[0], -1, -1)):
                wrong.append(f"{ids[:5]}… of {len(ids)}")

    readers = [threading.Thread(target=reader) for _ in range(4)]
    for thread in readers:
        thread.start()
    try:
        for i in range(1, 200):
            _append(path, _user(f"u{i}", "t" * 500 if i % 3 == 0 else None))
    finally:
        done.set()
        for thread in readers:
            thread.join()
    assert wrong == []
    assert _read(cache, path) == _anew(path) and len(_read(cache, path)) == 200
    assert cache.kept_bytes <= 20_000


def test_the_window_reads_the_same_with_the_cache_and_without(tmp_path):
    path = tmp_path / "a.jsonl"
    _append(path, *_every_kind("a"), *_every_kind("b"))
    segments = [chain.Segment(path, 100)]
    cache = RecordRowCache(message_window.row_events, keep_row_chars_min=0)
    plain = message_window.read_window(segments, message_count=3, max_rows=50)
    for _ in range(2):
        assert message_window.read_window(segments, message_count=3, max_rows=50, cache=cache) == plain
