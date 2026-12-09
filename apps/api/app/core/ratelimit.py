"""Tiny in-memory sliding-window limiter (single process; move to Redis when the API runs with several workers)."""
import collections, time

class SlidingWindow:
    def __init__(self, limit: int, window_s: float, now=time.monotonic):
        self.limit, self.window, self.now = limit, window_s, now
        self.hits: dict[str, collections.deque] = collections.defaultdict(collections.deque)

    def _prune(self, key):
        q, t = self.hits[key], self.now()
        while q and t - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        return len(self._prune(key)) >= self.limit

    def hit(self, key: str):
        self._prune(key).append(self.now())

    def reset(self, key: str):
        self.hits.pop(key, None)

login_by_email = SlidingWindow(5, 300)      # 5 failed logins / 5 min per email
login_by_ip = SlidingWindow(30, 300)        # 30 failed logins / 5 min per IP
