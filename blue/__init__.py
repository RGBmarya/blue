"""Blue iMessage bot framework public API."""

from .core.bot import Bot
from .core.message import Message
from .core.chat import Chat
from .state.state import State
from .decorators.patterns import command, contains, regex, only_from_me, only_from_user, rate_limit

__all__ = [
    "Bot",
    "Message",
    "Chat",
    "State",
    "command",
    "contains",
    "regex",
    "only_from_me",
    "only_from_user",
    "rate_limit",
]

__version__ = "0.1.0"


