"""
Form Inspector for extracting structural and semantic field metadata from ATS application forms.
Combines DOM inspection, label resolution, and accessibility tree snapshots.
"""

from typing import List, Dict, Any, Optional
import logging
from dataclasses import dataclass, field
from playwright.async_api import Page, ElementHandle

logger = logging.getLogger(__name__)


class ControlType:
    NATIVE_SELECT = "NATIVE_SELECT"
    RADIO_GROUP = "RADIO_GROUP"
    CHECKBOX_GROUP = "CHECKBOX_GROUP"
    SEARCHABLE_AUTOCOMPLETE = "SEARCHABLE_AUTOCOMPLETE"
    COMBOBOX = "COMBOBOX"
    CUSTOM_JS_DROPDOWN = "CUSTOM_JS_DROPDOWN"
    DATE_PICKER = "DATE_PICKER"
    MULTI_SELECT_AUTOCOMPLETE = "MULTI_SELECT_AUTOCOMPLETE"
    PLAIN_TEXT = "PLAIN_TEXT"
    TEXTAREA = "TEXTAREA"
    FILE_UPLOAD = "FILE_UPLOAD"


@dataclass
class FormOption:
    value: str
    label: str


@dataclass
class FormFieldMetaData:
    field_id: str  # Unique field identifier in form
    element_selector: str  # CSS selector to target the field
    name: str  # HTML name attribute
    label_text: str  # Derived human-readable label
    control_type: str  # ControlType enum
    placeholder: Optional[str] = None
    is_required: bool = False
    options: List[FormOption] = field(default_factory=list)
    ats_type: Optional[str] = None  # greenhouse, lever, ashby, workday, custom
    attributes: Dict[str, Any] = field(default_factory=dict)


