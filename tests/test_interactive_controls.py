import pytest
import os
import asyncio
from playwright.async_api import async_playwright
from career_agent.browser.form_executor import FormExecutor
from career_agent.browser.form_inspector import FormInspector, ControlType
from career_agent.services.form_mapper import FormMapper, MappedField, AutomationMode, FieldInteractionState


@pytest.mark.asyncio
async def test_native_select():
    html_content = """
    <html>
      <body>
        <form>
          <label for="country">Country</label>
          <select id="country" name="country">
            <option value="">Select country...</option>
            <option value="IN">India</option>
            <option value="US">United States</option>
          </select>
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="country",
            element_selector="#country",
            label_text="Country",
            control_type=ControlType.NATIVE_SELECT,
            candidate_attribute="country",
            value_to_fill="India",
            risk_class="LOW",
            confidence_score=0.95,
            automation_mode=AutomationMode.AUTO_FILL,
            interaction_state=FieldInteractionState.NOT_ATTEMPTED
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_select")

        assert "country" in res["verified_fields"]
        assert field.interaction_state == FieldInteractionState.VERIFIED
        await browser.close()


@pytest.mark.asyncio
async def test_radio_group():
    html_content = """
    <html>
      <body>
        <form>
          <label><input type="radio" id="auth_yes" name="auth" value="Yes"> Yes</label>
          <label><input type="radio" id="auth_no" name="auth" value="No"> No</label>
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="auth_yes",
            element_selector="#auth_yes",
            label_text="Work Authorized",
            control_type=ControlType.RADIO_GROUP,
            candidate_attribute="work_auth",
            value_to_fill="Yes",
            risk_class="LOW",
            confidence_score=0.95,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_radio")

        assert "auth_yes" in res["verified_fields"]
        assert field.interaction_state == FieldInteractionState.VERIFIED
        await browser.close()


@pytest.mark.asyncio
async def test_checkbox_multi_select():
    html_content = """
    <html>
      <body>
        <form>
          <label><input type="checkbox" id="lang_en" name="lang" value="en"> English</label>
          <label><input type="checkbox" id="lang_te" name="lang" value="te"> Telugu</label>
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        fields = [
            MappedField(
                field_id="lang_en",
                element_selector="#lang_en",
                label_text="English",
                control_type=ControlType.CHECKBOX_GROUP,
                candidate_attribute="lang_en",
                value_to_fill="Yes",
                risk_class="LOW",
                confidence_score=0.95,
                automation_mode=AutomationMode.AUTO_FILL
            ),
            MappedField(
                field_id="lang_te",
                element_selector="#lang_te",
                label_text="Telugu",
                control_type=ControlType.CHECKBOX_GROUP,
                candidate_attribute="lang_te",
                value_to_fill="Yes",
                risk_class="LOW",
                confidence_score=0.95,
                automation_mode=AutomationMode.AUTO_FILL
            )
        ]

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, fields, "test_checkbox")

        assert "lang_en" in res["verified_fields"]
        assert "lang_te" in res["verified_fields"]
        await browser.close()


@pytest.mark.asyncio
async def test_searchable_location_autocomplete():
    html_content = """
    <html>
      <body>
        <form>
          <label for="loc">Location (City)</label>
          <input type="text" id="loc" class="autocomplete" role="combobox" placeholder="Type city...">
          <div id="options" class="select__menu" style="display:none;">
            <div class="select__option">Hyderabad, Telangana, India</div>
            <div class="select__option">Hyderabad, Sindh, Pakistan</div>
            <div class="select__option">Bangalore, Karnataka, India</div>
          </div>
        </form>
        <script>
          const inp = document.getElementById('loc');
          const menu = document.getElementById('options');
          inp.addEventListener('input', () => {
            menu.style.display = 'block';
          });
          document.querySelectorAll('.select__option').forEach(opt => {
            opt.addEventListener('click', () => {
              inp.value = opt.innerText;
              menu.style.display = 'none';
            });
          });
        </script>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="loc",
            element_selector="#loc",
            label_text="Location (City)",
            control_type=ControlType.SEARCHABLE_AUTOCOMPLETE,
            candidate_attribute="location",
            value_to_fill="Hyderabad, Telangana, India",
            risk_class="LOW",
            confidence_score=0.95,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_autocomplete")

        assert "loc" in res["verified_fields"]
        assert field.interaction_state == FieldInteractionState.VERIFIED
        
        # Confirm DOM value committed
        val = await page.evaluate("document.getElementById('loc').value")
        assert val == "Hyderabad, Telangana, India"
        await browser.close()


