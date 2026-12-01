"""The development benchmark tests its data and measurements, not engine recall."""

import importlib
import json

import pytest


def test_cases_are_independent_deterministic_and_have_valid_gold():
    from experiments.aedd import cases

    first = cases.get_cases()
    assert first == importlib.reload(cases).get_cases()
    assert len({case["id"] for case in first}) == len(first)
    assert {case["category"] for case in first} >= {
        "identical", "one_character", "money", "deadline", "negation_added",
        "negation_removed", "article_renumber_edit", "clause_renumber_edit",
        "moved_article", "moved_paragraph", "split", "merge", "duplicates",
        "no_articles", "heading_no_space", "numeric_non_headings", "long_inline",
        "table_reorder", "long_document", "unrelated", "empty", "whitespace",
        "over_budget",
    }
    for case in first:
        assert set(case) - {"expected_structure"} == {"id", "category", "old_text", "new_text", "gold"}
        for change in case["gold"]:
            assert change["kind"] in {"CONTENT", "LABEL", "MOVE", "ADD", "DELETE"}
            assert change["old_span"] is not None or change["new_span"] is not None
            for side in ("old", "new"):
                span = change[f"{side}_span"]
                if span is not None:
                    assert 0 <= span["start"] < span["end"] <= len(case[f"{side}_text"])
    first[0]["gold"].append({"kind": "CONTENT"})
    assert first != cases.get_cases(), "callers must not mutate the next dataset"


def test_harness_reports_schema_on_real_small_subset():
    from experiments.aedd.cases import get_cases
    from experiments.aedd.harness import run_benchmark

    cases = get_cases()
    subset = [cases[0], cases[2]]
    report = run_benchmark(subset, repeat=2)
    assert report["metric_version"] == "aedd-dev-v2"
    assert "must not be micro-averaged across cases" in report["aggregation_note"]
    assert "over-budget" in report["aggregation_note"]
    assert len(report["git"]["commit"]) == 40
    assert isinstance(report["git"]["dirty"], bool)
    assert report["alignment_config"]["tau_min"] >= 0
    assert report["limits"]["MAX_ALIGNMENT_PAIRS"] > 0
    assert report["python_version"]
    assert report["repeat"] == 2
    assert len(report["cases"]) == len(subset)
    for case, record in zip(subset, report["cases"]):
        assert record["id"] == case["id"]
        assert record["category"] == case["category"]
        assert record["median_wall_seconds"] >= 0
        assert record["peak_memory_bytes"] > 0
        assert record["deterministic"] is True
        assert all(len(value) == 64 for value in record["input_sha256"].values())
        assert len(record["result_sha256"]) == 64
        assert isinstance(record["budget_counters"], dict)
        assert set(record["quality"]["by_kind"]) == {"CONTENT", "LABEL", "MOVE", "ADD", "DELETE"}
        assert set(record["quality"]["over_marking"]) == {"old", "new"}
        if record["status"] == "ok":
            assert set(record["node_counts"]) == {"old", "new"}
            assert sum(record["categories"].values()) == record["row_count"]
            assert record["semantic_stage"]["status"] in {"COMPLETE", "INCOMPLETE_BUDGET"}
        else:
            assert record["error"]["code"] == record["status"]
            assert record["node_counts"] is None
            assert record["semantic_stage"] is None
    json.dumps(report, allow_nan=False)


def test_primary_quality_counts_only_marks_the_ui_shows():
    from experiments.aedd.harness import quality

    case, result = metric_example("CONTENT", [row("MODIFIED", [opcode()])])
    primary = quality(case, result, False)
    content = primary["by_kind"]["CONTENT"]
    assert content["touched"]["both_sides"] == {"hit": 1, "total": 1}
    assert content["same_row"] == content["typed"] == {"hit": 1, "total": 1}
    assert primary["over_marking"] == {"old": 0, "new": 0}

    case, result = metric_example("LABEL", [row("RENUMBERED")])
    primary = quality(case, result, False)["by_kind"]["LABEL"]
    assert primary["touched"]["old"] == {"hit": 0, "total": 1}
    assert primary["same_row"] == primary["typed"] == {"hit": 0, "total": 1}
    secondary = quality(case, result, True)
    assert secondary["by_kind"]["LABEL"]["touched"]["old"]["hit"] == 1
    assert secondary["over_marking"]["old"] > 0


