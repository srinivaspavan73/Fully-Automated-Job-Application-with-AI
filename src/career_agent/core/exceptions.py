"""
Custom Core Exceptions for Career Agent.
Includes Safety Policy Exceptions for Strict Automation Safeguards.
"""

class CareerAgentException(Exception):
    """Base exception for Career Agent runtime errors."""
    pass


class SafetyPolicyViolationError(CareerAgentException):
    """
    Raised when an operation violates strict safety policy rules,
    such as attempting to type UNKNOWN values, bypassing CAPTCHA, or substituting invalid artifacts.
    """
    def __init__(self, message: str, details: dict = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}
