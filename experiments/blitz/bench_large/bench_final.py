#!/usr/bin/env python3
"""Harness: one fresh subprocess per (pair, mode). Safety: MemAvailable gate >= 8 GiB, RLIMIT_AS 12 GiB, kill on timeout."""
import argparse, json, os, pickle, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = "/home/truien/contract-diff/.venv/bin/python"
DATA, RES = HERE / "data" / "final", HERE / "results"
TREES = {"old": "/tmp/claude-1000/s/042016737737/scratchpad/wtOld", "new": "/tmp/claude-1000/s/042016737737/scratchpad/wtNew"}
GATE_KB = 8 * 1024 * 1024


def mem_avail_kb():
    for l in open("/proc/meminfo"):
        if l.startswith("MemAvailable"):
            return int(l.split()[1])


def run_child(args, timeout, tree, script="bench_final_child.py"):
    import resource
    if mem_avail_kb() < GATE_KB:
        return {"killed": "RAM gate before start", "mem_avail_kb": mem_avail_kb()}
    p = subprocess.Popen([PY, str(HERE / script), *args], preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (12 << 30, 12 << 30)), env={**os.environ, "REPO": TREES[tree]},
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    t0 = time.time(); min_av = 10 ** 9; peak_pss = 0
    while p.poll() is None:
        time.sleep(0.5)
        av = mem_avail_kb(); min_av = min(min_av, av)
        try:
            rss = int([l for l in open(f"/proc/{p.pid}/status") if l.startswith("VmRSS")][0].split()[1])
            peak_pss = max(peak_pss, rss)
        except Exception:
            pass
        if av < GATE_KB:
            p.kill(); p.wait(); return {"killed": "RAM gate (MemAvailable < 8 GiB)", "min_mem_avail_kb": min_av}
        if time.time() - t0 > timeout:
            p.kill(); p.wait(); return {"killed": f"harness timeout {timeout}s", "elapsed_s": time.time() - t0, "min_mem_avail_kb": min_av,
                                        "peak_rss_mb_sampled": peak_pss / 1024}
    out = p.stdout.read()
    return {"exit": p.returncode, "log_tail": out[-800:], "min_mem_avail_kb": min_av, "peak_rss_mb_sampled": peak_pss / 1024}


def one(pair, mode, tree, selfcmp=False, profile=False, timeout=3000):
    sys.path.insert(0, str(HERE))
    import analyze_final as analyze
    man = json.loads((DATA / "MANIFEST.json").read_text())[pair]
    old = DATA / man["old"]; new = old if selfcmp else DATA / man["new"]
    tag = f"final-{tree}-{pair}.{mode}{'.self' if selfcmp else ''}{'.prof' if profile else ''}"
    out_json = RES / f"{tag}.json"; keep = DATA / f"_keep_{tag}.pkl"
    args = [mode, str(old), str(new), str(out_json)]
    if not selfcmp and not profile and mode != "prod_worker":
        args += ["--keep", str(keep)]
    if selfcmp and mode != "prod_worker":
        args += ["--keep", str(keep)]
    if profile:
        args += ["--profile", "1"]
    meta = run_child(args, timeout, tree)
    d = json.loads(out_json.read_text()) if out_json.exists() and "killed" not in meta else {}
    d["harness"] = meta; d["tag"] = tag; d["tree"] = tree; d["pair"] = pair; d["selfcompare"] = selfcmp; d["profiled"] = profile
    if keep.exists():
        res = pickle.load(open(keep, "rb"))
        if selfcmp:
            d["selfcompare_changes"] = analyze.changes_summary(res)
        elif pair.startswith("synth"):
            truth = json.loads((DATA / man["truth"]).read_text())
            d["accuracy"] = analyze.analyze_synth(res, truth["truth"])
        else:
            truth = json.loads((DATA / man["truth"]).read_text())
            d["accuracy"] = analyze.analyze_real(res, truth, old)
        d["result_bytes_pickle"] = keep.stat().st_size
        keep.unlink()
    out_json.write_text(json.dumps(d, indent=1, default=str))
    print(tag, "ok" if d.get("ok") else d.get("error_type") or meta.get("killed"), f"{d.get('wall_s', 0):.1f}s",
          f"rss={d.get('peak_rss_mb_self', 0):.0f}MB", d.get("processing_status"), flush=True)
    return d


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs"); ap.add_argument("modes"); ap.add_argument("--trees", default="old,new"); ap.add_argument("--self", action="store_true")
    ap.add_argument("--profile", action="store_true"); ap.add_argument("--timeout", type=int, default=3000)
    a = ap.parse_args(); RES.mkdir(exist_ok=True)
    for pair in a.pairs.split(","):
        for mode in a.modes.split(","):
            for tree in a.trees.split(","):
                one(pair, mode, tree, a.self, a.profile, a.timeout)
