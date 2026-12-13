import asyncio
import sys
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.browser.manager import BrowserManager

async def main():
    async with BrowserManager(headless=True) as mgr:
        page = await mgr.new_page()
        await page.goto('https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618', wait_until='domcontentloaded')
        await page.wait_for_timeout(2000)

        # 1. Location Selection
        print('--- Location Selection ---')
        loc_input = await page.query_selector('#candidate-location')
        if loc_input:
            await loc_input.click()
            await page.keyboard.type('Hyderabad', delay=100)
            await page.wait_for_timeout(1500)
            # Find any visible dropdown elements
            menu_elements = await page.query_selector_all('[class*="menu"], [class*="option"], [role="option"]')
            print(f'Menu/Option elements found: {len(menu_elements)}')
            for elem in menu_elements[:10]:
                txt = (await elem.inner_text()).strip()
                cls = await elem.get_attribute('class')
                print(f'  Elem: text={repr(txt)}, class={cls}')
                if 'hyderabad' in txt.lower():
                    await elem.click()
                    print('  -> Clicked:', repr(txt))
                    break

        # 2. Sponsorship Selection
        print('\n--- Sponsorship Selection ---')
        spon_input = await page.query_selector('#question_68341132')
        if spon_input:
            await spon_input.click()
            await page.wait_for_timeout(500)
            await page.keyboard.type('No', delay=100)
            await page.wait_for_timeout(1000)
            menu_elements = await page.query_selector_all('[class*="option"], [role="option"]')
            print(f'Sponsorship option elements found: {len(menu_elements)}')
            for elem in menu_elements:
                txt = (await elem.inner_text()).strip()
                print('  Elem:', repr(txt))
                if txt.lower() == 'no':
                    await elem.click()
                    print('  -> Clicked:', repr(txt))
                    break

        # 3. Previous MongoDB Work Selection
        print('\n--- Previous MongoDB Work Selection ---')
        prev_input = await page.query_selector('#question_68341133')
        if prev_input:
            await prev_input.click()
            await page.wait_for_timeout(500)
            await page.keyboard.type('No', delay=100)
            await page.wait_for_timeout(1000)
            menu_elements = await page.query_selector_all('[class*="option"], [role="option"]')
            print(f'Prev work option elements found: {len(menu_elements)}')
            for elem in menu_elements:
                txt = (await elem.inner_text()).strip()
                print('  Elem:', repr(txt))
                if txt.lower() == 'no':
                    await elem.click()
                    print('  -> Clicked:', repr(txt))
                    break

asyncio.run(main())
