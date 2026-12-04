# Alignment budget accounting

Article blocking keeps the existing dense equal-key preflight. It charges one
`pairs` unit before each seed score and before handing each unresolved pair to
the existing scorer. This includes pairs served by a component cache and pairs
for which the existing scorer can skip title work. A pair removed by a certified
upper bound consumes bound work but no full-score pair unit.

The bound pass charges `score_work` for vector inspection, title bounds, and
any word cosine it computes. It charges `index_postings` for the posting
entries represented by its rare-term queries. When a word cosine is reused,
the exact scorer charges the remaining character work. Both memoized and
bit-parallel title scores retain the existing title work estimate. The seed
phase can evaluate a title earlier than the original scorer. With tight limits,
the first exhausted resource can therefore differ. All limits, equal-key
guards, and assignment charges use the existing production settings.