def test_harness_refuses_to_overwrite(tmp_path):
    from experiments.aedd.harness import main

    target = tmp_path / "run.json"
    target.write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit):
        main(["--output", str(target)])
    assert target.read_text(encoding="utf-8") == "keep"


def test_budget_counters_are_the_ones_the_engine_charged(monkeypatch):
    from app.engines import compact_alignment
    from app.engines.alignment_budget import AlignmentBudget
    from experiments.aedd.cases import get_cases
    from experiments.aedd.harness import run_once

    by_id = {case["id"]: case for case in get_cases()}
    charged = []
    original = AlignmentBudget.charge

    def charge(self, resource, work, stage):
        answer = original(self, resource, work, stage)
        charged.append(dict(self.used))
        return answer

    monkeypatch.setattr(AlignmentBudget, "charge", charge)
    status, _, used = run_once(by_id["dev_money"])
    assert status == "ok"
    assert charged and used == charged[-1]

    class TightBudget(AlignmentBudget):
        def __init__(self, **limits):
            super().__init__(**(limits | {"max_pairs": 0, "max_score_work": 0,
                                        "max_diff_total": 0, "max_b3_token_ops": 0}))

    monkeypatch.setattr(compact_alignment, "AlignmentBudget", TightBudget)
    charged.clear()
    status, error, used = run_once(by_id["dev_money"])
    assert status == "ALIGNMENT_BUDGET_EXCEEDED"
    assert error["code"] == status
    assert used == (charged[-1] if charged else {})
    assert compact_alignment.AlignmentBudget is TightBudget


def span(start=2, end=5):
    return {"start": start, "end": end}


def opcode(kind="replace", old=True, new=True, evidence=None):
    return {"type": kind, "old_span": (evidence or span()) if old else None,
            "new_span": (evidence or span()) if new else None}


def row(category, changes=(), old="o", new="n", **extra):
    return {"category": category, "old_node_id": old, "new_node_id": new,
            "word_changes": list(changes), **extra}


def metric_example(kind, rows, old_span=span(), new_span=span()):
    text = "x ab c y"
    case = {"id": "metric", "category": "metric", "old_text": text, "new_text": text,
            "gold": [{"kind": kind, "old_span": old_span, "new_span": new_span}]}
    result = {"alignments": rows, "semantic_stage": {"status": "COMPLETE"}}
    for side, node_id in (("old", "o"), ("new", "n")):
        result[side + "_document"] = {"nodes": [{
            "node_id": node_id, "own_text": text, "node_type": "ARTICLE", "number_label": "Điều 1",
            "source_segments": [{"own_start": 0, "own_end": len(text), "page": 1,
                                 "clean_start": 0, "clean_end": len(text),
                                 "raw_start": 0, "raw_end": len(text), "raw_exact": True}],
        }]}
    return case, result


def test_unrelated_rows_never_count_as_same_row():
    from experiments.aedd.harness import quality

    case, result = metric_example("CONTENT", [
        row("MODIFIED", [opcode(old=True, new=False)]),
        row("MODIFIED", [opcode(old=False, new=True)]),
    ])
    counts = quality(case, result, False)["by_kind"]["CONTENT"]
    assert counts["touched"]["both_sides"] == {"hit": 1, "total": 1}
    assert counts["same_row"] == counts["typed"] == {"hit": 0, "total": 1}


def test_delete_insert_is_not_a_typed_move():
    from experiments.aedd.harness import quality

    case, result = metric_example("MOVE", [
        row("DELETED", [opcode("delete", new=False)], new=None),
        row("ADDED", [opcode("insert", old=False)], old=None),
    ])
    counts = quality(case, result, False)["by_kind"]["MOVE"]
    assert counts["touched"]["both_sides"]["hit"] == 1
    assert counts["same_row"] == counts["typed"] == {"hit": 0, "total": 1}


@pytest.mark.parametrize("category", ["MOVED", "MOVED_AND_MODIFIED"])
def test_typed_move_uses_paired_containment_without_word_changes(category):
    from experiments.aedd.harness import quality

    case, result = metric_example("MOVE", [row(category)])
    counts = quality(case, result, False)["by_kind"]["MOVE"]
    assert counts["typed"] == {"hit": 1, "total": 1}
    assert counts["touched"]["both_sides"]["hit"] == counts["same_row"]["hit"] == 0
    result["alignments"][0]["new_node_id"] = None
    assert quality(case, result, False)["by_kind"]["MOVE"]["typed"]["hit"] == 0


