"""Limiteur de débit en mémoire à fenêtre glissante (60 s par clé)."""

import time
from collections import deque


class SlidingWindowRateLimiter:
    """Compteur par clé sur une fenêtre glissante ; `limit <= 0` désactive le contrôle."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, limit: int) -> bool:
        """Enregistre une frappe sur `key` ; False si la limite de la fenêtre est atteinte."""
        if limit <= 0:
            return True
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def retry_after_seconds(self, key: str) -> int:
        """Secondes avant la prochaine frappe autorisée (pour l'en-tête `Retry-After`)."""
        hits = self._hits.get(key)
        if not hits:
            return 1
        oldest = self._window - (time.monotonic() - hits[0])
        return max(1, int(oldest) + 1)

    def reset(self) -> None:
        """Vide toutes les fenêtres (usage tests)."""
        self._hits.clear()
