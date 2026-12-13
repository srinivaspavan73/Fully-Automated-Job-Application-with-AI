"""
Browser Context Manager for Playwright Automation.
Provides configured browser instances with stealth options and context isolation.
"""

from typing import Optional, Dict, Any
import logging
from playwright.async_api import async_playwright, Playwright, Browser, BrowserContext, Page

logger = logging.getLogger(__name__)


class BrowserManager:
    """
    Manages Playwright async browser lifecycle, context creation, and page automation settings.
    """

    def __init__(
        self,
        headless: bool = True,
        user_agent: Optional[str] = None,
        viewport: Optional[Dict[str, int]] = None,
    ):
        self.headless = headless
        self.user_agent = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
        )
        self.viewport = viewport or {"width": 1280, "height": 800}
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None

    async def start(self) -> None:
        """Starts Playwright and launches the browser instance."""
        if not self._playwright:
            self._playwright = await async_playwright().start()
        if not self._browser:
            logger.info(f"Launching Chromium browser (headless={self.headless})...")
            self._browser = await self._playwright.chromium.launch(
                headless=self.headless,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                ],
            )

    async def stop(self) -> None:
        """Closes browser and stops Playwright."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        logger.info("Browser manager stopped.")

    async def new_context(self, **kwargs) -> BrowserContext:
        """Creates a new isolated browser context with anti-detection headers."""
        if not self._browser:
            await self.start()
        
        context_args = {
            "user_agent": self.user_agent,
            "viewport": self.viewport,
            "ignore_https_errors": True,
            "bypass_csp": True,
            "java_script_enabled": True,
        }
        context_args.update(kwargs)
        
        context = await self._browser.new_context(**context_args)
        
        # Inject anti-detection init script
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )
        return context

    async def new_page(self) -> Page:
        """Creates a new page in a fresh browser context."""
        context = await self.new_context()
        return await context.new_page()

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.stop()
