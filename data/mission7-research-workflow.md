# ContractDiff research intake and evaluation

## Unit of independence

A source document is an original contract or blank contract form with an issuer
and provenance. A root family includes all versions of that original and its
derivatives, mirrors and near-duplicate forms. A document version is a specific
byte artifact and transcript. A revision pair is two versions from one family
with a recorded relationship. An annotation record is one reviewer's decision.
Gold is the adjudicated, versioned result. A synthetic engineering fixture
exercises implementation behavior. All six current families belong to that
last category, so there are 24 empty inventory slots and 30 scientific roots
still to qualify.

## Ranked public leads

All three leads are Vietnamese blank-form sources. Project reuse and redistribution
remain `LICENSE_UNVERIFIED`. Blank fields suggest low personal-data risk,
subject to attachment and embedded-example review. Signed private contracts
are outside intake. The links record source evidence without adding originals.

| Priority and publisher | Contract forms and format | Lineage and revision feasibility |
| --- | --- | --- |
| 1. Ministry of Construction, 1040/QĐ-BXD | Public publisher register with RAR. Public provincial copies include a 30-page design consultancy PDF and a 53-page works PDF. | Group the published forms provisionally. Shared boilerplate and predecessor forms require a lineage check before counting separate families or pairing versions. [Issuer register](https://moc.gov.vn/vn/pages/ChiTietVanBan.aspx?TypeVB=1&vID=5003) · [Design PDF](https://tuphap.hatinh.gov.vn/storage/2026/6/posts/2._Mau_hop_dong_thiet_ke.pdf) · [Works PDF](https://tuphap.hatinh.gov.vn/storage/2026/6/posts/6._Mau_hop_dong_thi_cong.pdf) |
| 2. Ministry of Construction, 05/2024/TT-BXD | Public publication and consolidated Appendix VI listing sale, lease-purchase and rental templates. Appendix metadata verified. Direct appendix fetch timed out during review. | Group the related forms, mirrors and consolidations provisionally. Version pairs require a verified comparison of the original texts. [Publisher index](https://vbpl.moj.gov.vn/boxaydung/Pages/vbpq-toanvan.aspx?ItemID=169122) · [Consolidated appendix](https://moc.gov.vn/Images/FileVanBan/BXD_17-VBHN-BXD_24032026_Phuluc%281%29.pdf) |
| 3. Ministry of Home Affairs, 05/2023/TT-BNV | Public-sector service and employment forms in a signed issuer PDF. Public PDF opened, with no extractable lines exposed by the browsing parser. | Reuses the existing inventory lead. Check extraction fidelity and shared lineage before assigning a family. No revision pair verified. [Issuer register](https://vanban.chinhphu.vn/?docid=207916&pageid=27160) |

## Intake and sign-off

1. Record issuer, canonical URL, retrieval date, version, category, format and access restrictions. Obtain author approval for documented reuse terms that cover storage, annotation and any intended redistribution.
2. Screen placeholders and examples for personal data. Keep originals and permission evidence in approved storage. Record source and normalized transcript hashes, the extraction method, page map and redaction decisions.
3. Compare exact hashes and normalized clause overlap across candidates. Inspect suspected derivatives manually. Assign one root and one split to every related version, including publisher mirrors, consolidations and generated edits.
4. Apply the existing RQ1, RQ2 and RQ3 annotation protocols. Record independent decisions before adjudication, with reviewer ID, time, guideline version, evidence spans and input hashes. Keep machine drafts separate from adjudicated labels.
5. For an author-approved sourced contract, record `source_kind: sourced_contract`, `independence_status: VERIFIED`, `independent_annotation: true`, and evidence references in `provenance_evidence`, `license_evidence` and `adjudication_evidence`. The validator checks presence. Humans must authenticate the referenced records. Reserved `SYN_` and `FIX_` templates remain engineering fixtures.
6. Follow the [lock protocol](dataset_lock_protocol.md) after qualifying enough independent families for 8/7/15. Freeze hashes, case membership, the scorer and the configuration. Tune using validation families. Authorize final execution separately.

## Executable engineering checks

```powershell
$env:PYTHONIOENCODING='utf-8'
& .venv/Scripts/python.exe -m experiments.check_alignment_data
& .venv/Scripts/python.exe -m experiments.evaluate_structure
& .venv/Scripts/python.exe -m experiments.evaluate_alignment --engineering-only
```

RQ1 should report exact and relaxed structure metrics by node type and source
format. RQ2 should report Oracle Tree and End-to-End independently, with both
move definitions, candidate recall and rejected-case counts. RQ3 needs a
benchmarked semantic scorer for per-signal precision, recall and F1, plus
ambiguity, unsupported cases and review priority agreement.

Before authorizing scientific execution, bind pairs to manifest-approved
family IDs and transcript hashes. RQ2 currently trusts the pair's declared
split. RQ1's explicit holdout switch lacks a lock check. A reviewed RQ3
scientific scoring CLI is still needed. Record manifest and label hashes,
code revision, configuration, split, mode, counts, metrics and limitations
alongside every future result.
