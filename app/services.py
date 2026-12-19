from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import (
   Dish,
   Order,
   OrderItem,
   Restaurant,
)
from app.events import OrderStatusChanged, publish_event


class NotFound(Exception):
   pass


class TransitionNotAllowed(Exception):
   pass


class OrderValidationError(Exception):
   pass


async def create_order(
   session: AsyncSession,
   restaurant_id: int,
   customer_name: str,
   delivery_address: str,
   items: list[dict],
) -> Order:
   restaurant = await session.get(Restaurant, restaurant_id)

   if restaurant is None:
       raise NotFound("Ресторан не найден")

   if not customer_name.strip() or not delivery_address.strip():
       raise OrderValidationError("Укажите имя клиента и адрес доставки")

   if not 1 <= len(items) <= 10:
       raise OrderValidationError("Заказ должен содержать от 1 до 10 позиций")

   dish_ids = [item["dish_id"] for item in items]

   if len(dish_ids) != len(set(dish_ids)):
       raise OrderValidationError("Одно блюдо нельзя добавлять несколькими позициями")

   if any(not 1 <= item["quantity"] <= 20 for item in items):
       raise OrderValidationError("Количество блюда должно быть от 1 до 20")

   result = await session.execute(
       select(Dish).where(Dish.id.in_(dish_ids))
   )
   dishes = {dish.id: dish for dish in result.scalars().all()}

   if len(dishes) != len(dish_ids):
       raise NotFound("Одно или несколько блюд не найдены")

   if any(dish.restaurant_id != restaurant_id for dish in dishes.values()):
       raise OrderValidationError(
           "Все блюда должны принадлежать выбранному ресторану"
       )

   total = sum(
       (dishes[item["dish_id"]].price * item["quantity"] for item in items),
       Decimal("0.00"),
   )

   order = Order(
       restaurant_id=restaurant_id,
       customer_name=customer_name.strip(),
       delivery_address=delivery_address.strip(),
       status="CREATED",
       total=total,
   )

   session.add(order)
   await session.flush()

   for item in items:
       dish = dishes[item["dish_id"]]
       session.add(
           OrderItem(
               order_id=order.id,
               dish_id=dish.id,
               quantity=item["quantity"],
               price=dish.price,
           )
       )

   await session.commit()
   await session.refresh(order)

   await publish_event(
       OrderStatusChanged(order_id=order.id, status=order.status)
   )

   return order


async def _change_status(
   session: AsyncSession,
   order_id: int,
   expected_status: str,
   new_status: str,
) -> Order:
   order = await session.get(Order, order_id)

   if order is None:
       raise NotFound("Заказ не найден")

   if order.status != expected_status:
       raise TransitionNotAllowed(
           f"Переход {expected_status} → {new_status} "
           f"недопустим для заказа в состоянии {order.status}"
       )

   order.status = new_status

   await session.commit()
   await session.refresh(order)

   await publish_event(
       OrderStatusChanged(order_id=order.id, status=order.status)
   )

   return order


async def accept(session: AsyncSession, order_id: int) -> Order:
   return await _change_status(session, order_id, "CREATED", "ACCEPTED")


async def mark_ready(session: AsyncSession, order_id: int) -> Order:
   return await _change_status(session, order_id, "ACCEPTED", "READY")


async def mark_delivered(session: AsyncSession, order_id: int) -> Order:
   return await _change_status(session, order_id, "READY", "DELIVERED")


async def cancel(
   session: AsyncSession,
   order_id: int,
   reason: str,
) -> Order:
   if not 3 <= len(reason.strip()) <= 200:
       raise OrderValidationError(
           "Причина отмены должна содержать от 3 до 200 символов"
       )

   order = await session.get(Order, order_id)

   if order is None:
       raise NotFound("Заказ не найден")

   if order.status not in ("CREATED", "ACCEPTED"):
       raise TransitionNotAllowed(
           f"Нельзя отменить заказ в состоянии {order.status}"
       )

   order.status = "CANCELLED"
   order.cancel_reason = reason.strip()

   await session.commit()
   await session.refresh(order)

   await publish_event(
       OrderStatusChanged(order_id=order.id, status=order.status)
   )

   return order