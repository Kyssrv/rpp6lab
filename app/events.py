
import asyncio
from dataclasses import dataclass
from collections import defaultdict
from typing import AsyncIterator


@dataclass
class OrderStatusChanged:
    order_id: int
    status: str


class EventBus:
    def __init__(self):
        self.subscribers: dict[int, set[asyncio.Queue]] = defaultdict(set)

    def register(self, order_id: int) -> asyncio.Queue:
        """Регистрирует подписчика и создаёт очередь событий."""
        queue = asyncio.Queue()
        self.subscribers[order_id].add(queue)
        return queue

    def unregister(self, order_id: int, queue: asyncio.Queue) -> None:
        """Удаляет подписчика и освобождает его очередь."""
        queues = self.subscribers.get(order_id)

        if queues is None:
            return

        queues.discard(queue)

        if not queues:
            self.subscribers.pop(order_id, None)

    async def publish(self, event: OrderStatusChanged):
        """Отправляет событие всем подписчикам конкретного заказа."""
        queues = list(self.subscribers.get(event.order_id, set()))

        for queue in queues:
            await queue.put(event)

    async def subscribe(
        self,
        order_id: int
    ) -> AsyncIterator[OrderStatusChanged]:
        queue = self.register(order_id)

        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            self.unregister(order_id, queue)


event_bus = EventBus()


async def publish_event(event: OrderStatusChanged):
    await event_bus.publish(event)


async def subscribe_order(
    order_id: int
) -> AsyncIterator[OrderStatusChanged]:
    async for event in event_bus.subscribe(order_id):
        yield event
