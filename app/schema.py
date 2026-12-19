
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from enum import Enum

import strawberry
from graphql import GraphQLError
from sqlalchemy import select
from strawberry.dataloader import DataLoader
from strawberry.types import Info

from app import db, services
from app.events import event_bus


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
        result = await session.execute(
            select(db.Dish)
            .where(
                db.Dish.restaurant_id.in_(
                    [int(value) for value in restaurant_ids]
                )
            )
            .order_by(db.Dish.id)
        )

        grouped = {int(value): [] for value in restaurant_ids}

        for dish in result.scalars().all():
            grouped[dish.restaurant_id].append(dish)

        return [
            grouped.get(int(restaurant_id), [])
            for restaurant_id in restaurant_ids
        ]

    return {
        "restaurants": DataLoader(load_fn=load_restaurants),
        "dishes": DataLoader(load_fn=load_dishes),
        "items": DataLoader(load_fn=load_items),
        "restaurant_dishes": DataLoader(
            load_fn=load_restaurant_dishes
        ),
    }


@strawberry.type
class RestaurantType:
    id: strawberry.ID
    name: str
    address: str

    @strawberry.field
    async def dishes(self, info: Info) -> list["DishType"]:
        dishes = await info.context["loaders"][
            "restaurant_dishes"
        ].load(int(self.id))

        return [dish_to_type(dish) for dish in dishes]


@strawberry.type
class DishType:
    id: strawberry.ID
    name: str
    price: DecimalScalar
    restaurant_id: strawberry.Private[int]

    @strawberry.field
    async def restaurant(self, info: Info) -> RestaurantType | None:
        restaurant = await info.context["loaders"][
            "restaurants"
        ].load(self.restaurant_id)

        return restaurant_to_type(restaurant)


@strawberry.type
class OrderItemType:
    quantity: int
    price: DecimalScalar
    dish_id: strawberry.Private[int]

    @strawberry.field
    def amount(self) -> DecimalScalar:
        return self.price * self.quantity

    @strawberry.field
    async def dish(self, info: Info) -> DishType | None:
        dish = await info.context["loaders"][
            "dishes"
        ].load(self.dish_id)

        return dish_to_type(dish)


@strawberry.type
class OrderType:
    id: strawberry.ID
    status: OrderStatus
    total: DecimalScalar
    created_at: datetime
    customer_name: str
    delivery_address: str
    cancel_reason: str | None
    restaurant_id: strawberry.Private[int]

    @strawberry.field
    async def restaurant(self, info: Info) -> RestaurantType | None:
        restaurant = await info.context["loaders"][
            "restaurants"
        ].load(self.restaurant_id)

        return restaurant_to_type(restaurant)

    @strawberry.field
    async def items(self, info: Info) -> list[OrderItemType]:
        items = await info.context["loaders"][
            "items"
        ].load(int(self.id))

        return [item_to_type(item) for item in items]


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


def restaurant_to_type(restaurant):
    if restaurant is None:
        return None

    return RestaurantType(
        id=strawberry.ID(str(restaurant.id)),
        name=restaurant.name,
        address=restaurant.address,
    )


def dish_to_type(dish):
    if dish is None:
        return None

    return DishType(
        id=strawberry.ID(str(dish.id)),
        name=dish.name,
        price=dish.price,
        restaurant_id=dish.restaurant_id,
    )


def item_to_type(item):
    return OrderItemType(
        quantity=item.quantity,
        price=item.price,
        dish_id=item.dish_id,
    )


def order_to_type(order):
    if order is None:
        return None

    return OrderType(
        id=strawberry.ID(str(order.id)),
        status=OrderStatus(order.status),
        total=order.total,
        created_at=order.created_at,
        customer_name=order.customer_name,
        delivery_address=order.delivery_address,
        cancel_reason=order.cancel_reason,
        restaurant_id=order.restaurant_id,
    )


