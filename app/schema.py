from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from enum import Enum

import strawberry
from graphql import GraphQLError
from sqlalchemy import select
from strawberry.dataloader import DataLoader
from strawberry.types import Info

from app import db, services
from app.db import Dish as DishModel
from app.events import subscribe_order


DecimalScalar = strawberry.scalar(
    Decimal,
    serialize=lambda value: str(value),
    parse_value=lambda value: Decimal(str(value)),
)


@strawberry.enum
class OrderStatus(Enum):
    CREATED = "CREATED"
    ACCEPTED = "ACCEPTED"
    READY = "READY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


def create_loaders(session):
    """DataLoader-ы создаются отдельно для каждого GraphQL-запроса."""

    async def load_restaurants(ids: list[int]):
        rows = await db.get_restaurants(session, ids)
        return [rows.get(int(item_id)) for item_id in ids]

    async def load_dishes(ids: list[int]):
        rows = await db.get_dishes(session, ids)
        return [rows.get(int(item_id)) for item_id in ids]

    async def load_items(order_ids: list[int]):
        rows = await db.get_items_by_orders(session, order_ids)
        return [rows.get(int(order_id), []) for order_id in order_ids]

    async def load_restaurant_dishes(restaurant_ids: list[int]):
        # Один SQL-запрос для блюд всех запрошенных ресторанов.
        result = await session.execute(
            select(DishModel)
            .where(DishModel.restaurant_id.in_([int(x) for x in restaurant_ids]))
            .order_by(DishModel.id)
        )
        grouped = defaultdict(list)
        for dish in result.scalars().all():
            grouped[dish.restaurant_id].append(dish)
        return [grouped.get(int(restaurant_id), []) for restaurant_id in restaurant_ids]

    return {
        "restaurants": DataLoader(load_fn=load_restaurants),
        "dishes": DataLoader(load_fn=load_dishes),
        "items": DataLoader(load_fn=load_items),
        "restaurant_dishes": DataLoader(load_fn=load_restaurant_dishes),
    }


@strawberry.type
class RestaurantType:
    id: strawberry.ID
    name: str
    address: str

    @strawberry.field
    async def dishes(self, info: Info) -> list["DishType"]:
        return await info.context["loaders"]["restaurant_dishes"].load(int(self.id))


@strawberry.type
class DishType:
    id: strawberry.ID
    name: str
    price: DecimalScalar

    @strawberry.field
    async def restaurant(self, info: Info) -> RestaurantType | None:
        return await info.context["loaders"]["restaurants"].load(int(self.restaurant_id))


@strawberry.type
class OrderItemType:
    quantity: int
    price: DecimalScalar

    @strawberry.field
    async def amount(self, info: Info) -> DecimalScalar:
        return self.price * self.quantity

    @strawberry.field
    async def dish(self, info: Info) -> DishType | None:
        return await info.context["loaders"]["dishes"].load(int(self.dish_id))


@strawberry.type
class OrderType:
    id: strawberry.ID
    status: OrderStatus
    total: DecimalScalar
    created_at: datetime
    customer_name: str
    delivery_address: str
    cancel_reason: str | None

    @strawberry.field
    async def restaurant(self, info: Info) -> RestaurantType | None:
        return await info.context["loaders"]["restaurants"].load(int(self.restaurant_id))

    @strawberry.field
    async def items(self, info: Info) -> list[OrderItemType]:
        return await info.context["loaders"]["items"].load(int(self.id))


@strawberry.input
class CreateOrderItemInput:
    dish_id: strawberry.ID
    quantity: int


@strawberry.input
class CreateOrderInput:
    restaurant_id: strawberry.ID
    customer_name: str
    delivery_address: str
    items: list[CreateOrderItemInput]


def handle_service_error(error: Exception):
    if isinstance(error, services.NotFound):
        code = "NOT_FOUND"
    elif isinstance(error, services.TransitionNotAllowed):
        code = "TRANSITION_NOT_ALLOWED"
    elif isinstance(error, services.OrderValidationError):
        code = "VALIDATION_ERROR"
    else:
        code = "INTERNAL_ERROR"
        error = Exception("Internal error")
    raise GraphQLError(str(error), extensions={"code": code})


@strawberry.type
class Query:
    @strawberry.field
    async def order(self, info: Info, id: strawberry.ID) -> OrderType:
        order = await db.get_order(info.context["session"], int(id))
        if order is None:
            raise GraphQLError(
                "Заказ не найден",
                extensions={"code": "NOT_FOUND"},
            )
        return order

    @strawberry.field
    async def orders(
        self, info: Info, status: OrderStatus | None = None
    ) -> list[OrderType]:
        return await db.list_orders(
            info.context["session"], status.value if status else None
        )

    @strawberry.field
    async def restaurants(self, info: Info) -> list[RestaurantType]:
        return await db.list_restaurants(info.context["session"])


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def create_order(
        self, info: Info, input: CreateOrderInput
    ) -> OrderType | None:
        try:
            return await services.create_order(
                session=info.context["session"],
                restaurant_id=int(input.restaurant_id),
                customer_name=input.customer_name,
                delivery_address=input.delivery_address,
                items=[
                    {"dish_id": int(item.dish_id), "quantity": item.quantity}
                    for item in input.items
                ],
            )
        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def accept_order(self, info: Info, id: strawberry.ID) -> OrderType | None:
        try:
            return await services.accept(info.context["session"], int(id))
        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def mark_order_ready(self, info: Info, id: strawberry.ID) -> OrderType | None:
        try:
            return await services.mark_ready(info.context["session"], int(id))
        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def mark_order_delivered(
        self, info: Info, id: strawberry.ID
    ) -> OrderType | None:
        try:
            return await services.mark_delivered(info.context["session"], int(id))
        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def cancel_order(
        self, info: Info, id: strawberry.ID, reason: str
    ) -> OrderType | None:
        try:
            return await services.cancel(info.context["session"], int(id), reason)
        except Exception as error:
            handle_service_error(error)


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def order_status_changed(
        self, info: Info, order_id: strawberry.ID
    ) -> OrderType | None:
        session = info.context["session"]
        order = await db.get_order(session, int(order_id))

        if order is None:
            raise GraphQLError(
                "Заказ не найден", extensions={"code": "NOT_FOUND"}
            )

        if order.status in ("DELIVERED", "CANCELLED"):
            yield order
            return

        event_stream = subscribe_order(int(order_id))
        yield order

        try:
            async for event in event_stream:
                order.status = event.status
                yield order
                if event.status in ("DELIVERED", "CANCELLED"):
                    return
        finally:
            await event_stream.aclose()


schema = strawberry.Schema(
    query=Query,
    mutation=Mutation,
    subscription=Subscription,
)
