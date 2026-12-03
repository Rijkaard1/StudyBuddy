"""Finding the visitor's real IP address behind a hosting proxy.

Render's proxy APPENDS the address it saw to the end of the X-Forwarded-For
list. Anything earlier in the list was written by the visitor and can be
faked, so we count from the RIGHT, never from the left.

CLIENT_IP_HOPS_FROM_RIGHT says how many entries from the right is the real
visitor (1 = the last entry, which is right when exactly one proxy adds an
address). Check it with the /whoami page after deploying.
"""
import os

from fastapi import Request


def client_ip(request: Request) -> str:
    hops = int(os.getenv("CLIENT_IP_HOPS_FROM_RIGHT", "1"))
    forwarded = request.headers.get("x-forwarded-for", "")
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    if hops >= 1 and len(parts) >= hops:
        return parts[-hops][:45]
    return request.client.host if request.client else "unknown"
