"""Proteção mínima da API: chave opcional e limite de taxa por cliente."""

import secrets
import threading
import time
from collections import deque
from collections.abc import Callable


def api_key_matches(expected: str, received: str | None) -> bool:
    """True quando não há chave configurada, ou quando a recebida confere (comparação em tempo constante)."""

    if not expected:
        return True
    return received is not None and secrets.compare_digest(expected.encode(), received.encode())


class RateLimiter:
    """Janela deslizante de 60 segundos por cliente, em memória.

    Vale para um processo. Com mais de uma réplica, cada uma conta sozinha: o
    limite real vira `limite x réplicas`. Para produção, o lugar certo é o
    gateway ou um contador compartilhado.
    """

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic, max_clients: int = 10_000):
        self.per_minute = per_minute
        self._clock = clock
        self._max_clients = max_clients
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        if self.per_minute <= 0:
            return True
        now = self._clock()
        with self._lock:
            if client not in self._events and len(self._events) >= self._max_clients:
                self._drop_idle(now)
            events = self._events.setdefault(client, deque())
            while events and now - events[0] >= 60:
                events.popleft()
            if len(events) >= self.per_minute:
                return False
            events.append(now)
            return True

    def _drop_idle(self, now: float) -> None:
        for key in [key for key, events in self._events.items() if not events or now - events[-1] >= 60]:
            del self._events[key]
        if len(self._events) >= self._max_clients:
            # Tabela cheia de clientes ativos: melhor esquecer contadores do que crescer sem limite.
            self._events.clear()
