import json
from dataclasses import dataclass
from pathlib import Path


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    text = Path(path).read_text(encoding="utf-8")
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)  # JSONDecodeError là ValueError
        if not isinstance(row, dict):
            raise ValueError(f"Dòng {number} không phải object JSON")
        if row.get("split") != "dev":
            raise SplitError(f"Dòng {number} không thuộc split dev")
        rows.append(row)
    return rows


def _failed_events(row: dict) -> list[dict]:
    """Event test_result trượt của một dòng trace, giữ nguyên thứ tự gốc."""
    events = row.get("events")
    if not isinstance(events, list):
        return []
    return [event for event in events
            if isinstance(event, dict) and event.get("type") == "test_result" and event.get("passed") is False]


def _first_tag(row: dict, failed: list[dict]) -> str | None:
    """Tag lỗi đầu tiên: ưu tiên failed_tags của dòng, sau đó tới tag của event trượt."""
    tags = row.get("failed_tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag:
                return tag
    for event in failed:
        for tag in event.get("failed_tags") or []:
            if isinstance(tag, str) and tag:
                return tag
    return None


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if type(min_size) is not int or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")
    for row in rows:
        if not isinstance(row, dict) or row.get("split") != "dev":
            raise SplitError("Chỉ gom cụm từ trace dev")

    groups: dict[str, dict] = {}
    for row in rows:
        if row.get("passed") is not False:
            continue
        task_id, family = row.get("task_id"), row.get("family")
        if not isinstance(task_id, str) or not task_id or not isinstance(family, str) or not family:
            continue
        failed = _failed_events(row)
        tag = _first_tag(row, failed)
        if tag is None:
            continue
        group = groups.setdefault(f"{family}:{tag}", {"task_ids": [], "evidence": [], "seen": set()})
        if task_id not in group["task_ids"]:
            group["task_ids"].append(task_id)
        for event in failed:
            marker = json.dumps(event, sort_keys=True)
            if (task_id, marker) in group["seen"]:
                continue
            group["seen"].add((task_id, marker))
            group["evidence"].append({"task_id": task_id, "split": "dev", "event": dict(event)})

    clusters = [Cluster(key=key, task_ids=sorted(group["task_ids"]),
                        evidence=sorted(group["evidence"], key=lambda item: item["task_id"]))
                for key, group in groups.items()
                if len(group["task_ids"]) >= min_size and len(group["evidence"]) >= 2]
    # Cụm lớn trước, hòa thì theo khóa: cùng trace luôn ra cùng thứ tự.
    clusters.sort(key=lambda cluster: (-len(cluster.task_ids), cluster.key))
    return clusters
