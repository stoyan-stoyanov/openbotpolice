"""What a review cost: each reply's token counts and price, and a running total of them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypeGuard


def is_number(value: object) -> TypeGuard[int | float]:
    """A count or a price: a number, and not a bool."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def message_usage(message: object) -> dict[str, Any]:
    """What one reply cost: its token counts, and the price where the gateway gave one."""
    usage = dict(getattr(message, "usage_metadata", None) or {})
    cost = (getattr(message, "response_metadata", None) or {}).get("cost")
    if usage and is_number(cost):
        usage["cost"] = cost
    return usage


def spent(usage: Mapping[str, Any]) -> dict[str, Any]:
    """A review's usage as the store keeps it: cached input and reasoning stay unknown where the
    provider didn't report them, and so does the price."""

    def count(value: object) -> int | None:
        return int(value) if is_number(value) else None

    cost = usage.get("cost")
    return {
        "input_tokens": count(usage.get("input_tokens")) or 0,
        "output_tokens": count(usage.get("output_tokens")) or 0,
        "cached_tokens": count((usage.get("input_token_details") or {}).get("cache_read")),
        "reasoning_tokens": count((usage.get("output_token_details") or {}).get("reasoning")),
        "cost": cost if is_number(cost) else None,
    }


def merge_usage(current: Mapping[str, Any] | None, added: Mapping[str, Any] | None) -> dict[str, Any]:
    """A running total of usage: the three token counts always, and with them whatever else a
    provider reported, such as cached and cache-written input, reasoning and the price."""

    def add(total: Mapping[str, Any], more: Mapping[str, Any]) -> dict[str, Any]:
        summed = dict(total)
        for key, value in more.items():
            if isinstance(value, Mapping):
                summed[key] = add(summed.get(key) or {}, value)
            elif is_number(value):
                summed[key] = round(summed.get(key, 0) + value, 10)
        return summed

    return add({"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, **(current or {})}, added or {})