def test_move_requires_containment_on_both_sides():
    from experiments.aedd.harness import quality

    case, result = metric_example("MOVE", [row("MOVED")])
    result["new_document"]["nodes"][0]["source_segments"][0]["raw_end"] = 3
    result["new_document"]["nodes"][0]["source_segments"][0]["own_end"] = 3
    assert quality(case, result, False)["by_kind"]["MOVE"]["typed"]["hit"] == 0


def test_modified_move_secondary_uses_word_changes_instead_of_whole_node():
    from experiments.aedd.harness import quality

    case, result = metric_example("CONTENT", [row("MOVED_AND_MODIFIED", [opcode()])])
    assert quality(case, result, True) == quality(case, result, False)


def test_typed_label_uses_only_explicit_label_change_in_own_text_coordinates():
    from experiments.aedd.harness import quality

    case, result = metric_example("LABEL", [row("MODIFIED", [opcode()])])
    assert quality(case, result, False)["by_kind"]["LABEL"]["typed"]["hit"] == 0
    result["alignments"][0]["label_change"] = {"old_span": span(), "new_span": span()}
    for side in ("old", "new"):
        case[side + "_text"] = "prefix" + case[side + "_text"]
        case["gold"][0][side + "_span"] = span(8, 11)
        segment = result[side + "_document"]["nodes"][0]["source_segments"][0]
        segment["raw_start"] += 6
        segment["raw_end"] += 6
    assert quality(case, result, False)["by_kind"]["LABEL"]["typed"] == {"hit": 1, "total": 1}


@pytest.mark.parametrize("kind,category,operation,side", [
    ("ADD", "ADDED", "insert", "new"), ("DELETE", "DELETED", "delete", "old"),
])
def test_typed_add_delete_use_category_or_correct_opcode(kind, category, operation, side):
    from experiments.aedd.harness import quality

    case, result = metric_example(kind, [row(category, old="o" if side == "old" else None,
                                            new="n" if side == "new" else None)],
                                  old_span=span() if side == "old" else None,
                                  new_span=span() if side == "new" else None)
    counts = quality(case, result, False)["by_kind"][kind]
    assert counts["typed"] == {"hit": 1, "total": 1}
    assert counts["same_row"] == {"hit": 0, "total": 0}
    result["alignments"] = [row("MODIFIED", [opcode(operation, old=side == "old", new=side == "new")])]
    assert quality(case, result, False)["by_kind"][kind]["typed"]["hit"] == 1
    result["alignments"][0]["word_changes"][0]["type"] = "replace"
    assert quality(case, result, False)["by_kind"][kind]["typed"]["hit"] == 0


def test_content_requires_paired_row_and_coverage_counts_nonspace_characters():
    from experiments.aedd.harness import quality

    case, result = metric_example("CONTENT", [row("MODIFIED", [opcode(evidence=span(0, 4))])],
                                  old_span=span(2, 6), new_span=span(2, 6))
    counts = quality(case, result, False)
    assert counts["by_kind"]["CONTENT"]["coverage"] == {
        "old": {"marked": 2, "total": 3}, "new": {"marked": 2, "total": 3}}
    assert counts["over_marking"] == {"old": 1, "new": 1}
    result["alignments"][0]["new_node_id"] = None
    assert quality(case, result, False)["by_kind"]["CONTENT"]["typed"]["hit"] == 0
    refused = quality(case, None, False)["by_kind"]["CONTENT"]
    assert refused["coverage"]["old"] == {"marked": 0, "total": 3}
    assert refused["typed"] == {"hit": 0, "total": 1}


