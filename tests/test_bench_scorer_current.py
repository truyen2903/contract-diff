"""Scorer of experiments/ocr_bench/run_app_pairs.py (v2): block rows, UNCOMPARED rows and ocr_review reasons."""

from experiments.ocr_bench.run_app_pairs import detected_changes, matches, score, summarize


def _body(rows, nodes_old, nodes_new, review=(), ocr_old=(), ocr_new=()):
    doc = lambda nodes, pages: {"nodes": [{"node_id": k, "own_text": v} for k, v in nodes.items()],
                                "ocr_pages": list(pages)}
    return {"old_document": doc(nodes_old, ocr_old), "new_document": doc(nodes_new, ocr_new),
            "alignments": rows, "ocr_review": list(review), "needs_review": True}


def _modified(o, n, changes):
    return {"category": "MODIFIED", "old_node_id": o, "new_node_id": n,
            "word_changes": [{"old_span": {"start": a, "end": b} if a is not None else None,
                              "new_span": {"start": c, "end": d} if c is not None else None}
                             for a, b, c, d in changes]}


MONEY = {"label": "money", "old": "12.500.000 đồng", "new": "125.000.000 đồng"}
CASE = {"changes": [MONEY]}


def test_block_row_containing_a_change_is_a_false_positive_not_a_detection():
    old = {"o1": "Giá thuê là 12.500.000 đồng."}
    new = {"n1": "Giá thuê là 125.000.000 đồng."}
    rows = [{"category": "DELETED", "old_node_id": "o1", "new_node_id": None},
            {"category": "ADDED", "old_node_id": None, "new_node_id": "n1"}]
    result = score(_body(rows, old, new), CASE)
    assert result["tp"] == 0 and result["missed"] == 1
    assert result["false_positives"] == 2 and result["false_positives_block"] == 2


def test_one_sided_change_inside_a_deleted_row_is_not_detected():
    case = {"changes": [{"label": "negation", "old": "không được", "new": "được"}]}
    old = {"o1": "Bên thuê không được chuyển nhượng."}
    rows = [{"category": "DELETED", "old_node_id": "o1", "new_node_id": None}]
    result = score(_body(rows, old, {}), case)
    assert result["tp"] == 0 and result["false_positives"] == 1


def test_whole_line_delete_matches_its_own_block_row():
    line = "Bộ phận vận hành gửi thêm một bản sao giấy."
    case = {"changes": [{"label": "text", "old": line, "new": ""}]}
    rows = [{"category": "DELETED", "old_node_id": "o1", "new_node_id": None}]
    result = score(_body(rows, {"o1": line}, {}), case)
    assert result["tp"] == 1 and result["false_positives"] == 0


def test_word_change_matches_by_tokens_not_substring():
    found = {"kind": "word", "removed": "130", "added": "145", "review": None}
    assert not matches({"old": "30 ngày", "new": "45 ngày"}, found)
    assert matches({"old": "30 ngày", "new": "45 ngày"}, {**found, "removed": "30", "added": "45"})


def test_uncompared_rows_are_neither_detection_nor_false_positive():
    rows = [{"category": "UNCOMPARED", "old_node_id": None, "new_node_id": "n1",
             "uncompared": {"failed_side": "old", "pages": [2]}, "word_changes": []}]
    body = _body(rows, {}, {"n1": "Giá thuê là 125.000.000 đồng."})
    assert detected_changes(body)[0]["kind"] == "uncompared"
    result = score(body, CASE)
    assert result["tp"] == 0 and result["missed"] == 1
    assert result["false_positives"] == 0 and result["uncompared_rows"] == 1


def test_reasons_split_false_positives_and_label_true_positives():
    old = {"o1": "Giá là 12.500.000 đồng, phí 1,5%. Bên thuê nộp", "o2": "giấy tờ"}
    new = {"n1": "Giá là 125.000.000 đồng, phí 1,5%, Bên thuê nộp", "n2": "giãy tờ"}
    span = lambda text, frag: (text.index(frag), text.index(frag) + len(frag))
    money = (*span(old["o1"], "12.500.000"), *span(new["n1"], "125.000.000"))
    punct = (*span(old["o1"], "1,5%."), *span(new["n1"], "1,5%,"))
    rows = [_modified("o1", "n1", [money, punct]),
            _modified("o2", "n2", [(0, 4, 0, 4)])]
    review = [{"row": 0, "change": 0, "reason": "ocr_variant"},
              {"row": 0, "change": 1, "reason": "ocr_source"},
              {"row": 1, "change": 0, "reason": "ocr_low_confidence"}]
    result = score(_body(rows, old, new, review), CASE)
    assert result["tp"] == 1 and result["tp_ocr_variant"] == 1 and result["tp_ocr_variant_labels"] == ["money"]
    assert result["false_positives"] == 2
    assert result["false_positives_flagged"] == 1
    assert result["false_positives_ocr_source_only"] == 1
    assert result["false_positives_silent"] == 0


def test_summary_per_mode_reads_v1_rows():
    v1 = {"id": "a", "category": "chg", "mode": "auto", "http": 200, "expected": 1, "tp": 1, "missed": 0,
          "false_positives": 2, "false_positives_flagged": 1, "tp_flagged": 0, "corrected_lines": 0,
          "ocr_pages": 2, "ocr_failed_pages": 0, "needs_review_lines": 1, "seconds": 1.0,
          "peak_rss_kib_children": 2048}
    summary = summarize([v1, {**v1, "mode": "corrected", "false_positives": 0}], ["auto", "corrected"])
    assert summary["auto/all"]["false_positives"] == 2 and summary["auto/chg"]["tp_ocr_variant"] == 0
    assert summary["corrected/all"]["false_positives"] == 0


def test_sentence_punctuation_at_token_edges_is_ignored():
    found = {"kind": "word", "removed": "4,75%.", "added": "0,25%.", "review": None}
    assert matches({"old": "4,75%", "new": "0,25%"}, found)
