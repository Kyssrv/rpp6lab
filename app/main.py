from contextlib import asynccontextmanager

from fastapi import FastAPI
from strawberry.fastapi import GraphQLRouter

from app.db import SessionLocal, init_db
from app.schema import schema, create_loaders


@asynccontextmanager
async def lifespan(app: FastAPI):
   await init_db()
   yield


async def get_context():
   async with SessionLocal() as session:
       loaders = create_loaders(session)

       yield {
           "session": session,
           "loaders": loaders,
       }


graphql_router = GraphQLRouter(
   schema,
   context_getter=get_context,
   graphql_ide="graphiql",
)


app = FastAPI(
   title="Food Delivery GraphQL API",
   description="Сервис заказов еды из ресторанов",
   version="1.0.0",
   lifespan=lifespan,
)

app.include_router(
   graphql_router,
   prefix="/graphql",
)


@app.get("/")
async def root():
   return {
       "message": "Food Delivery GraphQL API is running",
       "graphql": "/graphql",
   }


@app.get("/health")
async def health():
   return {"status": "ok"}