@pytest.mark.parametrize("kind,category,operation,side", [
    ("ADD", "ADDED", "insert", "new"), ("DELETE", "DELETED", "delete", "old"),
])
@pytest.mark.parametrize("source", ["node", "opcode", "mixed"])
def test_typed_add_delete_unions_correct_evidence_across_rows(kind, category, operation, side, source):
    from experiments.aedd.harness import quality

    case, result = metric_example(kind, [], old_span=span(0, 8) if side == "old" else None,
                                  new_span=span(0, 8) if side == "new" else None)
    merged = result[side + "_document"]["nodes"][0]
    result["alignments"] = [row(category)]
    expected = quality(case, result, False)["by_kind"][kind]["typed"]
    assert expected == {"hit": 1, "total": 1}
    result[side + "_document"]["nodes"] = []
    result["alignments"] = []
    for index, (start, end) in enumerate(((0, 4), (5, 8))):
        node = {**merged, "node_id": str(index), "own_text": merged["own_text"][start:end],
                "source_segments": [{"own_start": 0, "own_end": end - start, "page": 1,
                                     "clean_start": start, "clean_end": end,
                                     "raw_start": start, "raw_end": end, "raw_exact": True}]}
        result[side + "_document"]["nodes"].append(node)
        use_node = source == "node" or (source == "mixed" and index == 0)
        changes = [] if use_node else [opcode(operation, old=side == "old", new=side == "new",
                                              evidence=span(0, end - start))]
        result["alignments"].append(row(category if use_node else "MODIFIED", changes,
                                         old=str(index) if side == "old" else None,
                                         new=str(index) if side == "new" else None))
    assert quality(case, result, False)["by_kind"][kind]["typed"] == expected
    result["alignments"][1]["category"] = "MODIFIED"
    for change in result["alignments"][1]["word_changes"]:
        change["type"] = "replace"
    assert quality(case, result, False)["by_kind"][kind]["typed"]["hit"] == 0


@pytest.mark.parametrize("kind", ["CONTENT", "LABEL"])
def test_whitespace_overlap_does_not_count_as_same_row_or_typed(kind):
    from experiments.aedd.harness import quality

    case, result = metric_example(kind, [row("MODIFIED", [opcode(evidence=span(0, 2))],
                                           label_change={"old_span": span(0, 2), "new_span": span(0, 2)})],
                                  old_span=span(1, 3), new_span=span(1, 3))
    counts = quality(case, result, False)["by_kind"][kind]
    assert counts["touched"]["both_sides"] == {"hit": 0, "total": 1}
    assert counts["same_row"] == counts["typed"] == {"hit": 0, "total": 1}
    assert counts["coverage"] == {side: {"marked": 0, "total": 1} for side in ("old", "new")}


def test_typed_move_ignores_whitespace_gaps_in_source_segments():
    from experiments.aedd.harness import quality

    case, result = metric_example("MOVE", [row("MOVED")], old_span=span(0, 8), new_span=span(0, 8))
    for side in ("old", "new"):
        node = result[side + "_document"]["nodes"][0]
        node["own_text"] = "x abc y"
        node["source_segments"] = [
            {"own_start": a, "own_end": b, "page": 1, "clean_start": c, "clean_end": d,
             "raw_start": c, "raw_end": d, "raw_exact": True}
            for a, b, c, d in ((0, 4, 0, 4), (4, 7, 5, 8))]
    assert quality(case, result, False)["by_kind"]["MOVE"]["typed"] == {"hit": 1, "total": 1}


@pytest.mark.parametrize("kind", ["CONTENT", "LABEL", "MOVE", "ADD", "DELETE"])
@pytest.mark.parametrize("side", ["old", "new"])
@pytest.mark.parametrize("refused", [False, True])
def test_whitespace_only_gold_is_a_data_error(kind, side, refused):
    from experiments.aedd.harness import quality

    case, result = metric_example(kind, [])
    case["gold"][0][side + "_span"] = span(1, 2)
    with pytest.raises(ValueError, match="whitespace"):
        quality(case, None if refused else result, False)


@pytest.mark.parametrize("fragment", [" ", "\t\n", (" ", 1)])
def test_case_builder_rejects_whitespace_only_gold(fragment):
    from experiments.aedd.cases import _span

    with pytest.raises(ValueError, match="whitespace"):
        _span(" \t\n ", fragment)


@pytest.mark.parametrize("whole_node", [False, True])
def test_label_change_is_primary_marking_and_penalizes_overwide_evidence(whole_node):
    from experiments.aedd.harness import quality

    case, result = metric_example("LABEL", [row("MODIFIED", label_change={
        "old_span": span(0, 8), "new_span": span(0, 8)})],
        old_span=span(2, 3), new_span=span(2, 3))
    counts = quality(case, result, whole_node)
    label = counts["by_kind"]["LABEL"]
    assert label["coverage"] == {side: {"marked": 1, "total": 1} for side in ("old", "new")}
    assert label["touched"]["both_sides"] == label["same_row"] == label["typed"] == {"hit": 1, "total": 1}
    assert counts["over_marking"] == {"old": 4, "new": 4}


