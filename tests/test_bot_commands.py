import pytest

from app.bot import parse_command, resolve_ticket_ref, split_text


@pytest.mark.parametrize("text,action,ref", [
    ("nhan T-012", "accept", "012"),
    ("Nhận t-012", "accept", "012"),
    ("NHẬN VIỆC T-12", "accept", "012"),
    ("xong 12", "done", "012"),
    ("Xong", "done", ""),
    ("xong #7", "done", "007"),
    ("duyet T-20261129-003", "approve", "T-20261129-003"),
    ("Duyệt t012", "approve", "012"),
    ("viec", "list", ""),
    ("Việc", "list", ""),
    ("huong dan", "help", ""),
    ("Đăng ký 1234 Lan", "register", ""),
    ("báo cáo", "report", ""),
    ("huongdan", "help", ""),
    ("hello", "unknown", ""),
    ("", "unknown", ""),
])
def test_parse_command(text, action, ref):
    cmd = parse_command(text)
    assert cmd.action == action
    assert cmd.ticket_ref == ref


def test_edit_keeps_original_text():
    cmd = parse_command("sửa T-012 Dear guest, we are Sorry. Phòng đã được sửa!")
    assert cmd.action == "edit"
    assert cmd.ticket_ref == "012"
    assert cmd.rest == "Dear guest, we are Sorry. Phòng đã được sửa!"


def test_assign_takes_name():
    cmd = parse_command("giao T-005 Minh Anh")
    assert (cmd.action, cmd.ticket_ref, cmd.rest) == ("assign", "005", "Minh Anh")


def test_register():
    cmd = parse_command("dangky 1234 Quản lý")
    assert cmd.action == "register" and cmd.rest == "1234 Quản lý"


IDS = ["T-20261128-012", "T-20261129-012", "T-20261129-003"]


def test_resolve_short_prefers_latest():
    assert resolve_ticket_ref("012", IDS) == ("T-20261129-012", "")


def test_resolve_full():
    assert resolve_ticket_ref("T-20261128-012", IDS)[0] == "T-20261128-012"


def test_resolve_unknown():
    tid, err = resolve_ticket_ref("099", IDS)
    assert tid is None and "099" in err


def test_resolve_missing_with_single_candidate():
    assert resolve_ticket_ref("", ["T-20261129-003"]) == ("T-20261129-003", "")


def test_resolve_missing_with_many_candidates_asks():
    tid, err = resolve_ticket_ref("", IDS)
    assert tid is None and "nhiều ticket" in err


def test_resolve_full_not_in_candidates():
    tid, _ = resolve_ticket_ref("T-20250101-001", IDS)
    assert tid is None


def test_split_text_respects_limit():
    lines = [f"dòng số {i}: " + "x" * 40 for i in range(200)]
    parts = split_text(chr(10).join(lines), limit=500)
    assert all(len(p) <= 500 for p in parts)
    assert chr(10).join(parts).splitlines() == lines  # nothing lost or reordered


def test_split_text_very_long_line():
    parts = split_text("a" * 4500, limit=2000)
    assert [len(p) for p in parts] == [2000, 2000, 500]
