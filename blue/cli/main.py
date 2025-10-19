#!/usr/bin/env python3
"""CLI for the Blue iMessage Bot Framework."""

import argparse
import sys
from pathlib import Path
from typing import Optional


def create_bot_template(name: str, directory: Optional[str] = None) -> None:
    """Create a new bot template."""
    if directory:
        bot_dir = Path(directory) / name
    else:
        bot_dir = Path(name)

    bot_dir.mkdir(parents=True, exist_ok=True)

    # Create main.py
    main_py = bot_dir / "main.py"
    main_py.write_text(
        f'''"""
{name} - An iMessage bot built with Blue.
"""

from blue import Bot

# Create your bot
bot = Bot("{name}")

@bot.on_message
def hello_handler(message):
    """Handle hello messages."""
    if message.text.lower().startswith("!hello"):
        return f"Hello {{message.sender}}! 👋"

if __name__ == "__main__":
    bot.run()
'''
    )

    # Create config.py
    config_py = bot_dir / "config.py"
    config_py.write_text(
        '''"""Configuration for the bot."""

import os
from typing import Optional

# BlueBubbles Configuration
BLUEBUBBLES_SERVER_URL: str = os.getenv("BLUEBUBBLES_SERVER_URL", "http://localhost:1234")
BLUEBUBBLES_PASSWORD: Optional[str] = os.getenv("BLUEBUBBLES_PASSWORD")

# Bot Configuration
BOT_PORT: int = int(os.getenv("BOT_PORT", "8000"))
BOT_HOST: str = os.getenv("BOT_HOST", "0.0.0.0")
'''
    )

    # Create .env.example
    env_example = bot_dir / ".env.example"
    env_example.write_text(
        '''# BlueBubbles Configuration
BLUEBUBBLES_SERVER_URL=http://localhost:1234
BLUEBUBBLES_PASSWORD=your_password_here

# Bot Configuration
BOT_PORT=8000
BOT_HOST=0.0.0.0
'''
    )

    # Create README.md
    readme_md = bot_dir / "README.md"
    readme_md.write_text(
        f'''# {name}

An iMessage bot built with the Blue framework.

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Copy the environment file and configure:
   ```bash
   cp .env.example .env
   # Edit .env with your BlueBubbles configuration
   ```

3. Run the bot:
   ```bash
   python main.py
   ```
'''
    )

    print(f"✅ Created bot template '{name}' in {bot_dir}")
    print("📁 Next steps:")
    print(f"   cd {bot_dir}")
    print("   cp .env.example .env")
    print("   # Edit .env with your configuration")
    print("   python main.py")


def main() -> None:
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(description="Blue Framework CLI", prog="blue")

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Create command
    create_parser = subparsers.add_parser("create", help="Create a new bot")
    create_parser.add_argument("name", help="Name of the bot")
    create_parser.add_argument("--directory", "-d", help="Directory to create the bot in (default: current directory)")

    # Version command
    subparsers.add_parser("version", help="Show version")

    args = parser.parse_args()

    if args.command == "create":
        create_bot_template(args.name, args.directory)
    elif args.command == "version":
        from .. import __version__

        print(f"blue v{__version__}")
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()