def test_corrected_gold_fragments_and_one_character_edit():
    from experiments.aedd.cases import get_cases

    cases = {case["id"]: case for case in get_cases()}
    case = cases["dev_one_character"]
    assert case["new_text"] == case["old_text"].replace("lam", "cam")
    assert sum(a != b for a, b in zip(case["old_text"], case["new_text"])) == 1
    for case in cases.values():
        for change in case["gold"]:
            for side in ("old", "new"):
                gold = change[side + "_span"]
                if gold is None:
                    continue
                fragment = case[side + "_text"][gold["start"]:gold["end"]]
                if change["kind"] == "LABEL":
                    assert fragment.isdecimal()
                if case["category"].startswith("negation"):
                    assert fragment == "không"
    old_span = cases["dev_one_character"]["gold"][0]["old_span"]
    assert old_span["start"] == cases["dev_one_character"]["old_text"].index("lam")


def test_duplicate_addition_is_the_unique_minimal_line_and_word_edit():
    from experiments.aedd.cases import get_cases

    case = next(case for case in get_cases() if case["id"] == "dev_duplicates")
    old, new = case["old_text"].splitlines(), case["new_text"].splitlines()
    removable = [i for i in range(len(new)) if new[:i] + new[i + 1:] == old]
    assert len(removable) == 1
    index = removable[0]
    assert new.count(new[index]) >= 2
    assert new[index - 1] != new[index] != new[index + 1]
    gold = case["gold"][0]["new_span"]
    assert gold == span(sum(len(line) + 1 for line in new[:index]),
                        sum(len(line) + 1 for line in new[:index]) + len(new[index]))
    # Count every insertion-only word alignment, including non-contiguous inserts.
    # Keeping all old words attains the minimum edit count (the length difference).
    old_words = case["old_text"].split()
    alignments = [1] + [0] * len(old_words)
    for word in case["new_text"].split():
        for i in range(len(old_words) - 1, -1, -1):
            if old_words[i] == word:
                alignments[i + 1] += alignments[i]
    assert alignments[-1] == 1, "another minimal word edit must not be equally valid"


def test_boundary_cases_have_independent_expected_structure():
    from experiments.aedd.cases import get_cases

    cases = {case["id"]: case for case in get_cases()}
    for case_id, expected in (
        ("dev_heading_no_space", [["ARTICLE", "Điều 1"], ["CLAUSE", "1"], ["CLAUSE", "2"]]),
        ("dev_numeric_non_headings", [["ARTICLE", "Điều 1"], ["CLAUSE", "1"]]),
    ):
        assert cases[case_id]["expected_structure"] == {"old": expected, "new": expected}


def test_structure_mismatch_is_reported_as_data(monkeypatch):
    from experiments.aedd import harness

    case, result = metric_example("CONTENT", [])
    case["expected_structure"] = {"old": [["ARTICLE", "Điều 1"]], "new": [["CLAUSE", "2"]]}
    def run_once(*args, timings=None, peaks=None):
        if timings is not None:
            timings.append(1.0)
        if peaks is not None:
            peaks.append(100)
        return "ok", result, {}

    monkeypatch.setattr(harness, "run_once", run_once)
    record = harness.measure(case, 1)
    assert record["status"] == "ok"
    assert record["structure_check"]["old"]["matches"] is True
    assert record["structure_check"]["new"] == {
        "expected": [["CLAUSE", "2"]], "actual": [["ARTICLE", "Điều 1"]], "matches": False}


