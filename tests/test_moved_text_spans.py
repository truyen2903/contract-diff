"""Tests for GITDIFF-F2 additive exact span offsets on MovedTextLink."""

from __future__ import annotations

import copy
import json

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.core.jobs import compare_structured_texts
from app.main import app
from app.schemas.alignment import (
    MovedTextLink,
    StructuredComparisonResponse,
    serialize_structured_response,
)


def _node_by_id(result: dict, side: str, node_id: str) -> dict:
    doc = result["old_document"] if side == "old" else result["new_document"]
    return next(n for n in doc["nodes"] if n["node_id"] == node_id)


def test_exact_moved_text_emits_exact_source_and_destination_spans():
    """When a deleted clause's text moves verbatim into a modified or added clause,
    MovedTextLink carries exact [from_start, from_end) and [to_start, to_end) offsets."""
    moved_sentence = (
        "Bên B cung cấp chứng nhận xuất xứ và chứng nhận chất lượng bản gốc của phòng thương mại."
    )
    old_text = (
        "Điều 1. Bàn giao thiết bị\n"
        "1.1. Bên B kiểm tra ngoại quan toàn bộ kiện hàng trước khi xếp dỡ xuống kho.\n"
        f"1.2. {moved_sentence}\n"
        "Điều 2. Hồ sơ thanh toán\n"
        "2.1. Bên A thanh toán trong vòng mười lăm ngày làm việc kể từ khi nhận đủ hóa đơn hợp lệ."
    )
    new_text = (
        "Điều 1. Bàn giao thiết bị\n"
        "1.1. Bên B kiểm tra ngoại quan toàn bộ kiện hàng trước khi xếp dỡ xuống kho.\n"
        "Điều 2. Hồ sơ thanh toán\n"
        f"2.1. Bên A thanh toán trong vòng mười lăm ngày làm việc kể từ khi nhận đủ hóa đơn hợp lệ. {moved_sentence} "
        "Phí chuyển khoản ngân hàng do Bên A chi trả."
    )

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/comparisons/structured/text",
            json={"old_text": old_text, "new_text": new_text},
        )
    assert resp.status_code == 200
    data = resp.json()
    validated = StructuredComparisonResponse.model_validate(data)
    assert resp.content == serialize_structured_response(validated)

    del_row = next(r for r in data["alignments"] if r["category"] == "DELETED")
    mod_row = next(r for r in data["alignments"] if r["category"] == "MODIFIED")
    assert len(del_row["moved_text"]) == 1
    link = del_row["moved_text"][0]
    assert mod_row["moved_text"] == [link]

    old_node = _node_by_id(data, "old", del_row["old_node_id"])
    new_node = _node_by_id(data, "new", mod_row["new_node_id"])

    assert link["from_start"] is not None and link["from_end"] is not None
    assert link["to_start"] is not None and link["to_end"] is not None
    assert old_node["own_text"][link["from_start"]:link["from_end"]] == moved_sentence
    assert new_node["own_text"][link["to_start"]:link["to_end"]] == moved_sentence


def test_partial_move_out_of_deleted_clause_excludes_unmoved_adjacent_text():
    """Moving an exact sentence out of a larger deleted clause and alongside an unrelated new sentence
    bounds [from_start, from_end) and [to_start, to_end) strictly to the moved substring."""
    moved_core = (
        "Bên B phải bảo hành toàn bộ thiết bị đóng cắt hai mươi bốn tháng kể từ ngày nghiệm thu."
    )
    old_text = (
        "Điều 1. Nghĩa vụ tại công trường\n"
        "1.1. Hai bên lập biên bản bàn giao mặt bằng thi công sạch sẽ trước ngày khởi công.\n"
        f"1.2. Phí cũ. {moved_core}\n"
        "Điều 2. Thanh toán và hậu mãi\n"
        "2.1. Bên A thanh toán đủ giá trị đợt một trong vòng mười ngày làm việc."
    )
    new_text = (
        "Điều 1. Nghĩa vụ tại công trường\n"
        "1.1. Hai bên lập biên bản bàn giao mặt bằng thi công sạch sẽ trước ngày khởi công.\n"
        "Điều 2. Thanh toán và hậu mãi\n"
        f"2.1. Bên A thanh toán đủ giá trị đợt một trong vòng mười ngày làm việc. {moved_core} Phí mới."
    )

    res = compare_structured_texts(old_text, new_text)
    StructuredComparisonResponse.model_validate(res)

    del_row = next(r for r in res["alignments"] if r["category"] == "DELETED")
    mod_row = next(r for r in res["alignments"] if r["category"] == "MODIFIED")
    assert len(del_row["moved_text"]) == 1
    link = del_row["moved_text"][0]
    assert mod_row["moved_text"] == [link]

    old_node = _node_by_id(res, "old", del_row["old_node_id"])
    new_node = _node_by_id(res, "new", mod_row["new_node_id"])

    assert old_node["own_text"][link["from_start"]:link["from_end"]] == moved_core
    assert "Phí cũ" not in old_node["own_text"][link["from_start"]:link["from_end"]]
    assert new_node["own_text"][link["to_start"]:link["to_end"]] == moved_core
    assert "Phí mới" not in new_node["own_text"][link["to_start"]:link["to_end"]]


