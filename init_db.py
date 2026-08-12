# init_db.py
import asyncio
from db import engine, Base
from models import User

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    print("Database initialized.")

if __name__ == "__main__":
    asyncio.run(init_db())
