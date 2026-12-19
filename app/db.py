import os
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
   DateTime,
   ForeignKey,
   Integer,
   Numeric,
   String,
   select,
)
from sqlalchemy.ext.asyncio import (
   AsyncSession,
   async_sessionmaker,
   create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


# Подключение к PostgreSQL
DATABASE_URL = os.getenv(
   "DATABASE_URL",
   "postgresql+asyncpg://postgres:postgres@localhost:5432/food_delivery",
)

engine = create_async_engine(
   DATABASE_URL,
   echo=True,
)

SessionLocal = async_sessionmaker(
   bind=engine,
   class_=AsyncSession,
   expire_on_commit=False,
)


# Базовый класс моделей
class Base(DeclarativeBase):
   pass


# Таблица ресторанов
class Restaurant(Base):
   __tablename__ = "restaurants"

   id: Mapped[int] = mapped_column(
       Integer,
       primary_key=True,
       autoincrement=True,
   )
   name: Mapped[str] = mapped_column(
       String(200),
       nullable=False,
   )
   address: Mapped[str] = mapped_column(
       String(300),
       nullable=False,
   )


# Таблица блюд
class Dish(Base):
   __tablename__ = "dishes"

   id: Mapped[int] = mapped_column(
       Integer,
       primary_key=True,
       autoincrement=True,
   )
   restaurant_id: Mapped[int] = mapped_column(
       ForeignKey("restaurants.id"),
       nullable=False,
   )
   name: Mapped[str] = mapped_column(
       String(200),
       nullable=False,
   )
   price: Mapped[Decimal] = mapped_column(
       Numeric(10, 2),
       nullable=False,
   )


# Таблица заказов
class Order(Base):
   __tablename__ = "orders"

   id: Mapped[int] = mapped_column(
       Integer,
       primary_key=True,
       autoincrement=True,
   )
   restaurant_id: Mapped[int] = mapped_column(
       ForeignKey("restaurants.id"),
       nullable=False,
   )
   customer_name: Mapped[str] = mapped_column(
       String(200),
       nullable=False,
   )
   delivery_address: Mapped[str] = mapped_column(
       String(300),
       nullable=False,
   )
   status: Mapped[str] = mapped_column(
       String(20),
       nullable=False,
   )
   cancel_reason: Mapped[str | None] = mapped_column(
       String(200),
       nullable=True,
   )
   total: Mapped[Decimal] = mapped_column(
       Numeric(10, 2),
       nullable=False,
   )
   created_at: Mapped[datetime] = mapped_column(
       DateTime(timezone=True),
       default=lambda: datetime.now(timezone.utc),
       nullable=False,
   )


# Таблица позиций заказа
class OrderItem(Base):
   __tablename__ = "order_items"

   id: Mapped[int] = mapped_column(
       Integer,
       primary_key=True,
       autoincrement=True,
   )
   order_id: Mapped[int] = mapped_column(
       ForeignKey("orders.id"),
       nullable=False,
   )
   dish_id: Mapped[int] = mapped_column(
       ForeignKey("dishes.id"),
       nullable=False,
   )
   quantity: Mapped[int] = mapped_column(
       Integer,
       nullable=False,
   )
   price: Mapped[Decimal] = mapped_column(
       Numeric(10, 2),
       nullable=False,
   )


# Создание таблиц
async def init_db():
   async with engine.begin() as connection:
       await connection.run_sync(Base.metadata.create_all)


# Получение сессии базы данных
async def get_session():
   async with SessionLocal() as session:
       yield session


# Получение одного ресторана
async def get_restaurant(
   session: AsyncSession,
   restaurant_id: int,
):
   return await session.get(Restaurant, restaurant_id)


# Получение одного блюда
async def get_dish(
   session: AsyncSession,
   dish_id: int,
):
   return await session.get(Dish, dish_id)


# Получение одного заказа
async def get_order(
   session: AsyncSession,
   order_id: int,
):
   return await session.get(Order, order_id)


# Получение позиций одного заказа
async def get_items(
   session: AsyncSession,
   order_id: int,
):
   result = await session.execute(
       select(OrderItem).where(
           OrderItem.order_id == order_id
       )
   )
   return list(result.scalars().all())


# Получение всех блюд ресторана одним SQL-запросом
async def list_dishes(
   session: AsyncSession,
   restaurant_id: int,
):
   result = await session.execute(
       select(Dish).where(
           Dish.restaurant_id == restaurant_id
       ).order_by(Dish.id)
   )
   return list(result.scalars().all())


# Получение всех ресторанов
async def list_restaurants(session: AsyncSession):
   result = await session.execute(
       select(Restaurant).order_by(Restaurant.id)
   )
   return list(result.scalars().all())


# Пакетное получение ресторанов по списку ID
async def get_restaurants(
   session: AsyncSession,
   ids: list[int],
):
   if not ids:
       return {}

   result = await session.execute(
       select(Restaurant).where(
           Restaurant.id.in_(ids)
       )
   )

   objects = result.scalars().all()
   return {obj.id: obj for obj in objects}


# Пакетное получение блюд по списку ID
async def get_dishes(
   session: AsyncSession,
   ids: list[int],
):
   if not ids:
       return {}

   result = await session.execute(
       select(Dish).where(
           Dish.id.in_(ids)
       )
   )

   objects = result.scalars().all()
   return {obj.id: obj for obj in objects}


# Пакетное получение позиций по списку ID заказов
async def get_items_by_orders(
   session: AsyncSession,
   order_ids: list[int],
):
   if not order_ids:
       return {}

   result = await session.execute(
       select(OrderItem)
       .where(OrderItem.order_id.in_(order_ids))
       .order_by(OrderItem.id)
   )

   grouped = {order_id: [] for order_id in order_ids}

   for item in result.scalars().all():
       grouped[item.order_id].append(item)

   return grouped


# Получение заказов с фильтрацией по статусу
# Сортировка: от новых к старым
async def list_orders(
   session: AsyncSession,
   status: str | None = None,
):
   query = select(Order)

   if status is not None:
       query = query.where(Order.status == status)

   query = query.order_by(Order.created_at.desc())

   result = await session.execute(query)
   return list(result.scalars().all())