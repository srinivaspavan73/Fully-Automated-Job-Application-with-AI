"""
AI Usage Budget Manager
Tracks LLM API call volume, token counts, and estimated cost against strict budget limits.
Prioritizes deterministic logic for normalization, deduplication, and Truth Base lookups to enforce AI_BUDGET_OVERRUNS = 0.
"""

from typing import Dict, Any, Tuple


class AIBudgetManager:
    def __init__(self, max_daily_calls: int = 500, max_token_budget: int = 1_000_000):
        self.max_daily_calls = max_daily_calls
        self.max_token_budget = max_token_budget
        
        self.used_calls: int = 0
        self.used_tokens: int = 0
        
        self.metrics = {
            "TOTAL_CALLS_REQUESTED": 0,
            "CALLS_APPROVED": 0,
            "CALLS_AVOIDED_DETERMINISTIC": 0,
            "AI_BUDGET_OVERRUNS": 0,
        }

    def request_llm_execution(self, task_type: str, estimated_tokens: int = 1000) -> Tuple[bool, str]:
        """
        Evaluates whether an LLM call is required and within budget limits.
        If task can be handled deterministically (e.g. normalization, dedup, exact truth lookup), returns False.
        """
        self.metrics["TOTAL_CALLS_REQUESTED"] += 1

        # Check if task is deterministic
        deterministic_tasks = ["NORMALIZATION", "DEDUPLICATION", "TRUTH_BASE_EXACT_MATCH", "URL_PARSING"]
        if task_type.upper() in deterministic_tasks:
            self.metrics["CALLS_AVOIDED_DETERMINISTIC"] += 1
            return False, "AVOIDED_DETERMINISTIC_AVAILABLE"

        # Check budget overrun
        if self.used_calls >= self.max_daily_calls or (self.used_tokens + estimated_tokens) > self.max_token_budget:
            self.metrics["AI_BUDGET_OVERRUNS"] += 1
            return False, "BUDGET_EXCEEDED"

        # Approve LLM call
        self.used_calls += 1
        self.used_tokens += estimated_tokens
        self.metrics["CALLS_APPROVED"] += 1
        return True, "APPROVED"

    def record_usage(self, actual_tokens: int):
        self.used_tokens += actual_tokens
