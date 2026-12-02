"""Read-only Gate 7 & Gate 11 baseline security and data-integrity audit."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

AEDD_ROOT = Path(r"C:\Users\Admin\contract-diff-aedd")
DEMO_ROOT = Path(r"C:\Users\Admin\contract-diff")
SEC_ROOT = Path(r"C:\Users\Admin\contract-diff-sec15a")

SECRET_PATTERNS = {
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b"),
    "openai_key": re.compile(r"\bsk-[A-Za-z0-9_-]{32,}\b"),
    "anthropic_key": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "bearer_jwt": re.compile(r"Bearer\s+eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
}

FRONTEND_XSS_PATTERNS = {
    "dangerouslySetInnerHTML": re.compile(r"dangerouslySetInnerHTML"),
    "innerHTML_assign": re.compile(r"\.innerHTML\s*="),
    "outerHTML_assign": re.compile(r"\.outerHTML\s*="),
    "document_write": re.compile(r"\bdocument\.write\s*\("),
    "eval_call": re.compile(r"\beval\s*\("),
    "new_Function": re.compile(r"\bnew\s+Function\s*\("),
}

BACKEND_DANGER_PATTERNS = {
    "shell_true": re.compile(r"shell\s*=\s*True"),
    "os_system": re.compile(r"\bos\.system\s*\("),
    "eval_call": re.compile(r"\beval\s*\("),
    "exec_call": re.compile(r"\bexec\s*\("),
    "yaml_unsafe": re.compile(r"yaml\.load\s*\([^)]*\)(?!.*SafeLoader)"),
    "temp_mktemp": re.compile(r"\btempfile\.mktemp\s*\("),
}


def scan_patterns(root: Path, globs: list[str], patterns: dict[str, re.Pattern[str]], skip_dirs: set[str]) -> list[dict]:
    hits: list[dict] = []
    for pattern_glob in globs:
        for path in sorted(root.rglob(pattern_glob)):
            if any(part in skip_dirs for part in path.parts):
                continue
            if not path.is_file() or path.stat().st_size > 2_000_000:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for name, regex in patterns.items():
                for match in regex.finditer(text):
                    line_no = text.count("\n", 0, match.start()) + 1
                    hits.append({
                        "file": str(path.relative_to(root)),
                        "line": line_no,
                        "rule": name,
                    })
    return hits


def check_frozen_pilot() -> dict:
    # Verify git tracked files in output/ are unmodified in both demo and aedd,
    # and hash all files in demo output/ to record baseline inventory.
    diff_demo = subprocess.run(
        ["git", "-C", str(DEMO_ROOT), "diff", "6dd3d8c", "--", "output"],
        capture_output=True, text=True, check=False,
    )
    diff_aedd = subprocess.run(
        ["git", "-C", str(AEDD_ROOT), "diff", "6dd3d8c", "--", "output"],
        capture_output=True, text=True, check=False,
    )
    out_dir = DEMO_ROOT / "output"
    files = sorted(p for p in out_dir.rglob("*") if p.is_file()) if out_dir.exists() else []
    manifest_hash = hashlib.sha256()
    for p in files:
        rel = str(p.relative_to(DEMO_ROOT)).replace("\\", "/")
        manifest_hash.update(rel.encode("utf-8"))
        manifest_hash.update(b"\0")
        manifest_hash.update(hashlib.sha256(p.read_bytes()).digest())
    return {
        "demo_git_diff_6dd3d8c_output_empty": diff_demo.returncode == 0 and diff_demo.stdout.strip() == "",
        "aedd_git_diff_6dd3d8c_output_empty": diff_aedd.returncode == 0 and diff_aedd.stdout.strip() == "",
        "demo_output_file_count": len(files),
        "demo_output_tree_sha256_16": manifest_hash.hexdigest()[:16],
    }


def check_route_filename_sanitization() -> list[dict]:
    findings = []
    for rel in ["app/api/routes/documents.py", "app/api/routes/comparisons.py", "app/api/routes/structured.py"]:
        text = (AEDD_ROOT / rel).read_text(encoding="utf-8")
        has_safe = "safe_filename" in text
        findings.append({
            "route_file": rel,
            "uses_safe_filename": has_safe,
            "planned_fix_milestone": None if has_safe else "M9 (P7-HARDENING)",
        })
    return findings


def check_csp_and_headers() -> dict:
    index_html = (AEDD_ROOT / "frontend/index.html").read_text(encoding="utf-8")
    main_py = (AEDD_ROOT / "app/main.py").read_text(encoding="utf-8")
    report_ts = (AEDD_ROOT / "frontend/src/report.ts").read_text(encoding="utf-8")
    return {
        "frontend_index_has_csp_meta": "Content-Security-Policy" in index_html,
        "frontend_index_has_no_referrer": 'name="referrer" content="no-referrer"' in index_html,
        "frontend_index_object_src_none": "object-src 'none'" in index_html,
        "frontend_index_base_uri_none": "base-uri 'none'" in index_html,
        "backend_has_body_limit_middleware": "RequestBodyLimitMiddleware" in main_py,
        "backend_strips_validation_input": 'key != "input"' in main_py,
        "report_ts_has_escapeHtml": "function escapeHtml" in report_ts,
        "report_ts_has_csp_meta_in_exported_html": "Content-Security-Policy" in report_ts,
    }


def main() -> None:
    skip = {".git", "node_modules", "dist", ".venv", "__pycache__", ".pytest_cache"}
    secret_hits_code = scan_patterns(
        AEDD_ROOT,
        ["*.py", "*.ts", "*.tsx", "*.js", "*.json", "*.md", "*.html", "*.css", "*.toml", "*.yml", "*.yaml"],
        SECRET_PATTERNS,
        skip | {"snapshots"},
    )
    frontend_xss_hits = scan_patterns(
        AEDD_ROOT / "frontend/src",
        ["*.ts", "*.tsx"],
        FRONTEND_XSS_PATTERNS,
        skip,
    )
    backend_danger_hits = scan_patterns(
        AEDD_ROOT / "app",
        ["*.py"],
        BACKEND_DANGER_PATTERNS,
        skip,
    )
    report = {
        "audit_date": "2026-12-01",
        "scope": "Gate 7 & Gate 11 baseline (pre-M2, H3a8 + isolated SEC-F15.2-A pending Codex Gate 6)",
        "secret_scan": {
            "hit_count": len(secret_hits_code),
            "hits": secret_hits_code,
        },
        "frontend_xss_sink_scan": {
            "hit_count": len(frontend_xss_hits),
            "hits": frontend_xss_hits,
        },
        "backend_dangerous_primitive_scan": {
            "hit_count": len(backend_danger_hits),
            "hits": backend_danger_hits,
        },
        "route_filename_sanitization": check_route_filename_sanitization(),
        "csp_and_http_hardening": check_csp_and_headers(),
        "frozen_pilot_integrity": check_frozen_pilot(),
    }
    out_path = AEDD_ROOT / ".orchestration/runs/security-audit-baseline.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
