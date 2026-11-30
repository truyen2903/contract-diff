"""Verify frozen input hashes and complete independent diff coverage. No scoring."""
import json
from pathlib import Path

from pilot_lib import clean_page, load_verified, make_changes, sha256

ROOT = Path(__file__).resolve().parents[1]


def verify(root=ROOT):
    dataset, digest = load_verified(root)
    ids, summary = set(), []
    for pair in dataset["pairs"]:
        folder = root / "pairs" / pair["pair_id"]
        for side in ("old", "new"):
            assert (folder / (side + ".txt")).read_text(encoding="utf-8") == pair[side + "_text"] + "\n"
        assert json.loads((folder / "proposed_labels.json").read_text(encoding="utf-8")) == pair["changes"]
        if pair["kind"] == "NATURAL_TEMPLATE_REVISION":
            evidence = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
            for side in ("old", "new"):
                units, removed = [], []
                for page in evidence[side]["raw_pages"]:
                    actual, headers = clean_page(page["text"], page["physical_page"])
                    units.extend(actual)
                    removed.extend(headers)
                prefix = evidence[side]["excluded_scope_prefix"]
                assert prefix == units[:len(prefix)]
                assert units[len(prefix):] == evidence[side]["canonical_units"]
                assert removed == evidence[side]["removed_running_headers"]
                assert pair[side + "_text"] == "\n".join(u["text"] for u in evidence[side]["canonical_units"])
            assert make_changes(pair["pair_id"], evidence["old"]["canonical_units"], evidence["new"]["canonical_units"]) == pair["changes"]
        for change in pair["changes"]:
            assert change["change_id"] not in ids
            ids.add(change["change_id"])
            for side in ("old", "new"):
                assert change["proposal"][side + "_quote"] in pair[side + "_text"]
        summary.append({"pair_id": pair["pair_id"], "review_items": len(pair["changes"]),
                        "kind": pair["kind"], "largest_region_chars": max(
                            max(len(c["old_text"]), len(c["new_text"])) for c in pair["changes"])})
    for source in dataset["sources"]:
        assert sha256((root / source["file"]).read_bytes()) == source["sha256"]
    table_pair = next(p for p in dataset["pairs"] if p["pair_id"] == "T01")
    for side in ("old", "new"):
        for row in table_pair[side + "_table"]:
            cells = row["cells"]
            quantity, actual, price, amount, paid = (int(cells[i].replace(".", "")) for i in (3, 4, 5, 6, 7))
            assert quantity * price == amount and actual * price == paid
    old_rows = {r["row_id"]: r["cells"] for r in table_pair["old_table"]}
    new_rows = {r["row_id"]: r["cells"] for r in table_pair["new_table"]}
    changed_cells = {(rid, i) for rid in old_rows.keys() & new_rows.keys() for i, (a, b) in
                     enumerate(zip(old_rows[rid], new_rows[rid])) if a != b}
    labeled_cells = {tuple(c["table_coordinate"]) for c in table_pair["changes"] if c.get("table_coordinate")}
    assert changed_cells == labeled_cells
    assert len(old_rows.keys() - new_rows.keys()) == 1 and len(new_rows.keys() - old_rows.keys()) == 1
    negative = next(p for p in dataset["pairs"] if p["pair_id"] == "T03")
    assert negative["old_text"] == negative["new_text"]
    formatted = next(p for p in dataset["pairs"] if p["pair_id"] == "T02")
    assert formatted["old_table"] == formatted["new_table"]
    html = (root / "review.html").read_text(encoding="utf-8")
    embedded = json.JSONDecoder().raw_decode(html.split("const DATA=", 1)[1])[0]
    assert embedded == dataset and digest in html
    return {"status": "PASS", "dataset_sha256": digest, "verified_artifacts": len(dataset["artifacts"]),
            "review_items": len(ids), "sources": len(dataset["sources"]), "pairs": summary,
            "all_changed_table_cells_covered": True, "table_amounts_consistent": True,
            "all_natural_diff_opcodes_covered": True, "contractdiff_executed": False,
            "review_status": "PENDING_HUMAN_REVIEW"}


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
