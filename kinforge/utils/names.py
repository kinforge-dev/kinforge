def ns_join(namespace: str | None, name: str) -> str:
    if not namespace:
        return name
    return f"{namespace}/{name}"
