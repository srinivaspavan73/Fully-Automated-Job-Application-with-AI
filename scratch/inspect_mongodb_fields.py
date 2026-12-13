import asyncio
import json
import sys
from career_agent.browser.manager import BrowserManager
from career_agent.browser.form_inspector import FormInspector

async def inspect():
    target_url = "https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618"
    browser_mgr = BrowserManager(headless=True)
    inspector = FormInspector()
    async with browser_mgr as manager:
        page = await manager.new_page()
        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)
        fields = await inspector.inspect_page(page)
        print(f"Total fields found: {len(fields)}")
        for i, f in enumerate(fields):
            print(f"[{i+1}] ID: {f.field_id} | Name: {f.name} | Label: {f.label_text!r} | Type: {f.control_type} | Req: {f.is_required} | Selector: {f.element_selector}")

if __name__ == "__main__":
    asyncio.run(inspect())
