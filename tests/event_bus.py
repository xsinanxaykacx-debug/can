"""
Basit thread-safe event bus: SSE istemcilerine push için.
"""
import json
import queue
import threading


class EventBus:
    def __init__(self, max_queue=50):
        self._lock = threading.Lock()
        self._subscribers = set()
        self._max_queue = max_queue

    def subscribe(self):
        q = queue.Queue(maxsize=self._max_queue)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event_type, payload):
        message = json.dumps(
            {"type": event_type, "payload": payload},
            ensure_ascii=False,
        )
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(message)
            except queue.Full:
                # Yavaş istemci: en eski mesajı at, yenisini koy
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(message)
                except queue.Full:
                    pass


BUS = EventBus()