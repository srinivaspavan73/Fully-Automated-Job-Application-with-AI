import asyncio
import sys
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.browser.manager import BrowserManager

async def main():
    async with BrowserManager(headless=True) as mgr:
        page = await mgr.new_page()
        await page.goto('https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618', wait_until='domcontentloaded')
        await page.wait_for_timeout(2000)

        gender_input = await page.query_selector("input[id='32288']")
        if gender_input:
            await gender_input.scroll_into_view_if_needed()
            await gender_input.click()
            await page.wait_for_timeout(1000)
            options = await page.query_selector_all("div[id*='option'], div[class*='select__option']")
            print(f"Gender Identity options found: {len(options)}")
            for opt in options:
                print("  Gender option:", repr((await opt.inner_text()).strip()))

asyncio.run(main())
