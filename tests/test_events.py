"""
Unit tests for EventBroadcaster and SSE real-time event streaming.
"""

import pytest
import asyncio
import json
from career_agent.services.events import EventBroadcaster


@pytest.mark.asyncio
async def test_event_broadcaster_subscribe_and_broadcast():
    broadcaster = EventBroadcaster()
    received_messages = []

    async def subscriber():
        async for msg in broadcaster.subscribe():
            received_messages.append(msg)
            if len(received_messages) >= 2:
                break

    subscriber_task = asyncio.create_task(subscriber())
    await asyncio.sleep(0.05)  # Allow subscriber to connect

    # Broadcast test event
    await broadcaster.broadcast("test_event", {"key": "value"})

    await asyncio.wait_for(subscriber_task, timeout=2.0)

    assert len(received_messages) == 2
    assert "event: connection" in received_messages[0]
    assert "event: test_event" in received_messages[1]
    assert '"key": "value"' in received_messages[1]
