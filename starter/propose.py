import json
import re
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

EVENT_FIELDS = ("suite", "passed", "attempt", "failed_tags")

SYSTEM_MESSAGE = (
    "You improve the instructions of a Python bugfix agent. The user message is JSON with the "
    "agent's current configuration and up to three summaries of repeated failures on development "
    "tasks. Propose exactly one small change that addresses the most common failure without "
    "hurting other task families. Reply with one JSON object and nothing else, with exactly these "
    "keys: change_type (edit_prompt, add_skill or add_memory), target_file (system_prompt.md, "
    "skills/<name>.md or memory.jsonl), content (for edit_prompt the full new prompt, for add_skill "
    "the new Markdown file, for add_memory one to five JSON object lines), target_cluster (a card "
    "key), hypothesis, predicted_delta_pp (number), predicted_token_change_pct (number)."
)


def _config_files(config_dir: Path) -> dict[str, str]:
    """Nội dung prompt, skill và memory của snapshot, khóa là đường dẫn tương đối."""
    config_dir = Path(config_dir)
    files = {}
    prompt = config_dir / "system_prompt.md"
    if prompt.is_file():
        files["system_prompt.md"] = prompt.read_text(encoding="utf-8")
    skills = config_dir / "skills"
    if skills.is_dir():
        for path in sorted(skills.glob("*.md")):
            if path.is_file() and not path.is_symlink():
                files["skills/" + path.name] = path.read_text(encoding="utf-8")
    memory = config_dir / "memory.jsonl"
    if memory.is_file():
        files["memory.jsonl"] = memory.read_text(encoding="utf-8")
    return files


def _card(cluster: dict) -> dict:
    events = []
    for item in cluster.get("evidence") or []:
        event = item.get("event") if isinstance(item, dict) else None
        if isinstance(event, dict):
            events.append({key: event[key] for key in EVENT_FIELDS if key in event})
    return {"key": cluster["key"], "count": len(cluster.get("task_ids") or []), "events": events}


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if type(max_cards) is not int:
        raise ValueError("max_cards phải là số nguyên")
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm dev")
        for item in cluster.get("evidence") or []:
            if isinstance(item, dict) and item.get("split", "dev") != "dev":
                raise ValueError("Evidence ngoài dev")
    limit = max(0, min(3, max_cards))
    cards = [_card(cluster) for cluster in clusters[:limit]]
    payload = {"split": "dev", "cards": cards, "config": _config_files(config_dir)}
    return [
        {"role": "system", "content": SYSTEM_MESSAGE},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


def _lf(text: str) -> str:
    return text.replace("\r\n", "\n")


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError("Thư mục ứng viên đã tồn tại")
    if not base_dir.is_dir():
        raise ValueError("Thiếu snapshot gốc")
    kind, target, content = proposal.change_type, proposal.target_file, proposal.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Thay đổi rỗng")

    source = base_dir / target
    if kind == "edit_prompt":
        if target != "system_prompt.md":
            raise ValueError("edit_prompt chỉ sửa system_prompt.md")
        before = source.read_text(encoding="utf-8")
        after = content
    elif kind == "add_skill":
        if not re.fullmatch(r"skills/[\w-]+\.md", target):
            raise ValueError("Tên skill không hợp lệ")
        if source.exists():
            raise ValueError("Skill đã tồn tại")
        before, after = "", content
    elif kind == "add_memory":
        if target != "memory.jsonl":
            raise ValueError("add_memory chỉ nối memory.jsonl")
        lines = [line.strip() for line in _lf(content).split("\n") if line.strip()]
        if not 1 <= len(lines) <= 5 or any(not isinstance(json.loads(line), dict) for line in lines):
            raise ValueError("Memory cần từ 1 đến 5 đối tượng JSON")
        before = source.read_text(encoding="utf-8") if source.exists() else ""
        prefix = before if not before or before.endswith("\n") else before + "\n"
        after = prefix + "\n".join(lines) + "\n"
    else:
        raise ValueError("change_type không hợp lệ")
    if _lf(after) == _lf(before):
        raise ValueError("Thay đổi rỗng")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(base_dir, out_dir, ignore=shutil.ignore_patterns("__pycache__"))
    try:
        destination = out_dir / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open(destination, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(after)
        write_candidate_record(out_dir, proposal, before, after)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return out_dir
