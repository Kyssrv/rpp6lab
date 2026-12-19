import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.db import (
    SessionLocal,
    Restaurant,
    Dish,
    Order,
    OrderItem,
    init_db,
)


async def seed():
    await init_db()

    async with SessionLocal() as session:
        # Проверяем, есть ли уже данные в базе.
        existing = await session.scalar(
            select(Restaurant.id).limit(1)
        )

        if existing is not None:
            print("База данных уже содержит данные.")
            return

        restaurants_data = [
            ("Итальянский дворик", "ул. Ленина, 10"),
            ("Суши Мастер", "ул. Мира, 25"),
            ("Бургер Хаус", "пр. Победы, 15"),
            ("Вкус Востока", "ул. Советская, 8"),
            ("Домашняя кухня", "ул. Центральная, 42"),
        ]

        restaurants = [
            Restaurant(name=name, address=address)
            for name, address in restaurants_data
        ]

        session.add_all(restaurants)
        await session.flush()

        dishes = []

        for restaurant in restaurants:
            for number in range(1, 11):
                dishes.append(
                    Dish(
                        restaurant_id=restaurant.id,
                        name=f"Блюдо {number} — {restaurant.name}",
                        price=Decimal(150 + number * 25),
                    )
                )

        session.add_all(dishes)
        await session.flush()

        statuses = [
            "CREATED",
            "ACCEPTED",
            "READY",
            "DELIVERED",
            "CANCELLED",
        ]

        for number in range(100):
            restaurant = restaurants[number % 5]

            restaurant_dishes = [
                dish for dish in dishes
                if dish.restaurant_id == restaurant.id
            ]

            selected_dish = restaurant_dishes[number % 10]
            quantity = number % 3 + 1
            status = statuses[number % 5]

            order = Order(
                restaurant_id=restaurant.id,
                customer_name=f"Клиент {number + 1}",
                delivery_address=f"ул. Тестовая, дом {number + 1}",
                status=status,
                cancel_reason=(
                    "Клиент отказался от заказа"
                    if status == "CANCELLED"
                    else None
                ),
                total=selected_dish.price * quantity,
                created_at=(
                    datetime.now(timezone.utc)
                    - timedelta(minutes=number)
                ),
            )

            session.add(order)
            await session.flush()

            session.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=selected_dish.id,
                    quantity=quantity,
                    price=selected_dish.price,
                )
            )

        await session.commit()

        print("База данных успешно заполнена!")
        print("Ресторанов: 5")
        print("Блюд: 50")
        print("Заказов: 100")


if __name__ == "__main__":
    asyncio.run(seed())