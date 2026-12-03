"""Finding the visitor's real IP address behind hosting proxies.

On Render the X-Forwarded-For list looks like this (checked on the live server):

    <visitor>, <Cloudflare address>, <Render internal address>
    202.176.124.48, 104.23.160.253, 10.194.69.114

Each proxy APPENDS the address it saw, so anything at the START of the list was
written by the visitor and can be faked. We therefore read from the RIGHT:

  1. drop trailing internal addresses (10.x, 192.168.x, 100.64.x ...), because
     how many of those Render adds can change;
  2. skip TRUSTED_PUBLIC_PROXIES public proxy addresses (1 = Cloudflare);
  3. the next entry is the visitor.

Set TRUSTED_PUBLIC_PROXIES=0 if no CDN sits in front. Verify with /whoami.
"""
import ipaddress
import os

from fastapi import Request


def _is_internal(value: str) -> bool:
    try:
        return not ipaddress.ip_address(value).is_global
    except ValueError:
        return False          # not an IP at all: stop stripping and keep it


def client_ip(request: Request) -> str:
    skip = int(os.getenv("TRUSTED_PUBLIC_PROXIES", "1"))
    forwarded = request.headers.get("x-forwarded-for", "")
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    while parts and _is_internal(parts[-1]):
        parts.pop()
    if len(parts) > skip:
        return parts[-(skip + 1)][:45]
    return request.client.host if request.client else "unknown"
