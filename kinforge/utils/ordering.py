from typing import Dict, Iterable, Tuple


def sorted_items(d: Dict[str, object]) -> Iterable[Tuple[str, object]]:
    return sorted(d.items(), key=lambda kv: kv[0])
