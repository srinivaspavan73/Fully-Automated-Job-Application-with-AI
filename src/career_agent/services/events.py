"""
Real-time Event Manager and Notification Broadcaster.
Supports SSE (Server-Sent Events) streams and event subscriptions for HITL interventions,
application state updates, and job discovery events.
"""

from typing import Dict, Any, AsyncGenerator, List, Set
import asyncio
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class EventBroadcaster:
    """
    In-memory async pub-sub event broadcaster for real-time dashboard notifications.
    """

    def __init__(self):
        self._subscribers: Set[asyncio.Queue] = set()

    async def subscribe(self) -> AsyncGenerator[str, None]:
        """
        Subscribes a client to SSE event stream.
        Yields formatted Server-Sent Event strings.
        """
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(queue)
        logger.info(f"New client subscribed to SSE stream. Total subscribers: {len(self._subscribers)}")

        try:
            # Yield initial connection confirmation
            init_event = self._format_sse_message(
                event_type="connection",
                data={"status": "connected", "timestamp": datetime.now(timezone.utc).isoformat()},
            )
            yield init_event

            while True:
                data = await queue.get()
                yield data
        except asyncio.CancelledError:
            logger.info("Client disconnected from SSE stream.")
        finally:
            self._subscribers.discard(queue)

    async def broadcast(self, event_type: str, payload: Dict[str, Any]) -> None:
        """
        Broadcasts an event payload to all active subscribers.
        """
        if not self._subscribers:
            return

        message = self._format_sse_message(event_type, payload)
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(message)
            except Exception as e:
                logger.warning(f"Error dispatching event to queue: {e}")

    def _format_sse_message(self, event_type: str, data: Dict[str, Any]) -> str:
        data_str = json.dumps(data)
        return f"event: {event_type}\ndata: {data_str}\n\n"


# Global singleton event broadcaster instance
event_broadcaster = EventBroadcaster()
