"""
Company Catalog Engine
Ingests company catalog datasets (e.g. storage/hyderabad_it_companies.csv) dynamically
and tracks health, circuit states, scan history, and portal attributes across thousands of companies.
"""

import os
import csv
import json
import hashlib
from typing import Dict, List, Any, Optional
from datetime import datetime, timezone


class CompanyCatalogEngine:
    def __init__(self, catalog_path: Optional[str] = None):
        self.catalog_path = catalog_path or os.path.join("storage", "hyderabad_it_companies.csv")
        self.companies: Dict[str, Dict[str, Any]] = {}
        self.raw_row_count: int = 0
        self.unique_company_count: int = 0
        self.csv_sha256: str = ""
        
        if os.path.exists(self.catalog_path):
            self.load_catalog(self.catalog_path)

    def load_catalog(self, path: str) -> Dict[str, Any]:
        """Loads and normalizes company catalog from CSV without modifying the source file."""
        if not os.path.exists(path):
            raise FileNotFoundError(f"Company catalog file not found at: {path}")

        # Compute SHA256 of source file
        with open(path, "rb") as f:
            self.csv_sha256 = hashlib.sha256(f.read()).hexdigest()

        rows = []
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader):
                rows.append((idx + 1, row))

        self.raw_row_count = len(rows)
        unique_names = set()
        self.companies.clear()

        for orig_idx, r in rows:
            raw_name = (r.get("Company Name") or r.get("company_name") or r.get("name") or "").strip()
            if not raw_name:
                continue

            unique_names.add(raw_name.lower())
            
            company_id = f"comp_{hashlib.sha256(raw_name.lower().encode('utf-8')).hexdigest()[:12]}"
            careers_url = (r.get("Careers URL") or r.get("careers_url") or r.get("Website") or r.get("website") or "").strip()

            # Infer ATS platform if url contains known markers
            ats_platform = "unknown"
            careers_lower = careers_url.lower()
            if "ashbyhq.com" in careers_lower:
                ats_platform = "ashby"
            elif "greenhouse.io" in careers_lower:
                ats_platform = "greenhouse"
            elif "lever.co" in careers_lower:
                ats_platform = "lever"
            elif "myworkdayjobs.com" in careers_lower:
                ats_platform = "workday"

            company_entry = {
                "company_id": company_id,
                "orig_row_num": orig_idx,
                "company_name": raw_name,
                "domain": (r.get("Domain") or r.get("domain") or "").strip(),
                "locality": (r.get("Locality") or r.get("locality") or "").strip(),
                "tech_park": (r.get("Tech Park") or r.get("tech_park") or "").strip(),
                "sector_category": (r.get("Sector Category") or r.get("sector_category") or "").strip(),
                "sub_sectors": (r.get("Sub Sectors") or r.get("sub_sectors") or "").strip(),
                "website": (r.get("Website") or r.get("website") or "").strip(),
                "careers_url": careers_url,
                "ats_platform": ats_platform,
                "tenant_id": company_id,
                "portal_health": "HEALTHY",
                "circuit_state": "CLOSED",
                "failure_count": 0,
                "total_scans": 0,
                "successful_scans": 0,
                "last_scan_at": None,
                "next_scan_at": datetime.now(timezone.utc).isoformat(),
                "jobs_discovered_count": 0,
            }

            self.companies[company_id] = company_entry

        self.unique_company_count = len(unique_names)
        return {
            "csv_path": path,
            "csv_sha256": self.csv_sha256,
            "raw_row_count": self.raw_row_count,
            "unique_company_count": self.unique_company_count,
            "ingested_company_entries": len(self.companies)
        }

    def get_company(self, company_id: str) -> Optional[Dict[str, Any]]:
        return self.companies.get(company_id)

    def list_companies(self, limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
        items = list(self.companies.values())
        if limit is not None:
            return items[offset:offset + limit]
        return items[offset:]

    def update_company_health(self, company_id: str, health: str, circuit_state: str, increment_failure: bool = False):
        if company_id in self.companies:
            comp = self.companies[company_id]
            comp["portal_health"] = health
            comp["circuit_state"] = circuit_state
            if increment_failure:
                comp["failure_count"] += 1
            comp["last_scan_at"] = datetime.now(timezone.utc).isoformat()

    def record_scan_success(self, company_id: str, jobs_found: int):
        if company_id in self.companies:
            comp = self.companies[company_id]
            comp["total_scans"] += 1
            comp["successful_scans"] += 1
            comp["failure_count"] = 0
            comp["portal_health"] = "HEALTHY"
            comp["circuit_state"] = "CLOSED"
            comp["jobs_discovered_count"] += jobs_found
            comp["last_scan_at"] = datetime.now(timezone.utc).isoformat()