def test_fuzzy_edited_moved_text_leaves_spans_null():
    """When moved text was edited internally (e.g. 15 ngày -> 20 ngày), the engine has no exact
    moved substring and must leave from_start/from_end/to_start/to_end as None."""
    old_text = (
        "Điều 1. Giao nhận hồ sơ\n"
        "1. Bên A kiểm tra danh mục tài liệu kỹ thuật tại văn phòng ban quản lý dự án.\n"
        "2. Nhà thầu phải bàn giao đầy đủ bản gốc chứng chỉ xuất xưởng thiết bị đóng cắt trong vòng 15 ngày làm việc.\n"
        "Điều 2. Nghiệm thu chạy thử\n"
        "1. Hai bên phối hợp lập biên bản kiểm tra thông số vận hành toàn tải tại hiện trường."
    )
    new_text = (
        "Điều 1. Giao nhận hồ sơ\n"
        "1. Bên A kiểm tra danh mục tài liệu kỹ thuật tại văn phòng ban quản lý dự án.\n"
        "Điều 2. Nghiệm thu chạy thử\n"
        "1. Hai bên phối hợp lập biên bản kiểm tra thông số vận hành toàn tải tại hiện trường. "
        "Nhà thầu phải bàn giao đầy đủ bản gốc chứng chỉ xuất xưởng thiết bị đóng cắt trong vòng 20 ngày làm việc."
    )

    res = compare_structured_texts(old_text, new_text)
    validated = StructuredComparisonResponse.model_validate(res)
    wire = json.loads(serialize_structured_response(validated).decode("utf-8"))

    del_model = next(r for r in validated.alignments if r.category == "DELETED")
    assert len(del_model.moved_text) == 1
    mt = del_model.moved_text[0]
    assert 0.85 <= mt.similarity < 1.0
    assert mt.from_start is None
    assert mt.from_end is None
    assert mt.to_start is None
    assert mt.to_end is None

    del_wire = next(r for r in wire["alignments"] if r["category"] == "DELETED")
    for key in ("from_start", "from_end", "to_start", "to_end"):
        assert del_wire["moved_text"][0].get(key) is None


def test_moved_text_link_schema_validates_span_bounds_completeness_and_symmetry():
    """Schema accepts legacy spanless links, rejects half-specified or out-of-bounds spans,
    and rejects asymmetric span offsets across source and destination alignments."""
    # 1. Backward compatible: omitted or explicit None spans are valid
    legacy = MovedTextLink.model_validate({"from_node_id": "o1", "to_node_id": "n1", "similarity": 0.9})
    assert legacy.from_start is None and legacy.from_end is None
    assert legacy.to_start is None and legacy.to_end is None

    explicit_null = MovedTextLink.model_validate({
        "from_node_id": "o1",
        "to_node_id": "n1",
        "similarity": 0.9,
        "from_start": None,
        "from_end": None,
        "to_start": None,
        "to_end": None,
    })
    assert explicit_null.from_start is None and explicit_null.to_end is None

    # 2. Half-present or empty/inverted spans fail on MovedTextLink
    for bad_link in (
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "from_start": 0, "from_end": 5},
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "to_start": 0, "to_end": 5},
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "from_start": 0, "from_end": 5, "to_start": 0},
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "from_start": 5, "from_end": 5, "to_start": 0, "to_end": 5},
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "from_start": 6, "from_end": 5, "to_start": 0, "to_end": 5},
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "from_start": 0, "from_end": 5, "to_start": 4, "to_end": 4},
        {"from_node_id": "o1", "to_node_id": "n1", "similarity": 1.0, "from_start": -1, "from_end": 5, "to_start": 0, "to_end": 5},
    ):
        with pytest.raises(ValidationError):
            MovedTextLink.model_validate(bad_link)

    # 3. Full response validation: out-of-bounds and asymmetric spans fail
    old_text = (
        "Điều 1. Giao hàng\n"
        "1.1. Bên B vận chuyển thiết bị bằng xe chuyên dụng có bạt che chắn chống ẩm.\n"
        "1.2. Bên B thông báo lịch giao hàng trước bốn mươi tám giờ cho đại diện công trường.\n"
        "Điều 2. Tiếp nhận\n"
        "2.1. Bên A bố trí kho bãi khô ráo có mái che để tiếp nhận lô hàng."
    )
    new_text = (
        "Điều 1. Giao hàng\n"
        "1.1. Bên B vận chuyển thiết bị bằng xe chuyên dụng có bạt che chắn chống ẩm.\n"
        "Điều 2. Tiếp nhận\n"
        "2.1. Bên A bố trí kho bãi khô ráo có mái che để tiếp nhận lô hàng.\n"
        "1.2. Bên B thông báo lịch giao hàng trước bốn mươi tám giờ cho đại diện công trường."
    )
    base = json.loads(serialize_structured_response(compare_structured_texts(old_text, new_text)).decode("utf-8"))
    StructuredComparisonResponse.model_validate(base)

    # Out-of-bounds from_end
    oob_src = copy.deepcopy(base)
    for r in oob_src["alignments"]:
        if r.get("moved_text"):
            r["moved_text"][0]["from_end"] = 9999
    with pytest.raises(ValidationError, match="from_start|outside|moved_text"):
        StructuredComparisonResponse.model_validate(oob_src)

    # Out-of-bounds to_end
    oob_dst = copy.deepcopy(base)
    for r in oob_dst["alignments"]:
        if r.get("moved_text"):
            r["moved_text"][0]["to_end"] = 9999
    with pytest.raises(ValidationError, match="to_start|outside|moved_text"):
        StructuredComparisonResponse.model_validate(oob_dst)

    # Asymmetric spans between source DELETED row and target MODIFIED row
    asym_spans = copy.deepcopy(base)
    mod_row = next(r for r in asym_spans["alignments"] if r["category"] == "MODIFIED")
    for k in ("from_start", "from_end", "to_start", "to_end"):
        mod_row["moved_text"][0].pop(k, None)
    with pytest.raises(ValidationError, match="asymmetric moved_text"):
        StructuredComparisonResponse.model_validate(asym_spans)


