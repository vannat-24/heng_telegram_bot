import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
BOT_USERNAME: str = os.getenv("BOT_USERNAME", "sok_heng_bot").strip().lstrip("@")
CHANNEL_ID: int = int(os.getenv("CHANNEL_ID", "0"))
ADMIN_IDS: list[int] = [
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().lstrip("-").isdigit()
]
DB_PATH: str = os.getenv("DB_PATH", "story_bot.db").strip()
DATABASE_URL: str = os.getenv("DATABASE_URL", "").strip()

WEBHOOK_SECRET: str = os.getenv("WEBHOOK_SECRET", "").strip()
CRON_SECRET: str = os.getenv("CRON_SECRET", "").strip()
WEBAPP_URL: str = os.getenv("WEBAPP_URL", "https://heng-telegram-bot.vercel.app").strip()

ADMIN_CONTACT: str = os.getenv("ADMIN_CONTACT", "@admin").strip()
ACLEDA_INFO: str = os.getenv("ACLEDA_INFO", "").strip()
ACLEDA_LINK: str = os.getenv("ACLEDA_LINK", "").strip()
ABA_INFO: str = os.getenv("ABA_INFO", "").strip()
WING_INFO: str = os.getenv("WING_INFO", "").strip()

PLANS: dict[str, dict[str, int | float | str]] = {
    "1m": {"label": "១ ខែ (30 ថ្ងៃ)", "days": 30, "price": 1.25},
    "3m": {"label": "៣ ខែ (90 ថ្ងៃ)", "days": 90, "price": 3},
    "1y": {"label": "១ ឆ្នាំ (365 ថ្ងៃ)", "days": 365, "price": 10},
}
