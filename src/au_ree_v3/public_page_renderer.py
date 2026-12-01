"""Render a public source in a browser with no outgoing browser requests."""

from importlib.metadata import version
from urllib.parse import urldefrag

from .sources import is_access_restricted, public_access_restriction


def has_static_content(body, url, selector):
    """Check a declared CSS readiness marker in the original public HTML."""
    try:
        from scrapling import Selector
    except ImportError as error:
        raise ValueError("Install the source-discovery extra for conditional rendering") from error
    return bool(Selector(body, url=url, adaptive=False).css(selector))


def _expand_public_list(page, policy, timeout, restricted):
    button = page.locator(policy["button_selector"]).and_(page.locator('button[type="button"]'))
    for _ in range(policy["max_clicks"]):
        if restricted or public_access_restriction(page.content().encode()) or button.count() != 1:
            break
        if not button.is_visible() or not button.is_enabled():
            break
        button.click(timeout=timeout * 1000)


def render_public_page(entry, response, get_asset, timeout, max_bytes, *, executable=None):
    """Replay the document and declared public resources into an isolated Chromium context."""
    try:
        from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright
    except ImportError as error:
        raise ValueError("Install the public-browser extra to render public source pages") from error

    restricted = []

    def supply(route):
        request = route.request
        url, _fragment = urldefrag(request.url)
        if request.method != "GET" or (request.is_navigation_request() and url != response.final_url):
            route.abort()
            return
        resource = response if url == response.final_url else get_asset(url)
        if resource is None:
            route.abort()
            return
        if is_access_restricted(resource):
            restricted.append(resource.status)
        if resource.status == "FETCHED" and resource.payload is not None:
            route.fulfill(status=200, content_type=resource.response_mime, body=resource.payload)
        else:
            route.abort()

    with sync_playwright() as automation:
        browser = automation.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context(accept_downloads=False, service_workers="block", offline=True)
            context.route("**/*", supply)
            context.route_web_socket("**/*", lambda route: route.close())
            page = context.new_page()
            engine = {"chromium": browser.version, "playwright": version("playwright")}
            try:
                page.goto(entry["url"], wait_until="domcontentloaded", timeout=timeout * 1000)
                if entry.get("load_more"):
                    _expand_public_list(page, entry["load_more"], timeout, restricted)
                # Keep a single readiness contract for each page. A timeout is a recorded gap.
                page.locator(entry["ready_selector"]).first.wait_for(state="attached", timeout=timeout * 1000)
            except BrowserTimeout:
                result = page.content().encode()
                blocked = (restricted or [public_access_restriction(result)])[0]
                return blocked or "RENDER_TIMEOUT", None, engine
            rendered = page.content().encode()
        finally:
            browser.close()

    blocked = (restricted or [public_access_restriction(rendered)])[0]
    if blocked:
        return blocked, None, engine
    if len(rendered) > max_bytes:
        return "RESPONSE_TOO_LARGE", None, engine
    return "RENDERED", rendered, engine
