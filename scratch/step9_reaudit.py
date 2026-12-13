import asyncio
import json
import sys
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.browser.manager import BrowserManager

async def main():
    async with BrowserManager(headless=True) as mgr:
        page = await mgr.new_page()
        await page.goto('https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618', wait_until='domcontentloaded')
        await page.wait_for_timeout(2000)

        print("=================================================================")
        print("1. INSPECTING LOCATION OPTIONS FOR 'Hyderabad'")
        print("=================================================================")
        loc_input = await page.query_selector("#candidate-location")
        if loc_input:
            await loc_input.scroll_into_view_if_needed()
            await loc_input.click()
            await loc_input.fill("Hyderabad")
            await page.wait_for_timeout(1500)
            options = await page.query_selector_all("div[id*='option'], div[class*='select__option']")
            print(f"Total options returned for 'Hyderabad': {len(options)}")
            location_option_texts = []
            for opt in options:
                txt = (await opt.inner_text()).strip()
                location_option_texts.append(txt)
                print(f"  Option: {repr(txt)}")

        print("\n=================================================================")
        print("2. RE-INSPECTING GENDER IDENTITY & DEMOGRAPHIC SECTION")
        print("=================================================================")
        
        # Gender Identity field #32288 or related
        gender_elem = await page.query_selector("[id='32288'], [id*='32288'], [name*='32288']")
        if gender_elem:
            gender_id = await gender_elem.get_attribute("id")
            gender_name = await gender_elem.get_attribute("name")
            aria_req = await gender_elem.get_attribute("aria-required")
            is_req_attr = await gender_elem.get_attribute("required")
            
            # Find associated label / parent text
            label_elem = await page.query_selector(f"label[for='{gender_id}'], [id='32288-label']")
            if not label_elem:
                label_elem = await page.query_selector("label[for*='32288'], [id*='32288-label']")
            
            label_text = await label_elem.inner_text() if label_elem else "N/A"
            parent_text = await gender_elem.evaluate("el => el.closest('.field, .row, div')?.innerText")
            
            print(f"Gender Identity Field ID  : {gender_id}")
            print(f"Name attribute            : {gender_name}")
            print(f"Label Text                : {repr(label_text)}")
            print(f"aria-required             : {aria_req}")
            print(f"required attribute        : {is_req_attr}")
            print(f"Has Asterisk in Label     : {'*' in label_text}")
            print(f"Parent Container Text     : {repr(parent_text[:150]) if parent_text else 'N/A'}")

            # Inspect Gender Identity Options
            await gender_elem.scroll_into_view_if_needed()
            await gender_elem.click()
            await page.wait_for_timeout(1000)
            g_options = await page.query_selector_all("div[id*='option'], div[class*='select__option']")
            print(f"Gender Options Count      : {len(g_options)}")
            for opt in g_options:
                txt = (await opt.inner_text()).strip()
                print(f"  Gender Option: {repr(txt)}")

        # Demographic Consent Checkbox inspection
        print("\n--- Demographic Consent Checkboxes / EEO Fields ---")
        checkboxes = await page.query_selector_all("input[type='checkbox']")
        print(f"Total Checkboxes Found on Form: {len(checkboxes)}")
        for idx, cb in enumerate(checkboxes):
            cb_id = await cb.get_attribute("id")
            cb_name = await cb.get_attribute("name")
            cb_req = await cb.get_attribute("required")
            cb_aria_req = await cb.get_attribute("aria-required")
            
            # Get label text
            cb_label = ""
            if cb_id:
                lbl = await page.query_selector(f"label[for='{cb_id}']")
                if lbl:
                    cb_label = await lbl.inner_text()
            if not cb_label:
                parent_lbl = await cb.evaluate_handle("el => el.closest('label')")
                if parent_lbl and parent_lbl.as_element():
                    cb_label = await parent_lbl.as_element().inner_text()
            
            print(f"Checkbox #{idx+1}: id={cb_id}, name={cb_name}, required={cb_req}, aria-required={cb_aria_req}")
            print(f"  Label: {repr(cb_label.strip())}")

        print("\n=================================================================")
        print("3. FULL REQUIRED FIELD AUDIT ACROSS ALL FORM CONTROLS")
        print("=================================================================")
        all_inputs = await page.query_selector_all("input:not([type='hidden']), select, textarea")
        print(f"Total Input Elements Found: {len(all_inputs)}")
        
        required_fields_list = []
        for inp in all_inputs:
            tag = await inp.evaluate("el => el.tagName.toLowerCase()")
            inp_id = await inp.get_attribute("id") or ""
            inp_name = await inp.get_attribute("name") or ""
            inp_type = await inp.get_attribute("type") or "text"
            is_req_attr = await inp.get_attribute("required") is not None
            aria_req = await inp.get_attribute("aria-required") == "true"
            
            # Extract associated label
            lbl_text = ""
            if inp_id:
                lbl = await page.query_selector(f"label[for='{inp_id}'], [id='{inp_id}-label']")
                if lbl:
                    lbl_text = await lbl.inner_text()
            if not lbl_text and inp_id:
                # search for container with label
                lbl_text = await inp.evaluate("el => el.closest('.field, .row, div')?.querySelector('label')?.innerText || ''")
            
            has_asterisk = "*" in lbl_text
            is_required = is_req_attr or aria_req or has_asterisk
            
            status_str = "REQUIRED" if is_required else "OPTIONAL"
            print(f"Field: id={inp_id:<25} tag={tag:<6} type={inp_type:<6} status={status_str:<9} label={repr(lbl_text.strip()[:60])}")
            if is_required:
                required_fields_list.append((inp_id, lbl_text.strip()))

        print(f"\nTotal Required Fields Detected: {len(required_fields_list)}")

asyncio.run(main())
