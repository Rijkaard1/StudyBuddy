"""Server-side text moderation.

This is a simple banned-word filter. It runs on the server so it can't be
bypassed from the browser. For production, pair it with a real moderation API.
"""

BANNED_WORDS = [
    "fuck", "shit", "bitch", "asshole", "bastard", "slut", "whore",
    "nigger", "faggot", "retard",
]


def violates(text: str) -> bool:
    lower = text.lower()
    return any(word in lower for word in BANNED_WORDS)
