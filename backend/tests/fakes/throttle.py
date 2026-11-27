class RecordingThrottle:
    """A `HostThrottle` that never waits and records `(host, interval)` of every call."""

    def __init__(self):
        self.waits: list[tuple[str, float]] = []

    def wait(self, host: str, interval_s: float) -> None:
        self.waits.append((host, interval_s))
