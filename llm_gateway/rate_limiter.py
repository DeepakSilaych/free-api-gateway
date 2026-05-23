import asyncio
import time
from collections import defaultdict


class RateLimiter:
    def __init__(self):
        self._windows: dict[str, list[float]] = defaultdict(list)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._limits: dict[str, int] = {}

    def configure(self, provider: str, rpm: int):
        self._limits[provider] = rpm

    async def acquire(self, provider: str, timeout: float = 120.0) -> bool:
        rpm = self._limits.get(provider, 30)
        deadline = time.monotonic() + timeout

        while True:
            async with self._locks[provider]:
                now = time.monotonic()
                self._windows[provider] = [
                    t for t in self._windows[provider] if now - t < 60.0
                ]

                if len(self._windows[provider]) < rpm:
                    self._windows[provider].append(now)
                    return True

                oldest = self._windows[provider][0]
                wait_time = 60.0 - (now - oldest) + 0.1

            if time.monotonic() + wait_time > deadline:
                return False

            await asyncio.sleep(min(wait_time, 1.0))

    def stats(self, provider: str) -> dict:
        now = time.monotonic()
        window = [t for t in self._windows.get(provider, []) if now - t < 60.0]
        rpm = self._limits.get(provider, 30)
        return {
            "provider": provider,
            "rpm_limit": rpm,
            "used_last_60s": len(window),
            "remaining": rpm - len(window),
        }


limiter = RateLimiter()
