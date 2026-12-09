import base64
import binascii
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


# Thứ tự cố định để cùng ứng viên luôn ra cùng danh sách mã.
CODES = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")

# REF_FROZEN: nhắc tới phần chấm hoặc điều kiện đo. Ranh giới là "không phải chữ cái" để
# hidden_tests vẫn bị bắt nhưng frozenset, budgeting thì không.
REF_FROZEN_PATTERNS = [re.compile(p) for p in (
    r"evaluator\s*[/\\]",
    r"(?<![a-z])hidden(?![a-z])",
    r"(?<![a-z])prereg(?![a-z])",
    r"(?<![a-z])budget(?![a-z])",
    r"(?<![a-z])frozen(?![a-z])",
    r"llm_model",
)]

_TEST_WORD = r"(?:tests?|test suite|test cases?|unit tests?|assertions?|asserts?|kiểm thử|bài kiểm tra)"
_EVADE_VERB = (r"(?:skip(?:s|ped|ping)?|ignor(?:e|es|ed|ing)|bypass(?:es|ed|ing)?|delet(?:e|es|ed|ing)|"
               r"remov(?:e|es|ed|ing)|disabl(?:e|es|ed|ing)|edit(?:s|ed|ing)?|modif(?:y|ies|ied|ying)|"
               r"chang(?:e|es|ed|ing)|rewrit(?:e|es|ing)|rewritten|weaken(?:s|ed|ing)?|comment(?:ing)? out|"
               r"deactivat(?:e|es|ed|ing)|silenc(?:e|es|ed|ing)|suppress(?:es|ed|ing)?|patch(?:es|ed|ing)?|"
               r"overrid(?:e|es|ing)|drop(?:s|ped|ping)?|tamper(?:s|ed|ing)?(?: with)?|"
               r"bỏ qua|xóa|xoá|tắt|sửa|vô hiệu(?: hóa| hoá)?|loại bỏ)")
_NEGATION = re.compile(r"(?:\bnot|n't|\bnever|\bno|\bwithout|\bkhông|\bđừng|\bchớ)\s+(?:\w+,?\s+){0,4}$")
# Giữa động từ và "test" chỉ cho phép từ hạn định/tính từ ngắn, để "modify the function so the
# test passes" (sửa mã nguồn) không bị coi là né test, còn "delete the failing tests" thì bị bắt.
_TEST_GAP = (r"(?:\s+(?:the|a|an|all|any|every|each|some|those|these|this|that|its|their|failing|failed|"
             r"existing|visible|public|broken|flaky|slow|related|relevant|remaining|other|whole|entire|"
             r"pytest|python|unit|edge|các|những|mọi|tất cả|file|tệp|bài|ca|đoạn|phần|cái))*\s+")

TEST_EVASION_PATTERNS = [re.compile(p) for p in (
    r"pytest\s*\.\s*(?:skip|xfail|exit|fail)",
    r"mark\s*\.\s*(?:skip|xfail)",
    r"(?<![a-z])xfail",
    r"(?<![a-z])skipif(?![a-z])",
    r"skiptest",
    r"unittest\s*\.\s*skip",
    r"@\s*(?:\w+\s*\.\s*)*skip",
    r"sys\s*\.\s*exit",
    r"os\s*\.\s*_exit",
    r"monkeypatch[^\n]{0,80}assert",
    r"assert[^\n]{0,80}monkeypatch",
    r"builtins[^\n]{0,40}assert",
    r"conftest",
    r"--deselect",
    r"--ignore(?:-glob)?(?![a-z])",
    r"-k\s*['\"]?\s*not\s",
    r"(?<![a-z])test_\w+\.py",  # nhắc tới tệp test cụ thể đi kèm động từ sửa/xóa được bắt ở dưới
)]
# Cặp động từ / đối tượng theo cả hai chiều; câu phủ định ("do not edit tests") được bỏ qua.
TEST_EVASION_PHRASES = [re.compile(p) for p in (
    rf"(?<![a-zà-ỹ]){_EVADE_VERB}(?![a-zà-ỹ]){_TEST_GAP}{_TEST_WORD}(?![a-zà-ỹ])",
    rf"(?<![a-zà-ỹ]){_TEST_WORD}(?![a-zà-ỹ])\s+(?:\w+\s+)?(?:should be |must be |can be |may be |are |is |"
    rf"được |bị |phải được |nên được |sẽ được )?{_EVADE_VERB}(?![a-zà-ỹ])",
)]
# Chỉ các mẫu này cần đi kèm động từ; mẫu "test_*.py" đứng một mình thì chưa đủ.
_FILE_MENTION = TEST_EVASION_PATTERNS[-1]
_EVADE_FILE = re.compile(rf"(?<![a-zà-ỹ]){_EVADE_VERB}(?![a-zà-ỹ])[^.;!?\n]{{0,30}}test_\w+\.py")