def test_measure_warms_up_and_reports_one_result_run_even_when_nondeterministic(monkeypatch):
    from experiments.aedd import harness

    case, first = metric_example("CONTENT", [row("RENUMBERED")])
    _, last = metric_example("CONTENT", [row("MODIFIED", [opcode()])])
    last["semantic_stage"] = {"status": "INCOMPLETE_BUDGET"}
    calls = []

    def run_once(case, *, timings=None, peaks=None):
        calls.append((timings is not None, peaks is not None))
        if timings is not None:
            timings.append(2.0)
        if peaks is not None:
            peaks.append(123)
        return "ok", last if peaks is not None else first, {"pairs": len(calls)}

    monkeypatch.setattr(harness, "run_once", run_once)
    record = harness.measure(case, 2)
    assert calls == [(False, False), (True, False), (True, False), (False, True)]
    assert record["deterministic"] is False
    assert record["median_wall_seconds"] == 2.0
    assert record["peak_memory_bytes"] == 123
    assert record["result_sha256"] == harness.sha256(harness.canonical(last))
    assert record["budget_counters"] == {"pairs": 4}
    assert record["semantic_stage"] == last["semantic_stage"]
    assert record["node_counts"] == {"old": 1, "new": 1}
    assert record["row_count"] == 1
    assert record["categories"] == {"MODIFIED": 1}
    assert record["quality"] == harness.quality(case, last, False)
    assert record["quality_whole_node"] == harness.quality(case, last, True)


@pytest.mark.parametrize("already_tracing", [False, True])
def test_only_the_job_is_measured_and_existing_tracing_is_preserved(monkeypatch, already_tracing):
    from experiments.aedd import harness

    case, result = metric_example("CONTENT", [])
    events = []
    active = already_tracing

    def start():
        nonlocal active
        active = True
        events.append("start")

    def stop():
        nonlocal active
        active = False
        events.append("stop")

    def memory():
        events.append("memory")
        return (100, 250) if "job" in events else (100, 1000)

    def clock():
        events.append("clock")
        return float(events.count("clock"))

    monkeypatch.setattr(harness.tracemalloc, "is_tracing", lambda: active)
    monkeypatch.setattr(harness.tracemalloc, "start", start)
    monkeypatch.setattr(harness.tracemalloc, "stop", stop)
    monkeypatch.setattr(harness.tracemalloc, "reset_peak", lambda: events.append("reset"))
    monkeypatch.setattr(harness.tracemalloc, "get_traced_memory", memory)
    monkeypatch.setattr(harness.time, "perf_counter", clock)
    monkeypatch.setattr(harness.jobs, "compare_structured_texts",
                        lambda *args: events.append("job") or result)
    monkeypatch.setattr(harness.jobs, "check_compact_size",
                        lambda *args: pytest.fail("the job already checked compact size"))
    monkeypatch.setattr(harness.StructuredComparisonResponse, "model_validate",
                        lambda *args: events.append("validate"))
    timings, peaks = [], []
    harness.run_once(case, timings=timings, peaks=peaks)
    assert events == (([] if already_tracing else ["start"]) +
                      ["memory", "reset", "clock", "job", "clock", "memory"] +
                      ([] if already_tracing else ["stop"]) + ["validate"])
    assert timings == [1.0]
    assert peaks == [150]
    assert active is already_tracing


@pytest.mark.parametrize("error_type", [ValueError, RuntimeError, TypeError])
def test_unexpected_job_errors_propagate_and_restore_budget(monkeypatch, error_type):
    from experiments.aedd import harness

    case, _ = metric_example("CONTENT", [])
    original = harness.compact_alignment.AlignmentBudget

    def fail(*args):
        raise error_type("unexpected")

    monkeypatch.setattr(harness.jobs, "compare_structured_texts", fail)
    with pytest.raises(error_type, match="unexpected"):
        harness.run_once(case)
    assert harness.compact_alignment.AlignmentBudget is original


def test_schema_validation_errors_propagate(monkeypatch):
    from pydantic import ValidationError
    from experiments.aedd import harness

    case, _ = metric_example("CONTENT", [])
    monkeypatch.setattr(harness.jobs, "compare_structured_texts", lambda *args: {})
    with pytest.raises(ValidationError):
        harness.run_once(case)


@pytest.mark.parametrize("name", ["AlignmentBudgetError", "AlignmentResultTooLargeError",
                                 "StructureTooLargeError", "TextTooLongError"])
def test_explicit_refusals_are_recorded(monkeypatch, name):
    from app.engines import alignment_budget
    from experiments.aedd import harness

    case, _ = metric_example("CONTENT", [])
    error_type = getattr(harness.jobs, name) if name == "TextTooLongError" else getattr(alignment_budget, name)

    def refuse(*args):
        raise error_type("tight limit")

    monkeypatch.setattr(harness.jobs, "compare_structured_texts", refuse)
    status, result, _ = harness.run_once(case)
    assert status == getattr(error_type, "code", name)
    assert result == {"code": status, "detail": "tight limit"}
