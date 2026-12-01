"""Anonymous transports for the ASX recent catalogue and public PDF downloads."""

from asyncio import Runner
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import version

from .scrapling_http import fetch_scrapling_async
from .sources import HttpResult, is_public_https_url, public_access_restriction


async def _read_response(response, at, limit):
    mime = response.headers.get("content-type", "").partition(";")[0].strip().lower() or None
    args = str(response.url), at, response.status_code, mime
    metadata = {key: response.headers[key][:128] for key in ("retry-after", "content-length", "content-encoding")
                if key in response.headers}
    if 300 <= response.status_code < 400:
        return HttpResult("SOURCE_POLICY_RESTRICTED", *args, headers=metadata)
    if response.status_code != 200:
        return HttpResult(f"HTTP_{response.status_code}", *args, headers=metadata)
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        return HttpResult("UNSUPPORTED_CONTENT_ENCODING", *args, headers=metadata)
    if "content-range" in response.headers:
        return HttpResult("INCOMPLETE_RESPONSE", *args, headers=metadata)
    if length := response.headers.get("content-length"):
        if not length.isascii() or not length.isdecimal() or int(length) > limit:
            return HttpResult("RESPONSE_TOO_LARGE", *args, headers=metadata)
    payload = bytearray()
    async for chunk in response.aiter_raw():
        if len(payload) + len(chunk) > limit:
            return HttpResult("RESPONSE_TOO_LARGE", *args, headers=metadata)
        payload.extend(chunk)
    if length and len(payload) != int(length):
        return HttpResult("INCOMPLETE_RESPONSE", *args, headers=metadata)
    body = bytes(payload)
    if reason := public_access_restriction(body):
        return HttpResult(reason, *args, headers=metadata)
    return HttpResult("FETCHED", *args, body, headers=metadata)


async def _fetch_pdf(client, httpx, url, method, timeout, max_bytes, *, allow_redirects=False):
    if method != "GET" or allow_redirects or not 0 < max_bytes or not 0 < timeout:
        raise ValueError("ASX PDF transport requires a bounded GET without redirects")
    at = datetime.now(timezone.utc).isoformat()
    if not is_public_https_url(url):
        return HttpResult("SOURCE_POLICY_RESTRICTED", url, at)
    client.cookies.clear()
    try:
        async with client.stream("GET", url, timeout=timeout) as response:
            return await _read_response(response, at, max_bytes)
    except httpx.TimeoutException:
        return HttpResult("TIMEOUT", url, at)
    except httpx.RequestError:
        return HttpResult("NETWORK_ERROR", url, at)


@contextmanager
def public_announcement_transports():
    """Keep one event loop and one anonymous PDF client for the batch."""
    try:
        import httpx
    except ImportError as error:
        raise ValueError("Install the asx-download and scrapling-http extras for live JORC collection") from error
    with Runner() as runner:
        client = httpx.AsyncClient(follow_redirects=False, headers={
            "User-Agent": "AU_REE_V3/1.0 (public research source verification)",
            "Accept-Encoding": "identity",
        })

        def index(*args, **kwargs):
            return runner.run(fetch_scrapling_async(*args, **kwargs))

        def pdf(*args, **kwargs):
            if args[0].endswith("/robots.txt"):
                return index(*args, **kwargs)
            return runner.run(_fetch_pdf(client, httpx, *args, **kwargs))

        try:
            yield index, pdf, {"index": f"Scrapling AsyncFetcher {version('scrapling')}",
                               "pdf": f"httpx AsyncClient {version('httpx')}"}
        finally:
            runner.run(client.aclose())
