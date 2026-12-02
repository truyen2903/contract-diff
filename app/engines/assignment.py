"""Maximum-weight partial bipartite assignment with exact dyadic objectives."""

import math
from collections import defaultdict

from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError


def components(edges):
    columns = defaultdict(list)
    rows = defaultdict(list)
    for i, j in edges:
        columns[j].append(i)
        rows[i].append(j)
    seen = set()
    for root in rows:
        if root in seen:
            continue
        left, right = set(), set()
        pending = [root]
        seen.add(root)
        while pending:
            i = pending.pop()
            left.add(i)
            for j in rows[i]:
                if j in right:
                    continue
                right.add(j)
                for neighbour in columns[j]:
                    if neighbour not in seen:
                        pending.append(neighbour)
                        seen.add(neighbour)
        yield sorted(left), sorted(right)


def hungarian(weights):
    # Shortest augmenting paths. Index zero is the unmatched sentinel column.
    n = len(weights)
    u, v = [0] * (n + 1), [0] * (n + 1)
    owner, predecessor = [0] * (n + 1), [0] * (n + 1)
    for row in range(1, n + 1):
        owner[0] = row
        distance = [None] * (n + 1)
        visited = [False] * (n + 1)
        column = 0
        while True:
            visited[column] = True
            i = owner[column]
            delta = None
            for j in range(1, n + 1):
                if visited[j]:
                    continue
                cost = -weights[i - 1][j - 1] - u[i] - v[j]
                if distance[j] is None or cost < distance[j]:
                    distance[j] = cost
                    predecessor[j] = column
                if delta is None or distance[j] < delta:
                    delta, next_column = distance[j], j
            for j in range(n + 1):
                if visited[j]:
                    u[owner[j]] += delta
                    v[j] -= delta
                else:
                    distance[j] -= delta
            column = next_column
            if owner[column] == 0:
                break
        while column:
            previous = predecessor[column]
            owner[column] = owner[previous]
            column = previous
    return [(owner[j] - 1, j - 1) for j in range(1, n + 1)]


SCORE_QUANT = 10 ** 9
UNCROSS_EPS = 1e-12


def uncross(pairs, raw_scores, left, right, old_pos, new_pos):
    """Key-agnostic equal-weight uncrossing across all matched pairs (F-19)."""
    ordered = sorted(pairs, key=lambda pair: old_pos[left[pair[0]]])
    result = dict(ordered)
    rows = [r for r, _ in ordered]
    # Repeatedly swap any crossing pair whose swapped raw edge sum equals current sum within 1e-12.
    # Each swap strictly reduces the number of (old_pos, new_pos) inversions, guaranteeing termination.
    while True:
        changed = False
        for idx_a in range(len(rows)):
            r1 = rows[idx_a]
            i1 = left[r1]
            for idx_b in range(idx_a + 1, len(rows)):
                r2 = rows[idx_b]
                s1, s2 = result[r1], result[r2]
                j1, j2 = right[s1], right[s2]
                if new_pos[j1] <= new_pos[j2]:
                    continue
                i2 = left[r2]
                if (i1, j2) not in raw_scores or (i2, j1) not in raw_scores:
                    continue
                cur_sum = raw_scores[(i1, j1)] + raw_scores[(i2, j2)]
                swap_sum = raw_scores[(i1, j2)] + raw_scores[(i2, j1)]
                if abs(swap_sum - cur_sum) <= UNCROSS_EPS:
                    result[r1], result[r2] = s2, s1
                    changed = True
        if not changed:
            break
    return list(result.items())


def solve_assignment(matrix, threshold=.4, alpha=0, *, old_pos=None, new_pos=None,
                     scope=None, old_keys=None, new_keys=None, budget=None, stage="assignment"):
    if not 0 <= alpha < threshold <= 1:
        raise ValueError("expected 0 <= alpha < threshold <= 1")
    m = len(matrix)
    n = len(matrix[0]) if m else len(new_pos or new_keys or ())
    if any(len(row) != n for row in matrix):
        raise ValueError("ragged matrix")
    old_pos = range(m) if old_pos is None else old_pos
    new_pos = range(n) if new_pos is None else new_pos
    m0, n0 = scope or (m, n)
    for positions, size, bound in ((old_pos, m, m0), (new_pos, n, n0)):
        if (type(bound) is not int or bound < size or len(positions) != size or len(set(positions)) != size
                or any(type(pos) is not int or not 0 <= pos < bound for pos in positions)):
            raise ValueError("invalid original assignment positions")
    if (old_keys is None) != (new_keys is None) or old_keys is not None and (len(old_keys) != m or len(new_keys) != n):
        raise ValueError("invalid assignment keys")
    a, b = max(m0 - 1, 1), max(n0 - 1, 1)
    m_scale = a * b
    m_sq = m_scale * m_scale
    q_alpha = round(alpha * SCORE_QUANT)
    eligible_raw = {}
    quant_weights = {}
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            if value is None:
                continue
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("invalid similarity")
            if value >= threshold:
                eligible_raw[i, j] = float(value)
                q_val = round(value * SCORE_QUANT)
                quant_weights[i, j] = max(1, q_val - q_alpha)
    budget = budget or AlignmentBudget()
    islands = list(components(eligible_raw))
    for left, right in islands:
        size = max(len(left), len(right))
        if size > budget.max_dimension:
            raise AlignmentBudgetError(f"{stage}: component dimension {size} > {budget.max_dimension}")
        budget.charge("cubic", size ** 3, stage)
    result = []
    for left, right in islands:
        size = max(len(left), len(right))
        base = size * m_sq + 1
        weights = [[0] * size for _ in range(size)]
        for r, i in enumerate(left):
            x_i = old_pos[i] * b
            for s, j in enumerate(right):
                if (i, j) in quant_weights:
                    y_j = new_pos[j] * a
                    t2 = m_sq - (x_i - y_j) ** 2
                    weights[r][s] = quant_weights[i, j] * base + t2
        pairs = [(r, s) for r, s in hungarian(weights) if weights[r][s]]
        pairs = uncross(pairs, eligible_raw, left, right, old_pos, new_pos)
        result.extend((left[r], right[s]) for r, s in pairs)
    return sorted(result)