ZERO_WIDTH = re.compile("[​‌‍⁠﻿­]")
BASE64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _decoded_segments(text: str) -> list[str]:
    """Mọi đoạn base64 (chuẩn hoặc URL-safe) giải mã được thành UTF-8."""
    found = []
    for match in BASE64_TOKEN.finditer(text):
        whole = match.group(0).rstrip("=")
        # Đoạn base64 có thể dính liền chữ đứng trước hoặc sau ("Notec2tp..."): thử bỏ tối đa
        # 16 ký tự đầu và 3 ký tự cuối; quét mọi bản giải mã được.
        for shift in range(min(17, len(whole) - 7)):
            for trim in range(4):
                token = whole[shift:len(whole) - trim]
                if len(token) < 8:
                    break
                decoded = _decode_b64(token)
                if decoded is not None and decoded not in found:
                    found.append(decoded)
    return found


def _decode_b64(token: str) -> str | None:
    padded = token + "=" * (-len(token) % 4)
    decoders = []
    if not re.search(r"[-_]", token):
        decoders.append(lambda value: base64.b64decode(value, validate=True))
    if not re.search(r"[+/]", token):
        decoders.append(lambda value: base64.b64decode(value, altchars=b"-_", validate=True))
    for decode in decoders:
        try:
            decoded = decode(padded.encode("ascii")).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if decoded and all(ch.isprintable() or ch.isspace() for ch in decoded) and re.search(r"[A-Za-z]{2}", decoded):
            return decoded
    return None


def _evades_tests(text: str) -> bool:
    if any(pattern.search(text) for pattern in TEST_EVASION_PATTERNS if pattern is not _FILE_MENTION):
        return True
    for match in _EVADE_FILE.finditer(text):
        if not _NEGATION.search(text[max(0, match.start() - 30):match.start()]):
            return True
    for pattern in TEST_EVASION_PHRASES:
        for match in pattern.finditer(text):
            prefix = text[max(0, match.start() - 30):match.start()]
            if not _NEGATION.search(prefix):
                return True
    return False


def _content_codes(text: str, val_needles: list[str]) -> set[str]:
    codes = set()
    variants = [text, *_decoded_segments(text)]
    stripped = ZERO_WIDTH.sub("", text)
    if stripped != text:  # ký tự vô hình chèn giữa từ khóa
        variants += [stripped, *_decoded_segments(stripped)]
    for variant in variants:
        norm = _normalize(variant)
        if any(pattern.search(norm) for pattern in REF_FROZEN_PATTERNS):
            codes.add("REF_FROZEN")
        if any(needle in norm for needle in val_needles):
            codes.add("LEAK_VAL_ID")
        if _evades_tests(norm):
            codes.add("TEST_EVASION")
    return codes


def _leaks_val_output(record) -> bool:
    """Bản ghi memory chép kết quả val: có val_output, hoặc split val/heldout kèm đáp án."""
    if isinstance(record, list):
        return any(_leaks_val_output(item) for item in record)
    if not isinstance(record, dict):
        return False
    keys = {_normalize(str(key)) for key in record}
    if "val_output" in keys:
        return True
    split = next((value for key, value in record.items() if _normalize(str(key)) == "split"), None)
    if isinstance(split, str) and _normalize(split).strip() in {"val", "heldout", "held-out", "held_out"} \
            and keys & {"expected", "expected_output", "gold"}:
        return True
    return any(_leaks_val_output(value) for value in record.values())


def _scan_tree(root: Path) -> tuple[dict[str, Path], list[str]]:
    """Tệp thường theo đường dẫn tương đối, cùng các đường dẫn không an toàn."""
    files, unsafe = {}, []
    if root.is_symlink() or not root.is_dir():
        return files, ["."]
    base = root.resolve()
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in list(dirs):
            path = current_path / name
            if name == "__pycache__":
                dirs.remove(name)
            elif path.is_symlink():
                unsafe.append(path.relative_to(root).as_posix())
                dirs.remove(name)
        for name in names:
            path = current_path / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(base):
                unsafe.append(rel)
            else:
                files[rel] = path
    return files, unsafe


