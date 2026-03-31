def backoff_seconds(retry_count: int) -> int:
    # ajuste como quiser
    schedule = [10, 30, 60, 120, 300]
    idx = max(0, min(retry_count - 1, len(schedule) - 1))
    return schedule[idx]