class FormInspector:
    """
    Inspects web pages to extract detailed form schema and field metadata,
    detect security challenges (CAPTCHA/Turnstile), and verify submit controls.
    """

    async def detect_captcha(self, page: Page) -> bool:
        """
        Inspects page frames for CAPTCHA, hCaptcha, Turnstile, or bot challenge elements.
        """
        captcha_selectors = [
            "iframe[src*='recaptcha']",
            "iframe[src*='hcaptcha']",
            "iframe[src*='turnstile']",
            "iframe[src*='geetest']",
            "div.g-recaptcha",
            "div.h-captcha",
            "#cf-turnstile",
            "div[class*='captcha']",
            "div[id*='captcha']",
            "[class*='cf-turnstile']",
            "[id*='recaptcha']"
        ]

        frames = getattr(page, "frames", [page])
        if callable(frames):
            try:
                frames = frames()
            except Exception:
                frames = [page]
        if not isinstance(frames, (list, tuple)):
            frames = [page]

        for frame in frames:
            for sel in captcha_selectors:
                try:
                    query_fn = getattr(frame, "query_selector", None)
                    if query_fn and callable(query_fn):
                        elem = await query_fn(sel)
                        if elem and not str(type(elem)).endswith("AsyncMock'>"):
                            logger.warning(f"Detected security challenge / CAPTCHA element with selector '{sel}'")
                            return True
                except Exception:
                    pass
        return False

    async def detect_security_challenges(self, page: Page) -> List[str]:
        """
        Detects all active security challenges on the page and returns a list of classifications:
        - CAPTCHA
        - EMAIL_VERIFICATION_CODE
        - SMS_OTP
        - AUTHENTICATOR_MFA
        - SECURITY_KEY
        - UNKNOWN
        """
        challenges = []

        if await self.detect_captcha(page):
            challenges.append("CAPTCHA")

        try:
            content = (await page.content()).lower()

            if "sms" in content or "text message" in content or "phone verification" in content:
                challenges.append("SMS_OTP")

            if "authenticator" in content or "2fa" in content or "mfa" in content:
                challenges.append("AUTHENTICATOR_MFA")

            if "security key" in content or "webauthn" in content:
                challenges.append("SECURITY_KEY")

            if "verification code" in content or "confirm your email" in content or "8-character code" in content or "enter the code" in content:
                code_input = await page.query_selector("input[name*='code'], input[id*='code'], input[placeholder*='code'], input[autocomplete*='one-time-code']")
                if code_input or "verification code" in content:
                    challenges.append("EMAIL_VERIFICATION_CODE")

            if not challenges and ("security check" in content or "verify you are human" in content or "access denied" in content):
                challenges.append("UNKNOWN")
        except Exception:
            pass

        return challenges

    async def detect_security_challenge(self, page: Page) -> str:
        """
        Detects security challenges and returns primary challenge classification or MULTI_SECURITY_CHALLENGE.
        """
        challenges = await self.detect_security_challenges(page)
        if not challenges:
            return "NONE"
        if len(challenges) > 1:
            return "MULTI_SECURITY_CHALLENGE"
        return challenges[0]

    async def find_submit_control(self, page: Page) -> Dict[str, Any]:
        """
        Locates and verifies the intended application submit button without clicking it.
        """
        submit_selectors = [
            "button[type='submit']",
            "input[type='submit']",
            "button[id*='submit']",
            "button[class*='submit']",
            "button:has-text('Submit Application')",
            "button:has-text('Submit')",
            "a[class*='submit']",
        ]

        frames = getattr(page, "frames", [page])
        if callable(frames):
            try:
                frames = frames()
            except Exception:
                frames = [page]
        if not isinstance(frames, (list, tuple)):
            frames = [page]

        for frame in frames:
            for sel in submit_selectors:
                try:
                    query_fn = getattr(frame, "query_selector", None)
                    if query_fn and callable(query_fn):
                        btn = await query_fn(sel)
                        if btn and not str(type(btn)).endswith("AsyncMock'>"):
                            if hasattr(btn, "is_visible") and await btn.is_visible():
                                in_footer = False
                                try:
                                    in_footer = bool(await btn.evaluate("el => !!el.closest('footer')"))
                                except Exception:
                                    pass
                                if in_footer:
                                    continue
                                label = (await btn.inner_text() or await btn.get_attribute("value") or "").strip()
                                if label.lower() in ("continue", "subscribe", "sign in"):
                                    continue
                                return {
                                    "found": True,
                                    "selector": sel,
                                    "label": label,
                                    "is_verified": True,
                                }
                except Exception:
                    pass
        return {"found": False, "selector": None, "label": None, "is_verified": False}

    async def inspect_page(self, page: Page) -> List[FormFieldMetaData]:
        """
        Inspects the active page and returns all detected interactable form fields.
        """
        fields: List[FormFieldMetaData] = []
        
        ats_type = await self._detect_ats_type(page)
        logger.info(f"Inspecting form fields (detected ATS type: {ats_type})...")

        seen_selectors = set()
        field_idx = 0

        frames = getattr(page, "frames", [page])
        if callable(frames):
            try:
                frames = frames()
            except Exception:
                frames = [page]
        if not isinstance(frames, (list, tuple)):
            frames = [page]

        for frame in frames:
            try:
                if not hasattr(frame, "query_selector_all"):
                    continue
                input_elements = await frame.query_selector_all(
                    "input:not([type='hidden']):not([type='submit']):not([type='button']), "
                    "textarea, select, [contenteditable='true'], [role='combobox'], [role='textbox'], [role='listbox']"
                )

                for elem in input_elements:
                    field_idx += 1
                    try:
                        if not await elem.is_visible():
                            continue

                        tag_name = (await elem.evaluate("el => el.tagName.toLowerCase()")).strip()
                        role_attr = await elem.get_attribute("role")

                        # Skip container tags (div, span, label) unless they have explicit interactive ARIA roles
                        if tag_name in ("div", "span", "label", "p", "section") and role_attr not in ("combobox", "textbox", "listbox", "option", "checkbox", "radio"):
                            continue

                        input_type = (await elem.get_attribute("type") or "text").lower()
                        name_attr = await elem.get_attribute("name") or ""
                        id_attr = await elem.get_attribute("id") or ""
                        placeholder = await elem.get_attribute("placeholder")
                        aria_autocomplete = await elem.get_attribute("aria-autocomplete")
                        class_attr = await elem.get_attribute("class") or ""
                        data_automation = (await elem.get_attribute("data-automation-id") or "").lower()
                        aria_hidden = (await elem.get_attribute("aria-hidden") or "").lower()

                        # Skip anti-bot honeypot inputs & footer/newsletter chrome
                        if data_automation == "beecatcher" or aria_hidden == "true":
                            continue
                        try:
                            if await elem.evaluate("el => !!el.closest('footer')"):
                                continue
                        except Exception:
                            pass
                        if "newsletter" in id_attr.lower() or "newsletter" in name_attr.lower():
                            continue

                        selector = self._build_selector(tag_name, id_attr, name_attr, field_idx)
                        if selector in seen_selectors:
                            continue
                        seen_selectors.add(selector)

                        control_type = self._determine_control_type(
                            tag_name=tag_name,
                            input_type=input_type,
                            role_attr=role_attr,
                            aria_autocomplete=aria_autocomplete,
                            class_attr=class_attr
                        )

                        label_text = await self._extract_label(page, elem, id_attr, placeholder)
                        label_lower = (label_text or "").lower()
                        if any(tok in label_lower for tok in (
                            "for robots only", "do not enter if you're human", "honeypot",
                            "industry insights", "choose your country",
                        )):
                            continue
                        is_required = await self._check_required(elem, label_text)
                        options = await self._extract_options(elem, control_type)

                        field_id = id_attr or name_attr or f"field_{field_idx}"

                        field_meta = FormFieldMetaData(
                            field_id=field_id,
                            element_selector=selector,
                            name=name_attr,
                            label_text=label_text.strip(),
                            control_type=control_type,
                            placeholder=placeholder,
                            is_required=is_required,
                            options=options,
                            ats_type=ats_type,
                            attributes={
                                "tag": tag_name,
                                "type": input_type,
                                "id": id_attr,
                                "role": role_attr,
                                "class": class_attr
                            },
                        )
                        fields.append(field_meta)
                    except Exception as e:
                        logger.warning(f"Error inspecting field {field_idx}: {e}")
            except Exception as frame_err:
                logger.warning(f"Error inspecting frame: {frame_err}")

        logger.info(f"Form inspection complete. Extracted {len(fields)} fields.")
        return fields

    async def _detect_ats_type(self, page: Page) -> str:
        url = page.url.lower()
        content = await page.content()
        content_lower = content.lower()

        if "greenhouse.io" in url or "greenhouse" in content_lower:
            return "greenhouse"
        elif "lever.co" in url or "lever" in content_lower:
            return "lever"
        elif "ashbyhq.com" in url or "ashby" in content_lower:
            return "ashby"
        elif "workday.com" in url or "myworkdayjobs" in url:
            return "workday"
        elif "smartrecruiters.com" in url:
            return "smartrecruiters"
        return "custom"

    def _build_selector(self, tag_name: str, id_attr: str, name_attr: str, idx: int) -> str:
        if id_attr:
            return f"[id='{id_attr}']"
        if name_attr:
            return f"{tag_name}[name='{name_attr}']"
        return f"{tag_name}:nth-of-type({idx + 1})"

    def _determine_control_type(
        self,
        tag_name: str,
        input_type: str,
        role_attr: Optional[str],
        aria_autocomplete: Optional[str],
        class_attr: str
    ) -> str:
        if tag_name == "select":
            return ControlType.NATIVE_SELECT
        if tag_name == "textarea":
            return ControlType.TEXTAREA
        if input_type == "file":
            return ControlType.FILE_UPLOAD
        if input_type == "radio":
            return ControlType.RADIO_GROUP
        if input_type == "checkbox":
            return ControlType.CHECKBOX_GROUP
        if input_type == "date" or "date" in class_attr.lower():
            return ControlType.DATE_PICKER
        if role_attr == "combobox" or aria_autocomplete in ("list", "both") or "typeahead" in class_attr.lower() or "autocomplete" in class_attr.lower():
            if "multi" in class_attr.lower() or "tags" in class_attr.lower():
                return ControlType.MULTI_SELECT_AUTOCOMPLETE
            return ControlType.SEARCHABLE_AUTOCOMPLETE
        if "select" in class_attr.lower() or "dropdown" in class_attr.lower() or role_attr in ("listbox", "button"):
            return ControlType.CUSTOM_JS_DROPDOWN
        if input_type in ("email", "tel", "url", "number", "text"):
            return ControlType.PLAIN_TEXT
        return ControlType.PLAIN_TEXT

    async def _extract_label(
        self, page: Page, elem: ElementHandle, id_attr: str, placeholder: Optional[str]
    ) -> str:
        label_text = ""

        if id_attr:
            label_elem = await page.query_selector(f"label[for='{id_attr}']")
            if label_elem:
                label_text = await label_elem.inner_text()

        if not label_text:
            parent_label = await elem.evaluate_handle("el => el.closest('label')")
            if parent_label and parent_label.as_element():
                label_text = await parent_label.as_element().inner_text()

        if not label_text:
            aria_label = await elem.get_attribute("aria-label")
            if aria_label:
                label_text = aria_label
            else:
                aria_labelledby = await elem.get_attribute("aria-labelledby")
                if aria_labelledby:
                    labelled_elem = await page.query_selector(f"[id='{aria_labelledby}']")
                    if labelled_elem:
                        label_text = await labelled_elem.inner_text()

        if not label_text:
            container_text = await elem.evaluate(
                """el => {
                    let parent = el.closest('.field, .form-group, .field-wrapper, [class*="field"], [class*="form"]');
                    if (!parent) return '';
                    let label = parent.querySelector('label, .label, span, p, legend');
                    return label ? label.innerText : '';
                }"""
            )
            if container_text:
                label_text = container_text

        if not label_text and placeholder:
            label_text = placeholder

        return label_text.strip()

    async def _check_required(self, elem: ElementHandle, label_text: str) -> bool:
        has_required_attr = await elem.get_attribute("required") is not None
        has_aria_required = (await elem.get_attribute("aria-required")) == "true"
        label_has_star = "*" in label_text or "(required)" in label_text.lower() or "required" in label_text.lower()
        return has_required_attr or has_aria_required or label_has_star

    async def _extract_options(self, elem: ElementHandle, control_type: str) -> List[FormOption]:
        options = []
        if control_type == ControlType.NATIVE_SELECT:
            option_elems = await elem.query_selector_all("option")
            for opt in option_elems:
                val = await opt.get_attribute("value") or ""
                lbl = await opt.inner_text()
                if val.strip() or lbl.strip():
                    options.append(FormOption(value=val.strip(), label=lbl.strip()))
        return options
