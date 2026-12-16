import pytest

from experiments.generalization.holdout_report import present_value


@pytest.mark.parametrize(("text", "value", "expected"), [
    ("tỷ lệ 2%.", "2%", True),
    ("tỷ lệ 1,2%.", "2%", False),
    ("thành tiền 2.179.539 đồng", "179.539", False),
    ("thành tiền 179.539,50 đồng", "179.539", False),
    ("thành tiền 179.539.", "179.539", True),
    ("giá trị −1.045.", "1.045", False),
    ("giá trị -1.045.", "-1.045", True),
    ("ấn định 16/03/2027.", "16/03/2027", True),
    ("đồng tiền ₫.", "₫", True),
])
def test_holdout_exact_literal_boundary(text, value, expected):
    assert present_value(text, value) is expected