def handle_service_error(error: Exception):
    if isinstance(error, services.NotFound):
        code = "NOT_FOUND"
    elif isinstance(error, services.TransitionNotAllowed):
        code = "TRANSITION_NOT_ALLOWED"
    elif isinstance(error, services.OrderValidationError):
        code = "VALIDATION_ERROR"
    else:
        code = "INTERNAL_ERROR"
        error = Exception("Внутренняя ошибка сервера")

    raise GraphQLError(
        str(error),
        extensions={"code": code},
    )


@strawberry.type
class Query:

    @strawberry.field
    async def order(self, info: Info, id: strawberry.ID) -> OrderType:
        order = await db.get_order(
            info.context["session"],
            int(id),
        )

        if order is None:
            raise GraphQLError(
                "Заказ не найден",
                extensions={"code": "NOT_FOUND"},
            )

        return order_to_type(order)

    @strawberry.field
    async def orders(
        self,
        info: Info,
        status: OrderStatus | None = None,
    ) -> list[OrderType]:
        orders = await db.list_orders(
            info.context["session"],
            status.value if status else None,
        )

        return [order_to_type(order) for order in orders]

    @strawberry.field
    async def restaurants(
        self,
        info: Info,
    ) -> list[RestaurantType]:
        restaurants = await db.list_restaurants(
            info.context["session"]
        )

        return [
            restaurant_to_type(restaurant)
            for restaurant in restaurants
        ]


@strawberry.type
class Mutation:

    @strawberry.mutation
    async def create_order(
        self,
        info: Info,
        input: CreateOrderInput,
    ) -> OrderType:
        try:
            order = await services.create_order(
                session=info.context["session"],
                restaurant_id=int(input.restaurant_id),
                customer_name=input.customer_name,
                delivery_address=input.delivery_address,
                items=[
                    {
                        "dish_id": int(item.dish_id),
                        "quantity": item.quantity,
                    }
                    for item in input.items
                ],
            )

            return order_to_type(order)

        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def accept_order(
        self,
        info: Info,
        id: strawberry.ID,
    ) -> OrderType:
        try:
            order = await services.accept(
                info.context["session"],
                int(id),
            )
            return order_to_type(order)

        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def mark_order_ready(
        self,
        info: Info,
        id: strawberry.ID,
    ) -> OrderType:
        try:
            order = await services.mark_ready(
                info.context["session"],
                int(id),
            )
            return order_to_type(order)

        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def mark_order_delivered(
        self,
        info: Info,
        id: strawberry.ID,
    ) -> OrderType:
        try:
            order = await services.mark_delivered(
                info.context["session"],
                int(id),
            )
            return order_to_type(order)

        except Exception as error:
            handle_service_error(error)

    @strawberry.mutation
    async def cancel_order(
        self,
        info: Info,
        id: strawberry.ID,
        reason: str,
    ) -> OrderType:
        try:
            order = await services.cancel(
                info.context["session"],
                int(id),
                reason,
            )
            return order_to_type(order)

        except Exception as error:
            handle_service_error(error)


@strawberry.type
class Subscription:

    @strawberry.subscription
    async def order_status_changed(
        self,
        info: Info,
        order_id: strawberry.ID,
    ) -> OrderType:
        order_id_int = int(order_id)
        queue = event_bus.register(order_id_int)

        try:
            order = await db.get_order(
                info.context["session"],
                order_id_int,
            )

            if order is None:
                raise GraphQLError(
                    "Заказ не найден",
                    extensions={"code": "NOT_FOUND"},
                )

            current_order = order_to_type(order)

            yield current_order

            if order.status in ("DELIVERED", "CANCELLED"):
                return

            while True:
                event = await queue.get()

                current_order = replace(
                    current_order,
                    status=OrderStatus(event.status),
                )

                yield current_order

                if event.status in ("DELIVERED", "CANCELLED"):
                    return

        finally:
            event_bus.unregister(order_id_int, queue)


schema = strawberry.Schema(
    query=Query,
    mutation=Mutation,
    subscription=Subscription,
)
