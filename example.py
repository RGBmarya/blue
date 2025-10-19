import os
from dotenv import load_dotenv
from blue import Bot, command

# Load environment variables from .env (searches current dir and parents)
load_dotenv()

# Read host/port from environment (with sensible defaults)
BOT_PORT = int(os.getenv("BOT_PORT", "8000"))
BOT_HOST = os.getenv("BOT_HOST", "127.0.0.1")

bot = Bot("My Bot", port=BOT_PORT, debug=True)

@bot.on_message
@command("!ping")
def ping(message):
    return "Pong! 🏓"

if __name__ == "__main__":
    bot.run(host=BOT_HOST)