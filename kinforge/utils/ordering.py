from typing import Any, Callable, Dict, Iterable, List, Tuple


def sorted_items(d: Dict[str, object]) -> Iterable[Tuple[str, object]]:
    return sorted(d.items(), key=lambda kv: kv[0])


def stable_sort(items: Iterable[object], key: Callable[[object], Any]) -> List[object]:
    return sorted(items, key=key)
