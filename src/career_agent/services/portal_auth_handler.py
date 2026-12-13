"""
Job Portal Authentication and Account Creation Handler.
Manages candidate account detection, secure candidate login, account registration using
the user-configured JOB_PORTAL_PASSWORD, email verification via GmailVerificationService, and session preservation.
Enforces zero password leakage in logs, database, or audit trails.
"""

from typing import Dict, Any, Optional
import logging
import asyncio

from career_agent.core.security import JobPortalCredentialStore
from career_agent.core.sanitizer import TextSanitizer
from career_agent.services.gmail_service import GmailVerificationService
from career_agent.browser.form_inspector import FormInspector

logger = logging.getLogger(__name__)

# Table-driven portal auth strategies so platform-specific selectors stay isolated from core flow
PORTAL_AUTH_STRATEGIES: Dict[str, Dict[str, Any]] = {
    "workday": {
        "pre_login_steps": (
            ("button[data-automation-id='legalNoticeAcceptButton']", None, 500),
            ("button[data-automation-id='utilityButtonSignIn']", "button[data-automation-id='SignInWithEmailButton']", 1000),
            ("button[data-automation-id='SignInWithEmailButton']", "input[data-automation-id='email']", 1000),
        ),
        "email_selectors": ["input[data-automation-id='email']"],
        "password_selectors": ["input[data-automation-id='password']"],
        "submit_selectors": ["button[data-automation-id='signInSubmitButton']"],
        "register_switch": "button[data-automation-id='createAccountLink']",
        "register_consent_checkbox": "input[data-automation-id='createAccountCheckbox']",
        "register_submit_selectors": ["button[data-automation-id='createAccountSubmitButton']"],
    },
}


