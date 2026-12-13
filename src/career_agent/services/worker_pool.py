"""
Scale Worker Pool Engine for processing batch company discovery scans.
Manages concurrent async task queues within memory and rate-limit budgets.
"""

from typing import List, Dict, Any, Callable, Awaitable
import asyncio
import logging
from career_agent.services.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class BatchWorkerPool:
    """
    Manages bounded concurrency for batch operations across company portals.
    """

    def __init__(self, max_concurrent_workers: int = 10):
        self.max_concurrent_workers = max_concurrent_workers
        self._semaphore = asyncio.Semaphore(max_concurrent_workers)

    async def execute_batch(
        self,
        items: List[Any],
        task_func: Callable[[Any], Awaitable[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        """
        Executes an async task function over a list of items with bounded concurrency.
        """
        results: List[Dict[str, Any]] = []

        async def worker_wrapper(item: Any) -> Dict[str, Any]:
            async with self._semaphore:
                domain = getattr(item, "domain", "default")
                cleared = await rate_limiter.acquire(domain)
                if not cleared:
                    return {"item": str(item), "status": "SKIPPED_CIRCUIT_OPEN", "jobs_found": 0}

                try:
                    res = await task_func(item)
                    rate_limiter.report_result(domain, 200)
                    return res
                except Exception as e:
                    logger.error(f"Worker task error for {domain}: {e}")
                    rate_limiter.report_result(domain, 500)
                    return {"item": str(item), "status": "FAILED", "error": str(e), "jobs_found": 0}

        tasks = [worker_wrapper(item) for item in items]
        results = await asyncio.gather(*tasks, return_exceptions=False)
        return results
