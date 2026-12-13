import asyncio
import sys
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.browser.manager import BrowserManager

async def main():
    async with BrowserManager(headless=True) as mgr:
        page = await mgr.new_page()
        await page.goto('https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618', wait_until='domcontentloaded')
        await page.wait_for_timeout(2000)

        print('--- Location Selection Test ---')
        # Target location container or input directly
        loc_input = await page.query_selector('#candidate-location')
        if loc_input:
            await loc_input.scroll_into_view_if_needed()
            await loc_input.click()
            await loc_input.fill('Hyderabad')
            await page.wait_for_timeout(1000)
            # Find React-Select options menu specifically
            options = await page.query_selector_all('div[id*="option"], div[class*="select__option"]')
            print(f'Location options found: {len(options)}')
            for opt in options:
                txt = (await opt.inner_text()).strip()
                print('  Option:', repr(txt))
                if 'hyderabad' in txt.lower():
                    await opt.click()
                    print('  -> CLICKED LOCATION OPTION:', repr(txt))
                    break

asyncio.run(main())
