from __future__ import annotations

GAP = 1024


def between(left: int | None, right: int | None) -> int | None:
    if left is None and right is None:
        return GAP
    if left is None:
        assert right is not None
        if right > 1:
            return right // 2
        return None
    if right is None:
        return left + GAP
    if right - left > 1:
        return (left + right) // 2
    return None


def rebalance(sort_keys_in_order: list[int]) -> list[int]:
    return [(index + 1) * GAP for index in range(len(sort_keys_in_order))]