_WARRANTY = "Bên B phải bảo hành toàn bộ thiết bị đóng cắt hai mươi bốn tháng kể từ ngày nghiệm thu."


def _warranty_move(source: str, destination: str) -> dict:
    destination_prefix = (
        "2.1. Bên A thanh toán đủ giá trị đợt một trong vòng mười ngày làm việc sau khi tiếp nhận "
        "biên bản kiểm định có xác nhận của đại diện chủ đầu tư và nhà thầu. Đơn vị giám sát đối chiếu "
        "danh mục phụ tùng với hồ sơ kỹ thuật, xác nhận số lượng kiện hàng tại kho trung chuyển "
        "và gửi bản chụp chứng từ cho kế toán."
    )
    return compare_structured_texts(
        "Điều 1. Nghĩa vụ tại công trường\n"
        "1.1. Hai bên lập biên bản bàn giao mặt bằng thi công sạch sẽ trước ngày khởi công.\n"
        f"1.2. {source}\n"
        "Điều 2. Thanh toán và hậu mãi\n"
        f"{destination_prefix}",
        "Điều 1. Nghĩa vụ tại công trường\n"
        "1.1. Hai bên lập biên bản bàn giao mặt bằng thi công sạch sẽ trước ngày khởi công.\n"
        "Điều 2. Thanh toán và hậu mãi\n"
        f"{destination_prefix} {destination}",
    )


@pytest.mark.parametrize("side", ["source", "destination"])
def test_repeated_warranty_sentence_has_no_exact_move_span(side):
    repeated = f"{_WARRANTY} {_WARRANTY}"
    result = _warranty_move(
        repeated if side == "source" else _WARRANTY,
        repeated if side == "destination" else _WARRANTY,
    )
    source_row = next(
        row for row in result["alignments"]
        if row["category"] == "DELETED"
        and _WARRANTY in _node_by_id(result, "old", row["old_node_id"])["own_text"]
    )
    for link in source_row["moved_text"]:
        assert all(link.get(key) is None for key in ("from_start", "from_end", "to_start", "to_end"))


def test_schema_rejects_symmetric_in_bounds_spans_with_different_text():
    result = _warranty_move(_WARRANTY, _WARRANTY)
    StructuredComparisonResponse.model_validate(result)
    linked_rows = [row for row in result["alignments"] if row["moved_text"]]
    assert len(linked_rows) == 2
    for row in linked_rows:
        row["moved_text"][0].update(from_start=5, from_end=8, to_start=0, to_end=3)
    with pytest.raises(ValidationError, match="moved_text spans must select equal normalized text"):
        StructuredComparisonResponse.model_validate(result)



def test_exact_move_preserves_raw_span_when_internal_whitespace_differs():
    source = _WARRANTY.replace(" ", "  ", 1)
    result = _warranty_move(source, _WARRANTY)
    StructuredComparisonResponse.model_validate(result)
    row = next(row for row in result["alignments"] if row["category"] == "DELETED")
    (link,) = row["moved_text"]
    old_text = _node_by_id(result, "old", link["from_node_id"])["own_text"]
    new_text = _node_by_id(result, "new", link["to_node_id"])["own_text"]
    assert old_text[link["from_start"]:link["from_end"]] == source
    assert new_text[link["to_start"]:link["to_end"]] == _WARRANTY
