"""One place that decides what a valid registered class set looks like.

Milestones 1-6 hard-coded `[1, 2, 3, 4, 5]` in five separate files. That assertion
was doing real work — it stopped class identifiers drifting silently between a
dataset, a manifest and a checkpoint — so Milestone 7 generalizes it rather than
deleting it.

The structural invariant that actually matters is denseness: torchvision reserves
label 0 for background and sizes its classification head as `max(class_id) + 1`, so
identifiers must be exactly `1..N` with no gaps. A caller that knows the exact set it
expects can additionally pin it, which is how the frozen five-class protocol stays
enforceable while the generator moves to twenty-one classes.
"""

from __future__ import annotations

from collections.abc import Iterable


def validate_dense_class_ids(
    class_ids: Iterable[int],
    context: str,
    expected: Iterable[int] | None = None,
) -> list[int]:
    """Return the sorted identifiers, or raise explaining exactly what is wrong."""
    resolved = sorted(int(value) for value in class_ids)
    if not resolved:
        raise ValueError(f"{context} declares no class identifiers")
    if len(set(resolved)) != len(resolved):
        raise ValueError(f"{context} repeats a class identifier: {resolved}")
    dense = list(range(1, len(resolved) + 1))
    if resolved != dense:
        raise ValueError(
            f"{context} must use dense class identifiers {dense[0]}..{dense[-1]} "
            f"because label 0 is reserved for background; got {resolved}"
        )
    if expected is not None:
        wanted = sorted(int(value) for value in expected)
        if resolved != wanted:
            raise ValueError(f"{context} expected class identifiers {wanted}, got {resolved}")
    return resolved


def head_width(class_ids: Iterable[int]) -> int:
    """Classification head size: background plus one output per registered class."""
    resolved = sorted(int(value) for value in class_ids)
    if not resolved:
        raise ValueError("cannot size a classification head for an empty class set")
    return resolved[-1] + 1
