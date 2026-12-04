# T18 evaluation parity

The scorer-v2 runs through pair 40 matched the T16 scoring results on all
40 pairs. The deterministic per-pair records still differ from T16 in
`engine_table_diffs` for pairs 19 and 21 and in the `table_entities` budget
counter for pairs 19, 21, and 40.

A control run restored only the alignment files from `c9b9e9d` in a snapshot
of the working tree and reproduced the differences on those three pairs.
Full record parity is blocked by the table and entity behavior in that
snapshot, outside the T18 alignment files. The candidate report is
`experiments/blitz/results/candidate-t18.json`.
