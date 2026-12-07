"""One set of cumulative counters per comparison, including recovery and margins."""

from dataclasses import dataclass, field
from time import monotonic

from app.core import config


class AlignmentBudgetError(ValueError):
    code = "ALIGNMENT_BUDGET_EXCEEDED"
    side = None
    resource = None


class StructureTooLargeError(ValueError):
    code = "STRUCTURE_TOO_LARGE"


class AlignmentResultTooLargeError(ValueError):
    code = "RESULT_TOO_LARGE"
    side = None


@dataclass
class AlignmentBudget:
    max_pairs: int = field(default_factory=lambda: config.MAX_ALIGNMENT_PAIRS)
    max_index_postings: int = field(default_factory=lambda: config.MAX_INDEX_POSTINGS)
    max_score_work: int = field(default_factory=lambda: config.MAX_SCORE_WORK)
    max_dimension: int = field(default_factory=lambda: config.MAX_ASSIGNMENT_DIMENSION)
    max_cubic: int = field(default_factory=lambda: config.MAX_ASSIGNMENT_CUBIC)
    max_lis: int = field(default_factory=lambda: config.MAX_LIS_WORK)
    max_diff_total: int = field(default_factory=lambda: config.MAX_DIFF_TOTAL_WORK)
    max_recovery_work: int = field(default_factory=lambda: config.MAX_RECOVERY_WORK)
    max_b3_entities: int = field(default_factory=lambda: config.MAX_B3_ENTITIES_TOTAL)
    max_b3_entities_per_node: int = field(default_factory=lambda: config.MAX_B3_ENTITIES_PER_NODE)
    max_b3_pair_candidates: int = field(default_factory=lambda: config.MAX_B3_PAIR_CANDIDATES)
    max_b3_pair_candidates_total: int = field(default_factory=lambda: config.MAX_B3_PAIR_CANDIDATES_TOTAL)
    max_b3_token_ops: int = field(default_factory=lambda: config.MAX_B3_TOKEN_OPERATIONS)
    max_table_cells: int = field(default_factory=lambda: config.MAX_TABLE_CELLS_TOTAL)
    max_table_entities: int = field(default_factory=lambda: config.MAX_TABLE_ENTITIES_TOTAL)
    used: dict = field(default_factory=dict, init=False)
    prune_work: int = field(default=0, init=False)
    deadline: float | None = field(default=None, init=False)

    def check_deadline(self):
        if self.deadline is not None and monotonic() >= self.deadline:
            raise AlignmentBudgetError("Automatic PDF tier exhausted its processing time budget")

    def charge(self, resource, work, stage):
        if self.deadline is not None:
            self.check_deadline()
        total = self.used.get(resource, 0) + work
        limit = getattr(self, "max_" + resource)
        if total > limit:
            error = AlignmentBudgetError(f"{stage}: {resource} {total} > {limit}")
            error.resource = resource
            raise error
        self.used[resource] = total
