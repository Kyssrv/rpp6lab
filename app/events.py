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

   async def publish(self, event: OrderStatusChanged):
       queues = list(self.subscribers.get(event.order_id, set()))

       for queue in queues:
           await queue.put(event)

   async def subscribe(
       self,
       order_id: int,
   ) -> AsyncIterator[OrderStatusChanged]:
       queue = asyncio.Queue()
       self.subscribers[order_id].add(queue)

       try:
           while True:
               event = await queue.get()
               yield event
       finally:
           self.subscribers[order_id].discard(queue)

           if not self.subscribers[order_id]:
               self.subscribers.pop(order_id, None)


event_bus = EventBus()


async def publish_event(event: OrderStatusChanged):
   await event_bus.publish(event)


async def subscribe_order(
   order_id: int,
) -> AsyncIterator[OrderStatusChanged]:
   async for event in event_bus.subscribe(order_id):
       yield event