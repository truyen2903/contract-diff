# Official Integration & Compliance Mode Assessment (`MODE_A` vs `MODE_B`)

- **Date:** 2026-12-01
- **Assessed By:** Antigravity (Master Orchestrator) per Standing Governance Directive #10
- **Current Active Mode:** **`MODE_B — MANUAL_HANDOFF` (RETAINED)**

---

## 1. Official Vendor Policy Findings

| Provider | Consumer / Subscription OAuth Path | Commercial / Developer API Path | Local Binary Verified |
|---|---|---|---|
| **Anthropic (Claude Code)** | Consumer Terms of Service (Pro/Max). Intended for ordinary individual human-driven use through unmodified first-party CLI (`claude`). Heavy unattended loops, multi-agent automation harnesses, or proxying/reselling under subscription OAuth exhaust rolling caps and conflict with consumer terms. | Commercial Terms of Service (`ANTHROPIC_API_KEY` / Console / Bedrock / Vertex). Officially supported for CI/CD, programmatic pipelines, and multi-agent automation; note `claude --bare` explicitly restricts auth to `ANTHROPIC_API_KEY` (never reading OAuth/keychain). | `C:\Users\Admin\.local\bin\claude.exe` (`2.1.333`) |
| **OpenAI (Codex CLI)** | Consumer/Business subscription (`codex login`). Governed by fair-use and 5-hour rolling windows for individual/team interactive or lightweight local scripting; not intended for high-frequency unattended automated agent loops. | Developer API Terms + DPA (`OPENAI_API_KEY` / `CODEX_API_KEY`). Officially recommended by OpenAI docs for headless CI/CD pipelines, scheduled jobs, and multi-agent automation; data excluded from model training by default. | `C:\Users\Admin\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe` |
| **Google (Antigravity / Gemini CLI)** | Consumer/Workspace OAuth ("Sign in with Google"). Permitted only via unmodified first-party surfaces for the user's own workflows. Feeding consumer OAuth tokens into third-party agent harnesses or external automation wrappers violates ToS and risks account suspension. | Developer API Key (`GEMINI_API_KEY` via Google AI Studio / Vertex AI). Officially supported and recommended pathway for programmatic multi-agent frameworks, custom scripts, and CI/CD pipelines. | `C:\Users\Admin\AppData\Local\agy\bin\agy.exe` |

---

## 2. Decision & Conditions to Unlock `MODE_A`

- **Verdict:** **DO NOT ACTIVATE `MODE_A`. Retain `MODE_B — MANUAL_HANDOFF`.**
- **Reasons:**
  1. Current local CLIs (`claude`, `codex`, `agy`) are logged into personal subscription accounts, NOT isolated pay-as-you-go commercial API keys.
  2. Master Prompt §15 and Standing Governance Directives #1, #10, #11 strictly prohibit unauthorized subscription automation and unapproved API billing costs.
- **Exact Prerequisites to Transition to `MODE_A — OFFICIAL_SUPPORTED_INTEGRATION` in the Future:**
  1. Dedicated pay-as-you-go developer API keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` / `CODEX_API_KEY`, `GEMINI_API_KEY` or Vertex/Bedrock enterprise endpoints) configured outside the repository.
  2. Explicit user authorization for per-token API billing and spend caps.
  3. Bounded single-attempt non-interactive invocation using official CLI flags (`claude -p --bare`, `codex exec`) with hard timeout, zero retry loops, and zero credential sharing.
