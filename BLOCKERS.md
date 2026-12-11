# Alignment budget accounting

The production reference is the pre-T13 aligner at `a2f1ba4` with M6
enabled. Article blocking uses the same M6 candidate list, pair charge, and
posting charge. This includes every pair subsequently removed by an article
bound. The all-pairs mode is the oracle for scoring and alignment results.

The article bound pass records its estimated work in the separate
`prune_work` diagnostic. It admits a pass only if the candidate residue has
enough potentially avoidable character-scoring work and keeps the running
estimate within that allowance. It only uses the pruned list when certified
omissions cover the estimate. Equal keys and repeated keys supply no credit
for this check. The pass uses the full candidate list when the estimate
exceeds the available savings.

Production `score_work` includes the reference's lexical charge for all M6
candidates, including the certified omissions and their reused word
cosines. Repeated key pairs share a single charge. Article seeds can compute
titles early for the bound, with cache misses counted as pruning work. E5
then applies the reference title charge to the scores it needs, using the
exact seed scores as witnesses. A certified omission cannot give E5 a
stronger witness than the seeds that displaced it.

E5 uses the true second-best cutoff on anchors. The pre-T13 implementation
could use the larger of two anchor witnesses and skip a title that the
corrected cutoff needs. The aligner computes that title for correctness and
charges it to `score_work` only when the reference cutoff would necessarily
have required the work. Certified omissions incur no title charge. All
production limits and `AlignmentBudget.charge` semantics stay the same.
