# SUPERSEDED — Split into `SEC-F15-2A-hotfix-spec.md` and `SEC-F15-2B-pdf-dos-hardening-spec.md`

> **DO NOT IMPLEMENT FROM THIS FILE.**
> Per `DEC-SEC15-SPLIT-20261201` (resolving Claude Package #02 findings `SEC-1..SEC-4`), this Revision 2 monolithic spec has been permanently split into two Revision 3 specs:
> 1. **`.orchestration/specs/SEC-F15-2A-hotfix-spec.md`** — Narrow streaming `MAX_TEXT_CHARS` + source-verified `page.close()` hotfix (runs immediately after `H3a7-R`).
> 2. **`.orchestration/specs/SEC-F15-2B-pdf-dos-hardening-spec.md`** — Deep PDF resource-bomb hardening (FlateDecode inflation cap, ToUnicode expansion cap, vector-operator cap, empirically calibrated OS worker RAM cap).
