import asyncio
import logging
import os
from aiogram import Bot, Dispatcher

from config import BOT_TOKEN
from database import init_db
from fsm_storage import DatabaseStorage
from handlers import admin, user
from scheduler import run_scheduler


async def start_health_server() -> asyncio.AbstractServer | None:
    port_str = os.getenv("PORT")
    if not port_str:
        return None

    async def handle_client(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            await reader.read(1024)
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nOK"
            )
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle_client, "0.0.0.0", int(port_str))
    logging.info("Health server listening on port %s", port_str)
    return server


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        raise ValueError("សូមដាក់ BOT_TOKEN ពិតប្រាកដនៅក្នុង file .env ឬ Environment Variables")

    await init_db()

    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher(storage=DatabaseStorage())
    dp.include_router(admin.router)
    dp.include_router(user.router)

    health_server = await start_health_server()
    scheduler_task = asyncio.create_task(run_scheduler(bot))
    try:
        await bot.delete_webhook(drop_pending_updates=False)
        logging.info("Bot is starting...")
        await dp.start_polling(
            bot, allowed_updates=["message", "callback_query", "chat_member"]
        )
    finally:
        scheduler_task.cancel()
        await asyncio.gather(scheduler_task, return_exceptions=True)
        if health_server is not None:
            health_server.close()
            await health_server.wait_closed()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