class PortalAuthHandler:
    """
    Handles ATS candidate portal account lifecycle (detection, login, registration, MFA/verification).
    Never invents or automatically rotates passwords.
    """

    def __init__(
        self,
        credential_store: Optional[JobPortalCredentialStore] = None,
        gmail_service: Optional[GmailVerificationService] = None,
        form_inspector: Optional[FormInspector] = None,
    ):
        self.credential_store = credential_store or JobPortalCredentialStore()
        self.gmail_service = gmail_service or GmailVerificationService()
        self.form_inspector = form_inspector or FormInspector()

    async def detect_account_state(self, page: Any) -> str:
        """
        Inspects page DOM to determine candidate authentication status.
        Returns: 'LOGGED_IN', 'LOGIN_REQUIRED', 'REGISTRATION_REQUIRED', or 'UNKNOWN'.
        """
        if not page:
            return "UNKNOWN"

        try:
            # 1. Check for logged-in indicator
            logged_in_selectors = [
                "a[href*='signout']",
                "a[href*='logout']",
                "button:has-text('Sign Out')",
                "button:has-text('Log Out')",
                ".candidate-profile-header",
                "[data-testid='user-avatar']",
                ".user-profile-menu",
            ]
            for sel in logged_in_selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    logger.info(f"Candidate account detected as LOGGED_IN via selector '{sel}'")
                    return "LOGGED_IN"

            # 2. Check for login form (email + password + sign-in button)
            login_form_selectors = [
                "form[action*='login']",
                "form[action*='signin']",
                "input[type='password']",
                "button:has-text('Sign In')",
                "button:has-text('Log In')",
            ]
            has_login_fields = False
            for sel in login_form_selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    has_login_fields = True
                    break

            # 3. Check for registration form (create account / sign up)
            register_selectors = [
                "button:has-text('Create Account')",
                "button:has-text('Register')",
                "a:has-text('Create an account')",
                "form[action*='register']",
                "form[action*='signup']",
            ]
            has_register_fields = False
            for sel in register_selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    has_register_fields = True
                    break

            if has_login_fields:
                return "LOGIN_REQUIRED"
            elif has_register_fields:
                return "REGISTRATION_REQUIRED"
            else:
                return "UNKNOWN"

        except Exception as e:
            logger.warning(f"Error while detecting portal account state: {TextSanitizer.sanitize(str(e))}")
            return "UNKNOWN"

    async def login_candidate(
        self,
        page: Any,
        portal_name: str,
        candidate_email: str = "bitrasrinivaspavan@gmail.com",
        _retried_verify: bool = False,
    ) -> Dict[str, Any]:
        """
        Performs candidate authentication using stored encrypted JOB_PORTAL_PASSWORD.
        If password is not configured, transitions to HUMAN_ACTION_REQUIRED.
        """
        logger.info(f"Initiating candidate login for portal '{portal_name}' with email '{candidate_email}'")

        if not self.credential_store.is_password_configured():
            logger.warning(f"JOB_PORTAL_PASSWORD not configured for login on '{portal_name}'")
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": "JOB_PORTAL_PASSWORD_NOT_CONFIGURED",
                "portal": portal_name,
            }

        creds = self.credential_store.get_credentials(portal_name)
        if not creds or not creds.get("password"):
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": "JOB_PORTAL_PASSWORD_NOT_CONFIGURED",
                "portal": portal_name,
            }

        password_val = creds["password"]

        try:
            # 1. Fill Email field (open Workday/interstitial modal first if inputs not visible yet)
            email_selectors = [
                "input[data-automation-id='email']",
                "input[type='email']",
                "input[name*='email']",
                "input[name*='user']",
                "input[id*='email']",
                "input[placeholder*='email']",
            ]
            filled_email = False
            for sel in email_selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    await elem.fill(candidate_email)
                    filled_email = True
                    break

            if not filled_email:
                await self._open_portal_login_form(page)
                for sel in email_selectors:
                    elem = await page.query_selector(sel)
                    if elem and await elem.is_visible():
                        await elem.fill(candidate_email)
                        filled_email = True
                        break

            # 2. Fill Password field securely
            password_selectors = [
                "input[data-automation-id='password']",
                "input[type='password']",
                "input[name*='password']",
                "input[name*='pass']",
                "input[id*='password']",
            ]
            filled_password = False
            for sel in password_selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    await elem.fill(password_val)
                    filled_password = True
                    break

            if not filled_email or not filled_password:
                logger.warning(f"Login inputs missing on portal page for '{portal_name}'")
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "reason": "LOGIN_FIELDS_NOT_FOUND",
                    "portal": portal_name,
                }

            # 3. Click Login / Sign In button (with Enter fallback if Workday overlay intercepts click)
            submit_selectors = [
                "button[data-automation-id='signInSubmitButton']",
                "button[type='submit']:not([data-automation-id^='utility'])",
                "button[type='submit']",
                "button:has-text('Sign In')",
                "button:has-text('Log In')",
                "input[type='submit']",
            ]
            for sel in submit_selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    try:
                        await elem.click(timeout=4000)
                    except TypeError:
                        await elem.click()
                    except Exception:
                        try:
                            await elem.click(force=True, timeout=4000)
                        except Exception:
                            if hasattr(page, "keyboard"):
                                await page.keyboard.press("Enter")
                            else:
                                await elem.evaluate("el => el.click()")
                    await page.wait_for_timeout(4000)
                    break

            # 4. Check for unverified account prompt or login failure / rejection message
            body_text = await self._get_page_body_text(page)
            if not _retried_verify and any(
                kw in body_text for kw in ("verify your account", "request a verification email", "confirm your email address")
            ):
                if self.gmail_service.is_oauth_configured():
                    verified = await self._complete_email_link_verification(
                        page, portal_name=portal_name, candidate_email=candidate_email
                    )
                    if verified:
                        return await self.login_candidate(
                            page, portal_name=portal_name, candidate_email=candidate_email, _retried_verify=True
                        )
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "reason": "EMAIL_VERIFICATION_REQUIRED",
                    "portal": portal_name,
                }

            rejection_keywords = [
                "invalid email or password",
                "wrong email address or password",
                "incorrect password",
                "invalid credentials",
                "password reset required",
                "change your password",
                "account locked",
                "account might be locked",
                "unable to sign in",
            ]
            if any(kw in body_text for kw in rejection_keywords):
                # If registration link is available (e.g. Workday Create Account), try registering with the configured password
                reg_link = await page.query_selector("button[data-automation-id='createAccountLink']")
                if reg_link and await reg_link.is_visible() and not _retried_verify:
                    logger.info(f"Login rejected on '{portal_name}'; switching to Create Account registration flow.")
                    try:
                        await reg_link.click(timeout=4000)
                    except TypeError:
                        await reg_link.click()
                    except Exception:
                        await reg_link.evaluate("el => el.click()")
                    if hasattr(page, "wait_for_timeout"):
                        await page.wait_for_timeout(2000)
                    return await self.register_candidate(
                        page, portal_name=portal_name, candidate_email=candidate_email, _retried_verify=_retried_verify
                    )

                logger.warning(f"Login rejected or password reset required on '{portal_name}'")
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "reason": "LOGIN_REJECTED_OR_PASSWORD_CHANGE_REQUIRED",
                    "portal": portal_name,
                }

            # 5. Check for security challenges post-login
            challenges = await self.form_inspector.detect_security_challenges(page)
            if challenges and challenges != ["NONE"]:
                if "EMAIL_VERIFICATION_CODE" in challenges and len(challenges) == 1:
                    code = await self.gmail_service.fetch_latest_verification_code(
                        company_name=portal_name, candidate_email=candidate_email
                    )
                    if code and len(code) == 8:
                        code_filled = await self._fill_code(page, code)
                        if code_filled:
                            return {
                                "status": "LOGGED_IN",
                                "session_preserved": True,
                                "email_verified": True,
                                "portal": portal_name,
                            }
                
                logger.info(f"Security challenge encountered during login: {challenges}")
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "challenges": challenges,
                    "portal": portal_name,
                }

            return {
                "status": "LOGGED_IN",
                "session_preserved": True,
                "portal": portal_name,
            }

        except Exception as e:
            logger.error(f"Error during login on '{portal_name}': {TextSanitizer.sanitize(str(e))}")
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": f"LOGIN_FAILED_{type(e).__name__}",
                "portal": portal_name,
            }

    async def register_candidate(
        self,
        page: Any,
        portal_name: str,
        candidate_email: str = "bitrasrinivaspavan@gmail.com",
        _retried_verify: bool = False,
    ) -> Dict[str, Any]:
        """
        Registers candidate account using stored user-configured JOB_PORTAL_PASSWORD.
        If password is not configured or rejected by portal policy, transitions to HUMAN_ACTION_REQUIRED.
        Never invents or automatically rotates passwords.
        """
        logger.info(f"Initiating candidate registration for portal '{portal_name}' with email '{candidate_email}'")

        if not self.credential_store.is_password_configured():
            logger.warning(f"JOB_PORTAL_PASSWORD not configured for registration on '{portal_name}'")
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": "JOB_PORTAL_PASSWORD_NOT_CONFIGURED",
                "portal": portal_name,
            }

        creds = self.credential_store.get_credentials(portal_name)
        if not creds or not creds.get("password"):
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": "JOB_PORTAL_PASSWORD_NOT_CONFIGURED",
                "portal": portal_name,
            }

        password_val = creds["password"]

        try:
            # 1. Fill registration fields using user-configured password
            email_elem = await page.query_selector(
                "input[data-automation-id='email'], input[type='email'], input[name*='email']"
            )
            if email_elem and await email_elem.is_visible():
                await email_elem.fill(candidate_email)

            pw_elems = await page.query_selector_all("input[type='password']")
            for pw_elem in pw_elems:
                if await pw_elem.is_visible():
                    await pw_elem.fill(password_val)

            first_name_elem = await page.query_selector("input[name*='first'], input[name*='fname']")
            if first_name_elem and await first_name_elem.is_visible():
                await first_name_elem.fill("Pavan Kumar")

            last_name_elem = await page.query_selector("input[name*='last'], input[name*='lname']")
            if last_name_elem and await last_name_elem.is_visible():
                await last_name_elem.fill("Bitra")

            consent_cb = await page.query_selector("input[data-automation-id='createAccountCheckbox']")
            if consent_cb and await consent_cb.is_visible():
                try:
                    is_chk = await consent_cb.is_checked()
                except Exception:
                    is_chk = True
                if is_chk is False:
                    await consent_cb.click()

            # 2. Click Register / Create Account button
            reg_buttons = [
                "button[data-automation-id='createAccountSubmitButton']",
                "button[type='submit']:not([data-automation-id^='utility'])",
                "button[type='submit']",
                "button:has-text('Create Account')",
                "button:has-text('Register')",
                "button:has-text('Sign Up')",
            ]
            registered_clicked = False
            for sel in reg_buttons:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    try:
                        await elem.click(timeout=4000)
                    except TypeError:
                        await elem.click()
                    except Exception:
                        try:
                            await elem.click(force=True, timeout=4000)
                        except Exception:
                            if hasattr(page, "keyboard"):
                                await page.keyboard.press("Enter")
                            else:
                                await elem.evaluate("el => el.click()")
                    await page.wait_for_timeout(4000)
                    registered_clicked = True
                    break

            if not registered_clicked:
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "reason": "REGISTRATION_FORM_NOT_FOUND",
                    "portal": portal_name,
                }

            # 3. Check if portal rejected the password or account already exists
            body_text = await self._get_page_body_text(page)
            already_exists_keywords = [
                "already exists",
                "already registered",
                "already an account",
                "account with this email",
                "email address is already",
            ]
            if any(kw in body_text for kw in already_exists_keywords):
                if not _retried_verify and self.gmail_service.is_oauth_configured():
                    verified = await self._complete_email_link_verification(
                        page, portal_name=portal_name, candidate_email=candidate_email
                    )
                    if verified:
                        return await self.login_candidate(
                            page, portal_name=portal_name, candidate_email=candidate_email, _retried_verify=True
                        )
                logger.warning(f"Registration indicates account already exists on '{portal_name}' with a different password.")
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "reason": "ACCOUNT_EXISTS_PASSWORD_RESET_REQUIRED",
                    "portal": portal_name,
                }
            password_rejection_keywords = [
                "password does not meet",
                "password requirements",
                "password must contain",
                "password is too weak",
                "invalid password",
            ]
            if any(kw in body_text for kw in password_rejection_keywords):
                logger.warning(f"JOB_PORTAL_PASSWORD rejected by portal '{portal_name}' policy.")
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "reason": "PASSWORD_REJECTED_BY_PORTAL",
                    "portal": portal_name,
                }

            # 4. Check for security challenges / email verification code or verification link
            challenges = await self.form_inspector.detect_security_challenges(page)
            if "EMAIL_VERIFICATION_CODE" in challenges:
                if self.gmail_service.is_oauth_configured():
                    code = await self.gmail_service.fetch_latest_verification_code(
                        company_name=portal_name, candidate_email=candidate_email
                    )
                    filled = bool(code and len(code) == 8 and await self._fill_code(page, code))
                    if not filled and not _retried_verify:
                        verified = await self._complete_email_link_verification(
                            page, portal_name=portal_name, candidate_email=candidate_email
                        )
                        if verified:
                            return await self.login_candidate(
                                page, portal_name=portal_name, candidate_email=candidate_email, _retried_verify=True
                            )

                    if not filled:
                        return {
                            "status": "HUMAN_ACTION_REQUIRED",
                            "human_intervention_required": True,
                            "reason": "VERIFICATION_CODE_INPUT_NOT_FOUND" if code else "EMAIL_VERIFICATION_CODE_NOT_FOUND_OR_INVALID",
                            "portal": portal_name,
                        }
                else:
                    return {
                        "status": "HUMAN_ACTION_REQUIRED",
                        "human_intervention_required": True,
                        "reason": "GMAIL_OAUTH_UNCONFIGURED",
                        "portal": portal_name,
                    }

            # Check if any other challenge remains (CAPTCHA, MFA, SMS OTP)
            post_reg_challenges = await self.form_inspector.detect_security_challenges(page)
            if any(ch in post_reg_challenges for ch in ["CAPTCHA", "SMS_OTP", "AUTHENTICATOR_MFA", "SECURITY_KEY"]):
                return {
                    "status": "HUMAN_ACTION_REQUIRED",
                    "human_intervention_required": True,
                    "challenges": post_reg_challenges,
                    "portal": portal_name,
                }

            return {
                "status": "LOGGED_IN",
                "account_created": True,
                "session_preserved": True,
                "portal": portal_name,
            }

        except Exception as e:
            logger.error(f"Error during registration on '{portal_name}': {TextSanitizer.sanitize(str(e))}")
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": f"REGISTRATION_FAILED_{type(e).__name__}",
                "portal": portal_name,
            }

    async def handle_portal_auth_flow(
        self,
        page: Any,
        portal_name: str,
        candidate_email: str = "bitrasrinivaspavan@gmail.com",
    ) -> Dict[str, Any]:
        """
        Orchestrates portal account state detection and executes appropriate login/registration.
        If UNKNOWN (public job form or active session), no auth required.
        If LOGIN_REQUIRED or REGISTRATION_REQUIRED, verifies JOB_PORTAL_PASSWORD configuration first.
        """
        state = await self.detect_account_state(page)
        logger.info(f"Portal account state for '{portal_name}': {state}")

        if state in ("LOGGED_IN", "UNKNOWN"):
            return {
                "status": "LOGGED_IN",
                "action": "SESSION_ACTIVE_OR_PUBLIC_FORM",
                "session_preserved": True,
                "portal": portal_name,
            }

        # Candidate auth form is explicitly present on page
        if not self.credential_store.is_password_configured():
            logger.warning("Candidate login/registration required but JOB_PORTAL_PASSWORD is not configured.")
            return {
                "status": "HUMAN_ACTION_REQUIRED",
                "human_intervention_required": True,
                "reason": "JOB_PORTAL_PASSWORD_NOT_CONFIGURED",
                "portal": portal_name,
            }

        if state == "LOGIN_REQUIRED":
            return await self.login_candidate(page, portal_name=portal_name, candidate_email=candidate_email)
        elif state == "REGISTRATION_REQUIRED":
            return await self.register_candidate(page, portal_name=portal_name, candidate_email=candidate_email)
        else:
            return {
                "status": "LOGGED_IN",
                "action": "SESSION_ACTIVE_OR_PUBLIC_FORM",
                "session_preserved": True,
                "portal": portal_name,
            }

    async def _complete_email_link_verification(
        self, page: Any, portal_name: str, candidate_email: str
    ) -> bool:
        """
        Fetches a confirmation/verification link via Gmail OAuth, visits it to confirm
        the candidate account, and returns to the original application URL.
        """
        if not hasattr(self.gmail_service, "fetch_latest_verification_link"):
            return False
        verify_link = await self.gmail_service.fetch_latest_verification_link(
            company_name=portal_name, candidate_email=candidate_email
        )
        if not verify_link:
            return False

        logger.info(f"Completing email link verification for '{portal_name}'...")
        orig_url = getattr(page, "url", None)
        await page.goto(verify_link, wait_until="domcontentloaded", timeout=30000)
        if hasattr(page, "wait_for_load_state"):
            try:
                await page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
        if hasattr(page, "wait_for_timeout"):
            await page.wait_for_timeout(3000)
        if orig_url:
            await page.goto(orig_url, wait_until="domcontentloaded", timeout=30000)
            if hasattr(page, "wait_for_load_state"):
                try:
                    await page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
        return True

    def _get_portal_strategy(self, page: Any, portal_name: str) -> Dict[str, Any]:
        """Resolves platform-specific auth strategy from page URL or portal name."""
        page_url = str(getattr(page, "url", "") or "").lower()
        name_low = (portal_name or "").lower()
        if "myworkdayjobs.com" in page_url or "workday" in name_low:
            return PORTAL_AUTH_STRATEGIES["workday"]
        # Fallback: also allow Workday strategy when DOM carries Workday automation IDs
        return PORTAL_AUTH_STRATEGIES["workday"]

    async def _open_portal_login_form(self, page: Any, portal_name: str = "") -> None:
        """
        Clicks through multi-step portal sign-in triggers (when defined by strategy)
        so email/password inputs render.
        """
        try:
            strategy = self._get_portal_strategy(page, portal_name)
            for sel, wait_next_sel, wait_ms in strategy.get("pre_login_steps", ()):
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    await elem.click()
                    if wait_next_sel and hasattr(page, "wait_for_selector"):
                        try:
                            await page.wait_for_selector(wait_next_sel, timeout=8000)
                        except Exception:
                            pass
                    if hasattr(page, "wait_for_timeout"):
                        await page.wait_for_timeout(wait_ms)
        except Exception as e:
            logger.debug(f"Pre-login modal navigation skipped/partial: {TextSanitizer.sanitize(str(e))}")

    async def _get_page_body_text(self, page: Any) -> str:
        """Safely extracts lower-cased inner text from body element across Playwright and Mocks."""
        try:
            body_elem = await page.query_selector("body")
            if not body_elem:
                return ""
            raw_func = getattr(body_elem, "inner_text", None)
            if not raw_func:
                return ""
            val = raw_func() if callable(raw_func) else raw_func
            if hasattr(val, "__await__"):
                val = await val
            return str(val or "").lower()
        except Exception:
            return ""

    async def _fill_code(self, page: Any, code: str) -> bool:
        """
        Safely enters verification code into page input.
        """
        if not page or not code:
            return False
        selectors = [
            "input[name*='code']",
            "input[id*='code']",
            "input[placeholder*='code']",
            "input[autocomplete*='one-time-code']",
            "input[type='text'][maxlength='8']",
        ]
        for sel in selectors:
            elem = await page.query_selector(sel)
            if elem and await elem.is_visible():
                await elem.fill(code)
                await page.wait_for_timeout(500)
                return True
        return False