@pytest.mark.asyncio
async def test_custom_js_dropdown():
    html_content = """
    <html>
      <body>
        <form>
          <label for="arrangement">Work Arrangement</label>
          <input type="text" id="arrangement" class="custom-dropdown" role="combobox" placeholder="Select...">
          <div id="menu" class="ashby-select-option-container" style="display:none;">
            <div class="ashby-select-option">Hybrid</div>
            <div class="ashby-select-option">Remote</div>
            <div class="ashby-select-option">On-site</div>
          </div>
        </form>
        <script>
          const inp = document.getElementById('arrangement');
          const menu = document.getElementById('menu');
          inp.addEventListener('click', () => { menu.style.display = 'block'; });
          inp.addEventListener('input', () => { menu.style.display = 'block'; });
          document.querySelectorAll('.ashby-select-option').forEach(opt => {
            opt.addEventListener('click', () => {
              inp.value = opt.innerText;
              menu.style.display = 'none';
            });
          });
        </script>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="arrangement",
            element_selector="#arrangement",
            label_text="Work Arrangement",
            control_type=ControlType.CUSTOM_JS_DROPDOWN,
            candidate_attribute="preferred_work_arrangement",
            value_to_fill="Hybrid",
            risk_class="LOW",
            confidence_score=0.90,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_custom_dropdown")

        assert "arrangement" in res["verified_fields"]
        assert field.interaction_state == FieldInteractionState.VERIFIED
        await browser.close()


@pytest.mark.asyncio
async def test_dynamically_loaded_options():
    html_content = """
    <html>
      <body>
        <form>
          <input type="text" id="skill_search" role="combobox" placeholder="Search skill...">
          <div id="results" class="select__menu"></div>
        </form>
        <script>
          const inp = document.getElementById('skill_search');
          const res = document.getElementById('results');
          inp.addEventListener('input', () => {
            setTimeout(() => {
              res.innerHTML = '<div class="select__option">Python</div><div class="select__option">PyTorch</div>';
              document.querySelectorAll('.select__option').forEach(opt => {
                opt.addEventListener('click', () => { inp.value = opt.innerText; });
              });
            }, 200);
          });
        </script>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="skill_search",
            element_selector="#skill_search",
            label_text="Search skill",
            control_type=ControlType.SEARCHABLE_AUTOCOMPLETE,
            candidate_attribute="skill",
            value_to_fill="Python",
            risk_class="LOW",
            confidence_score=0.90,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_dynamic")

        assert "skill_search" in res["verified_fields"]
        assert field.interaction_state == FieldInteractionState.VERIFIED
        await browser.close()


@pytest.mark.asyncio
async def test_autocomplete_desired_option_does_not_exist():
    html_content = """
    <html>
      <body>
        <form>
          <input type="text" id="loc" role="combobox">
          <div class="select__menu">
            <div class="select__option">London, UK</div>
            <div class="select__option">Tokyo, Japan</div>
          </div>
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="loc",
            element_selector="#loc",
            label_text="Location",
            control_type=ControlType.SEARCHABLE_AUTOCOMPLETE,
            candidate_attribute="location",
            value_to_fill="Hyderabad, Telangana, India",
            risk_class="LOW",
            confidence_score=0.90,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_no_option")

        assert "loc" in res["hitl_required_fields"]
        assert field.interaction_state == FieldInteractionState.HITL_REQUIRED
        assert field.hitl_reason == "OPTION_NOT_FOUND_IN_AUTOCOMPLETE"
        await browser.close()


@pytest.mark.asyncio
async def test_unknown_candidate_value_halts_and_routes_to_hitl():
    html_content = """
    <html>
      <body>
        <form>
          <input type="text" id="loc" role="combobox">
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="loc",
            element_selector="#loc",
            label_text="Location",
            control_type=ControlType.SEARCHABLE_AUTOCOMPLETE,
            candidate_attribute="location",
            value_to_fill=None,
            risk_class="LOW",
            confidence_score=0.0,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_unknown")

        assert "loc" in res["hitl_required_fields"]
        assert field.interaction_state == FieldInteractionState.HITL_REQUIRED
        assert field.hitl_reason == "UNKNOWN_CANDIDATE_VALUE"
        await browser.close()


@pytest.mark.asyncio
async def test_ambiguous_options_with_multiple_similar_locations():
    html_content = """
    <html>
      <body>
        <form>
          <input type="text" id="loc" role="combobox">
          <div class="select__menu">
            <div class="select__option">Hyderabad, Telangana, India</div>
            <div class="select__option">Hyderabad, Sindh, Pakistan</div>
            <div class="select__option">Hyderabad, Connecticut, USA</div>
          </div>
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        # Candidate value is only "Hyderabad" without state/country
        field = MappedField(
            field_id="loc",
            element_selector="#loc",
            label_text="Location",
            control_type=ControlType.SEARCHABLE_AUTOCOMPLETE,
            candidate_attribute="location",
            value_to_fill="Hyderabad",
            risk_class="LOW",
            confidence_score=0.70,
            automation_mode=AutomationMode.AUTO_FILL
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_ambiguous")

        assert "loc" in res["hitl_required_fields"]
        assert field.interaction_state == FieldInteractionState.HITL_REQUIRED
        assert field.hitl_reason == "AMBIGUOUS_MULTIPLE_OPTIONS_WITHOUT_EXACT_MATCH"
        await browser.close()


@pytest.mark.asyncio
async def test_required_dropdown_cannot_be_safely_answered():
    html_content = """
    <html>
      <body>
        <form>
          <select id="clearance" required>
            <option value="">Select security clearance...</option>
            <option value="secret">Secret</option>
            <option value="top_secret">Top Secret</option>
          </select>
        </form>
      </body>
    </html>
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html_content)

        field = MappedField(
            field_id="clearance",
            element_selector="#clearance",
            label_text="Security Clearance*",
            control_type=ControlType.NATIVE_SELECT,
            candidate_attribute="security_clearance",
            value_to_fill=None,
            risk_class="HIGH",
            confidence_score=0.0,
            automation_mode=AutomationMode.HUMAN_INTERVENTION,
            is_required=True,
            hitl_reason="UNMAPPED_REQUIRED_FIELD"
        )

        executor = FormExecutor(screenshot_dir="./storage/scratch_tests")
        res = await executor.execute_fill(page, [field], "test_required_dropdown")

        assert "clearance" in res["hitl_required_fields"]
        assert field.interaction_state == FieldInteractionState.HITL_REQUIRED
        assert field.hitl_reason == "UNMAPPED_REQUIRED_FIELD"
        await browser.close()
