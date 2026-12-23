import argparse
import json
import re
import time
from pathlib import Path

CHILD_ID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


def read_events(path):
    import zstandard as zstd
    with path.open("rb") as f, zstd.ZstdDecompressor().stream_reader(f, read_across_frames=True) as s:
        raw = s.read().decode("utf8", errors="replace")
    lines = raw.split("\n")
    if raw and not raw.endswith("\n"):
        lines = lines[:-1]
    return [json.loads(line.rstrip("\r")) for line in lines if line.strip()]


def turn_segments(events):
    starts = [i for i, event in enumerate(events) if event.get("type") == "turn/start"]
    for start, stop in zip(starts, starts[1:] + [len(events)]):
        turn = (events[start].get("data") or {}).get("turn")
        yield turn, events[start + 1:stop]


def is_user(event):
    data = event.get("data") or {}
    return event.get("type") == "user/message" and (data.get("source") or {}).get("kind") == "user"


def text_content(parts):
    return "\n".join(part.get("text", "") for part in parts if part.get("type") == "text")


def turn_end(segment, turn):
    return next(
        (i for i, event in enumerate(segment)
         if event.get("type") == "turn/end" and (event.get("data") or {}).get("turn") == turn),
        None,
    )


def final_reply(segment, turn, end):
    result = {"end_seq": end.get("seq")}
    reason = ((end.get("data") or {}).get("reason") or {}).get("kind")
    if reason != "completed":
        return {"status": "turn_" + str(reason or "ended"), **result}
    for event in reversed(segment):
        data = event.get("data") or {}
        if event.get("type") == "assistant/message" and data.get("turn") == turn:
            message = data.get("message") or {}
            conclusion = text_content(message.get("content") or [])
            if conclusion.strip():
                return {
                    "status": "completed", **result,
                    "final_message_id": message.get("id"), "conclusion": conclusion,
                }
            break
    return {"status": "completed_without_final_answer", **result}


def extract(events, message_id=None, marker=None, *, catalog=None):
    matches = []
    for turn, segment in turn_segments(events):
        for i, event in enumerate(segment):
            if not is_user(event):
                continue
            data = event.get("data") or {}
            content = data.get("content") or []
            body = text_content(content) if isinstance(content, list) else content
            if (message_id is not None and data.get("id") == message_id) or (
                marker is not None and body.startswith(marker)
            ):
                matches.append((turn, segment, i, data.get("id")))
    if len(matches) > 1:
        return {"status": "ambiguous_multiple_matches"}
    if not matches:
        return {"status": "pending"}
    turn, segment, user_index, user_id = matches[0]
    identity = {"user_id": user_id, "turn": turn}
    after_user = segment[user_index + 1:]
    if any(is_user(event) for event in after_user):
        return {"status": "ambiguous_later_user_request", **identity}
    end_index = turn_end(after_user, turn)
    if end_index is None:
        return {"status": "pending", **identity}
    before_end = after_user[:end_index]
    reply = final_reply(before_end, turn, after_user[end_index])
    if catalog is not None and reply["status"] == "completed":
        for event in before_end:
            if event.get("type") == "subagent/catalog":
                data = event.get("data") or {}
                child_id, name = data.get("childId"), data.get("name")
                if isinstance(child_id, str) and CHILD_ID.fullmatch(child_id) and isinstance(name, str):
                    catalog[child_id] = name
    return {**reply, **identity}


def extract_child(events):
    turns = list(turn_segments(events))
    if not turns:
        return {"status": "pending_turn_start"}
    turn, segment = turns[-1]
    end_index = turn_end(segment, turn)
    if end_index is None:
        return {"status": "pending_turn_end"}
    reply = final_reply(segment[:end_index], turn, segment[end_index])
    result = {"status": reply["status"]}
    if reply["status"] == "completed":
        result["conclusion"] = reply["conclusion"].strip()
    return result


def read_cached(path, cache, parse):
    stat = path.stat()
    stamp = stat.st_mtime_ns, stat.st_size
    cached = cache.get(path)
    if cached is None or cached[0] != stamp:
        cached = cache[path] = (stamp, parse(read_events(path)))
    return cached[1]


def read_children(parent, catalog, session_path, cache):
    if parent["status"] != "completed":
        status = "pending" if parent["status"] == "pending" else "parent_" + parent["status"]
        return {"status": status, "parent": parent, "children": []}
    if not catalog:
        return {"status": "no_children", "parent": parent, "children": []}

    import zstandard as zstd
    root = session_path.parent.parent.resolve()
    children = []
    for child_id, name in catalog.items():
        path = root / child_id / "session.v4.jsonl.zstd"
        try:
            if path.parent.is_symlink() or path.is_symlink() or path.resolve() != path:
                result = {"status": "unsafe_path"}
            else:
                result = read_cached(path, cache, extract_child)
        except FileNotFoundError:
            cache.pop(path, None)
            result = {"status": "pending_missing"}
        except (zstd.ZstdError, PermissionError):
            cache.pop(path, None)
            raise
        except Exception as exc:
            result = {"status": "read_failed", "error": str(exc)}
        children.append({"name": name, "childId": child_id, **result})

    statuses = {child["status"] for child in children}
    if statuses == {"completed"}:
        status = "completed"
    elif statuses <= {"completed", "pending_missing", "pending_turn_start", "pending_turn_end"}:
        status = "pending"
    else:
        status = "children_incomplete"
    return {"status": status, "parent": parent, "children": children}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--session', type=Path, required=True, help='已核准会话的 session.v4.jsonl.zstd 路径')
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--message-id")
    group.add_argument("--marker")
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--include-children", action="store_true")
    args = ap.parse_args()
    session = args.session.resolve(strict=True)
    if session.name != "session.v4.jsonl.zstd" or not session.is_file():
        ap.error("需要当前会话的 session.v4.jsonl.zstd")
    if not (args.message_id or args.marker or "").strip():
        ap.error("标记或消息 ID 不能为空")
    deadline = time.monotonic() + args.timeout
    cache = {}

    def parse_parent(events):
        catalog = {} if args.include_children else None
        return extract(events, args.message_id, args.marker, catalog=catalog), catalog

    import zstandard as zstd
    while True:
        try:
            try:
                parent, catalog = read_cached(session, cache, parse_parent)
            except FileNotFoundError:
                if not args.include_children:
                    raise
                cache.pop(session, None)
                parent, catalog = {"status": "pending"}, {}
            result = read_children(parent, catalog, session, cache) if args.include_children else parent
            if result["status"] != "pending":
                print(json.dumps(result, ensure_ascii=False))
                return 0 if result["status"] == "completed" else 1
        except KeyboardInterrupt:
            print(json.dumps({"status": "interrupted"}))
            return 130
        except (zstd.ZstdError, PermissionError) as exc:
            cache.pop(session, None)
            if time.monotonic() >= deadline:
                print(json.dumps({"status": "read_failed", "error": str(exc)}, ensure_ascii=False))
                return 2
            time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))
            continue
        except Exception as exc:
            print(json.dumps({"status": "read_failed", "error": str(exc)}, ensure_ascii=False))
            return 2
        if time.monotonic() >= deadline:
            details = result if args.include_children else {}
            print(json.dumps({**details, "status": "timeout"}, ensure_ascii=False))
            return 1
        time.sleep(min(5.0, max(0.05, deadline - time.monotonic())))

if __name__ == "__main__":
    raise SystemExit(main())
