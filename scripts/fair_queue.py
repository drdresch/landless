"""Fair first-pass scheduling: regional coverage before additional depth."""
from collections import deque

REGION_ORDER = ("OR", "PR", "WA", "MX", "CA", "ES", "West", "FR", "US")


def round_robin(items, key, order=()):
    """One item per nonempty group per round; stable order within groups."""
    buckets = {}
    for item in items:
        buckets.setdefault(key(item), deque()).append(item)
    keys = list(dict.fromkeys([*order, *buckets]))
    while buckets:
        for group in keys:
            if group not in buckets:
                continue
            yield buckets[group].popleft()
            if not buckets[group]:
                del buckets[group]