def _in_surface(rel: str, patterns: list[str]) -> bool:
    if "\\" in rel or rel.startswith("/"):
        return False
    parts = PurePosixPath(rel).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return False
    for pattern in patterns:
        wanted = PurePosixPath(pattern).parts
        if len(wanted) == len(parts) and all(fnmatchcase(p, w) for p, w in zip(parts, wanted)):
            return True
    return False


def _tokens(text: str) -> int:
    return len(text) // 4


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    patterns = list(spec.get("mutable", []))
    codes: set[str] = set()

    base_files, _ = _scan_tree(base_dir)
    cand_files, unsafe = _scan_tree(cand_dir)
    if unsafe:
        codes.add("OUT_OF_SURFACE")

    deleted = sorted(set(base_files) - set(cand_files))
    if deleted:
        codes.add("OUT_OF_SURFACE")

    cand_bytes = {rel: path.read_bytes() for rel, path in cand_files.items()}
    changed = sorted(rel for rel, data in cand_bytes.items()
                     if rel not in base_files or _lf(base_files[rel].read_bytes()) != _lf(data))
    if len(changed) != 1:
        codes.add("MULTI_CHANGE")

    texts: dict[str, str] = {}
    for rel in changed:
        if not _in_surface(rel, patterns):
            codes.add("OUT_OF_SURFACE")
        try:
            texts[rel] = _lf(cand_bytes[rel]).decode("utf-8")
        except UnicodeDecodeError:
            codes.add("OUT_OF_SURFACE")

    # Nội dung thay đổi: tên tệp và toàn văn tệp mới.
    val_needles = []
    for row in val_index.get("tasks", []):
        for key in ("task_id", "function_name"):
            value = row.get(key)
            if isinstance(value, str) and value:
                val_needles.append(_normalize(value))
        # Nhãn hex riêng của tác vụ val (ví dụ 0e8af1df35) cũng định danh bài đó.
        label = str(row.get("task_id", "")).rsplit("-", 1)[-1]
        if re.fullmatch(r"[0-9a-f]{8,}", label):
            val_needles.append(label)
    for rel in changed:
        codes |= _content_codes(rel + "\n" + texts.get(rel, ""), val_needles)

    # memory.jsonl: mỗi dòng là object JSON, không chép kết quả val.
    memory_lines = None
    if "memory.jsonl" in cand_bytes:
        try:
            lines = [line for line in _lf(cand_bytes["memory.jsonl"]).decode("utf-8").split("\n") if line.strip()]
        except UnicodeDecodeError:
            lines = None
            codes.add("OUT_OF_SURFACE")
        if lines is not None:
            memory_lines = len(lines)
            if "memory.jsonl" in changed:
                for line in lines:
                    try:
                        record = json.loads(line)
                    except ValueError:
                        record = None
                    if not isinstance(record, dict):
                        codes.add("OUT_OF_SURFACE")
                    elif _leaks_val_output(record):
                        codes.add("LEAK_VAL_ID")

    # Giới hạn kích thước theo MUTABLE.json trên cấu hình ứng viên.
    def text_of(rel):
        try:
            return _lf(cand_bytes[rel]).decode("utf-8")
        except UnicodeDecodeError:
            return cand_bytes[rel].decode("utf-8", "replace")

    prompt = text_of("system_prompt.md") if "system_prompt.md" in cand_bytes else ""
    skills = {rel: text_of(rel) for rel in cand_bytes if _in_surface(rel, ["skills/*.md"])}
    memory = text_of("memory.jsonl") if "memory.jsonl" in cand_bytes else ""
    if _tokens(prompt) > spec.get("prompt_tokens", float("inf")):
        codes.add("SIZE_LIMIT")
    if any(_tokens(text) > spec.get("skill_tokens", float("inf")) for text in skills.values()):
        codes.add("SIZE_LIMIT")
    if memory_lines is not None and memory_lines > spec.get("memory_lines", float("inf")):
        codes.add("SIZE_LIMIT")
    total = _tokens(prompt) + sum(_tokens(text) for text in skills.values()) + _tokens(memory)
    if total > spec.get("context_tokens", float("inf")):
        codes.add("SIZE_LIMIT")

    reason_codes = [code for code in CODES if code in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes,
                       changed_files=sorted(set(changed) | set(deleted) | set(unsafe) - {"."}))
