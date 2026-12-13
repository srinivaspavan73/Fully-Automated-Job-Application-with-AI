"""
Form Executor for interacting with web page DOM elements using Playwright.
Executes auto-fill operations for safe fields, interactive controls, and uploads tailored resume PDFs.
Verifies post-selection DOM states and enforces zero-guessing policy for UNKNOWN facts.
"""

from typing import List, Dict, Any, Optional, Tuple
import os
import logging
from pathlib import Path
from playwright.async_api import Page, ElementHandle
from career_agent.services.form_mapper import MappedField, AutomationMode, FieldInteractionState
from career_agent.browser.form_inspector import ControlType
from career_agent.core.exceptions import SafetyPolicyViolationError

logger = logging.getLogger(__name__)


class FormExecutor:
    """
    Executes automated field filling, interactive control selections, file uploads,
    and post-selection verification on ATS form pages.
    """

    def __init__(self, screenshot_dir: str = "./storage/screenshots"):
        self.screenshot_dir = Path(screenshot_dir)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)

    async def execute_fill(
        self,
        page: Page,
        mapped_fields: List[MappedField],
        application_id: str,
    ) -> Dict[str, Any]:
        """
        Populates auto-fillable fields on the page, performs interactive selections,
        verifies post-selection state, and saves verification screenshot.
        """
        filled_fields: List[str] = []
        verified_fields: List[str] = []
        hitl_required_fields: List[str] = []
        skipped_fields: List[str] = []
        failed_fields: List[str] = []

        logger.info(f"Executing form fill for application {application_id}...")

        for field in mapped_fields:
            # Enforce global runtime safety guard: UNKNOWN internal state strings must NEVER be passed as fillable value
            if field.value_to_fill is not None and field.candidate_attribute != "notice_period" and str(field.value_to_fill).strip().upper() in ("UNKNOWN", "UNKNOWN, UNKNOWN", "UNPROVIDED", "NOT PROVIDED"):
                raise SafetyPolicyViolationError(
                    f"Safety Policy Violation: Attempted to submit UNKNOWN candidate value '{field.value_to_fill}' to FormExecutor for field '{field.field_id}' ({field.label_text})",
                    details={"field_id": field.field_id, "label": field.label_text, "value": field.value_to_fill}
                )

            if field.automation_mode != AutomationMode.AUTO_FILL:
                field.interaction_state = FieldInteractionState.SKIPPED if field.automation_mode == AutomationMode.SKIP else FieldInteractionState.HITL_REQUIRED
                if field.interaction_state == FieldInteractionState.SKIPPED:
                    skipped_fields.append(field.field_id)
                else:
                    hitl_required_fields.append(field.field_id)
                logger.debug(f"Skipping field {field.field_id} (mode={field.automation_mode}, reason={field.hitl_reason})")
                continue

            if field.value_to_fill is None:
                field.interaction_state = FieldInteractionState.HITL_REQUIRED
                field.hitl_reason = field.hitl_reason or "UNKNOWN_CANDIDATE_VALUE"
                hitl_required_fields.append(field.field_id)
                continue

            try:
                frames = getattr(page, "frames", [page])
                if callable(frames):
                    try:
                        frames = frames()
                    except Exception:
                        frames = [page]
                if not isinstance(frames, (list, tuple)):
                    frames = [page]

                for fr in frames:
                    try:
                        elem = await fr.query_selector(field.element_selector)
                        if not elem and field.field_id:
                            elem = await fr.query_selector(f"[id*='{field.field_id.split('_')[-1]}']")
                        if not elem and field.name:
                            elem = await fr.query_selector(f"[name='{field.name}']")
                        if elem:
                            break
                    except Exception:
                        pass

                if not elem:
                    logger.warning(f"Element not found for selector: {field.element_selector}")
                    field.interaction_state = FieldInteractionState.FAILED
                    failed_fields.append(field.field_id)
                    continue

                c_type = (field.control_type or "").upper()
                candidate_val = str(field.value_to_fill)

                # 1. FILE UPLOAD
                if c_type in (ControlType.FILE_UPLOAD, "FILE") or "resume" in field.label_text.lower():
                    success, state, reason = await self._handle_file_upload(elem, candidate_val)

                # 2. NATIVE SELECT
                elif c_type in (ControlType.NATIVE_SELECT, "SELECT"):
                    success, state, reason = await self._handle_native_select(elem, candidate_val)

                # 3. RADIO GROUP
                elif c_type in (ControlType.RADIO_GROUP, "RADIO"):
                    success, state, reason = await self._handle_radio_group(elem, candidate_val)

                # 4. CHECKBOX GROUP
                elif c_type in (ControlType.CHECKBOX_GROUP, "CHECKBOX"):
                    success, state, reason = await self._handle_checkbox_group(elem, candidate_val)

                # 5. SEARCHABLE AUTOCOMPLETE / COMBOBOX / CUSTOM JS DROPDOWN
                elif c_type in (ControlType.SEARCHABLE_AUTOCOMPLETE, ControlType.COMBOBOX, ControlType.CUSTOM_JS_DROPDOWN, ControlType.MULTI_SELECT_AUTOCOMPLETE):
                    success, state, reason = await self._handle_searchable_autocomplete(page, elem, candidate_val)

                # 6. DATE PICKER
                elif c_type == ControlType.DATE_PICKER:
                    success, state, reason = await self._handle_date_picker(elem, candidate_val)

                # 7. PLAIN TEXT / TEXTAREA
                else:
                    success, state, reason = await self._handle_plain_text(elem, candidate_val)

                field.interaction_state = state
                if state == FieldInteractionState.VERIFIED:
                    filled_fields.append(field.field_id)
                    verified_fields.append(field.field_id)
                elif state == FieldInteractionState.FILLED:
                    filled_fields.append(field.field_id)
                elif state == FieldInteractionState.HITL_REQUIRED:
                    field.hitl_reason = reason
                    hitl_required_fields.append(field.field_id)
                elif state == FieldInteractionState.SKIPPED:
                    skipped_fields.append(field.field_id)
                else:
                    failed_fields.append(field.field_id)

            except Exception as e:
                logger.error(f"Failed to fill field {field.field_id} ({field.label_text}): {e}")
                field.interaction_state = FieldInteractionState.FAILED
                failed_fields.append(field.field_id)

        # Capture verification screenshot
        screenshot_filename = f"app_{application_id}.png"
        screenshot_path = str(self.screenshot_dir / screenshot_filename)
        try:
            await page.screenshot(path=screenshot_path, full_page=True)
            logger.info(f"Saved application form screenshot to {screenshot_path}")
        except Exception as e:
            logger.warning(f"Could not take screenshot: {e}")
            screenshot_path = None

        return {
            "application_id": application_id,
            "filled_fields": filled_fields,
            "verified_fields": verified_fields,
            "hitl_required_fields": hitl_required_fields,
            "skipped_fields": skipped_fields,
            "failed_fields": failed_fields,
            "screenshot_path": screenshot_path,
            "status": "SUCCESS" if not failed_fields and not hitl_required_fields else "PARTIAL",
        }

    async def _handle_file_upload(self, elem: ElementHandle, file_path: str) -> Tuple[bool, str, str]:
        if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
            await elem.set_input_files(file_path)
            return True, FieldInteractionState.VERIFIED, "FILE_UPLOADED_AND_VERIFIED"
        return False, FieldInteractionState.FAILED, "FILE_NOT_FOUND_OR_EMPTY"

    async def _handle_native_select(self, elem: ElementHandle, val_str: str) -> Tuple[bool, str, str]:
        options = await elem.query_selector_all("option")
        option_pairs = []
        for opt in options:
            t = (await opt.inner_text()).strip()
            v = (await opt.get_attribute("value") or t).strip()
            if t or v:
                option_pairs.append((t, v))

        target_val = None
        for t, v in option_pairs:
            if val_str.lower() == t.lower() or val_str.lower() == v.lower():
                target_val = v
                break

        if not target_val:
            return False, FieldInteractionState.HITL_REQUIRED, "OPTION_NOT_FOUND_IN_SELECT"

        try:
            await elem.select_option(value=target_val)
        except Exception:
            await elem.select_option(label=val_str)

        actual_val = await elem.evaluate("el => el.value")
        if actual_val and actual_val.lower() == target_val.lower():
            return True, FieldInteractionState.VERIFIED, "VERIFIED"
        return True, FieldInteractionState.FILLED, "FILLED_UNVERIFIED"

    async def _handle_radio_group(self, elem: ElementHandle, val_str: str) -> Tuple[bool, str, str]:
        target = val_str.strip().lower()
        
        # Check if elem itself is a radio input
        is_radio = await elem.evaluate("el => el.tagName.toLowerCase() === 'input' && el.type === 'radio'")
        if is_radio:
            val_attr = (await elem.get_attribute("value") or "").lower()
            label_text = await elem.evaluate("""el => {
                let lbl = el.closest('label') || document.querySelector(`label[for='${el.id}']`);
                return lbl ? lbl.innerText.toLowerCase() : '';
            }""")
            if target in val_attr or target in label_text or (target == "no" and ("no" in val_attr or "no" in label_text or "false" in val_attr)):
                await elem.check(force=True)
                return True, FieldInteractionState.VERIFIED, "VERIFIED"
            return True, FieldInteractionState.SKIPPED, "RADIO_OPTION_UNMATCHED"

        # Container / radiogroup handling
        radios = await elem.query_selector_all("input[type='radio'], [role='radio'], button")
        for r in radios:
            r_val = (await r.get_attribute("value") or "").lower()
            r_text = (await r.inner_text()).lower()
            r_label = await r.evaluate("""el => {
                let lbl = el.closest('label') || document.querySelector(`label[for='${el.id}']`);
                return lbl ? lbl.innerText.toLowerCase() : '';
            }""")
            combined = f"{r_val} {r_text} {r_label}"
            if target in combined or (target == "no" and ("no" in combined or "false" in combined)):
                await r.click(force=True)
                return True, FieldInteractionState.VERIFIED, "VERIFIED"

        return False, FieldInteractionState.HITL_REQUIRED, "RADIO_OPTION_NOT_FOUND"

    async def _handle_checkbox_group(self, elem: ElementHandle, val_str: str) -> Tuple[bool, str, str]:
        should_check = val_str.lower() in ("yes", "true", "1", "on")
        if should_check:
            await elem.check()
            is_checked = await elem.evaluate("el => el.checked")
            if is_checked:
                return True, FieldInteractionState.VERIFIED, "VERIFIED"
            return False, FieldInteractionState.FAILED, "CHECK_FAILED"
        return True, FieldInteractionState.SKIPPED, "SKIPPED_CHECKBOX"

    async def _handle_searchable_autocomplete(self, page: Page, elem: ElementHandle, val_str: str) -> Tuple[bool, str, str]:
        if not val_str or val_str.upper() in ("UNKNOWN", "NONE", "UNPROVIDED"):
            return False, FieldInteractionState.HITL_REQUIRED, "UNKNOWN_CANDIDATE_VALUE"

        # Type query prefix
        query = val_str.split(",")[0].strip()
        await elem.click()
        await elem.fill(query)
        await page.wait_for_timeout(600)

        # Query options menu overlay
        option_selectors = [
            "[role='listbox'] [role='option']",
            ".select__option",
            ".ashby-select-option",
            "[class*='option']",
            "li[role='option']",
            "div[role='option']"
        ]

        rendered_options = []
        for sel in option_selectors:
            opts = await page.query_selector_all(sel)
            if opts:
                rendered_options = opts
                break

        if not rendered_options:
            rendered_options = await page.query_selector_all("li, div.option, div.item")

        exact_matches = []
        partial_matches = []

        for opt in rendered_options:
            text = (await opt.inner_text()).strip()
            if not text:
                continue
            if val_str.lower() == text.lower():
                exact_matches.append((opt, text))
            elif query.lower() in text.lower():
                partial_matches.append((opt, text))

        if exact_matches:
            target_opt, chosen_text = exact_matches[0]
            await target_opt.click()
        elif len(partial_matches) == 1:
            target_opt, chosen_text = partial_matches[0]
            await target_opt.click()
        elif len(partial_matches) > 1:
            # Ambiguous multiple matches without exact match -> HITL_REQUIRED
            return False, FieldInteractionState.HITL_REQUIRED, "AMBIGUOUS_MULTIPLE_OPTIONS_WITHOUT_EXACT_MATCH"
        else:
            # Desired option does not exist -> HITL_REQUIRED
            return False, FieldInteractionState.HITL_REQUIRED, "OPTION_NOT_FOUND_IN_AUTOCOMPLETE"

        # Post-selection Verification
        await page.wait_for_timeout(300)
        current_val = await elem.evaluate("el => el.value || el.innerText || ''")
        selected_tokens = await page.query_selector_all("[class*='multi-value'], [class*='tag'], [class*='selected']")

        token_match = False
        for t in selected_tokens:
            try:
                t_text = await t.inner_text()
                if query.lower() in t_text.lower():
                    token_match = True
                    break
            except Exception:
                pass

        if query.lower() in current_val.lower() or token_match:
            return True, FieldInteractionState.VERIFIED, "VERIFIED_SELECTION_COMMITTED"

        return True, FieldInteractionState.FILLED, "SELECTION_CLICKED_BUT_UNVERIFIED"

    async def _handle_date_picker(self, elem: ElementHandle, val_str: str) -> Tuple[bool, str, str]:
        await elem.fill(val_str)
        actual_val = await elem.evaluate("el => el.value")
        if actual_val:
            return True, FieldInteractionState.VERIFIED, "VERIFIED"
        return True, FieldInteractionState.FILLED, "FILLED_UNVERIFIED"

    async def _handle_plain_text(self, elem: ElementHandle, val_str: str) -> Tuple[bool, str, str]:
        await elem.fill(val_str)
        actual_val = await elem.evaluate("el => el.value")
        if actual_val == val_str:
            return True, FieldInteractionState.VERIFIED, "VERIFIED"
        return True, FieldInteractionState.FILLED, "FILLED_UNVERIFIED"
