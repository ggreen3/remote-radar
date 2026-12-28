"""Working Nomads jobs API client.

Reverse-engineered from the Working Nomads jobs page (/jobsapi/_search).
No authentication required.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests


# --- .env loader (no external dependency) ---
def _load_dotenv(path: str) -> None:
    """Load KEY=VALUE pairs from a .env file into os.environ (if not already set)."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            # Environment variables override .env values only if already set.
            if key and key not in os.environ:
                os.environ[key] = value


_HERE = os.path.dirname(os.path.abspath(__file__))
_load_dotenv(os.path.join(_HERE, ".env"))


DEFAULT_BASE_URL = "https://www.workingnomads.com"
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100

# Known category names as used by the site (category_name.raw)
CATEGORIES = [
    "Administration",
    "Consulting",
    "Customer Success",
    "Design",
    "Development",
    "Education",
    "Finance",
    "Healthcare",
    "Human Resources",
    "Legal",
    "Management",
    "Marketing",
    "Sales",
    "System Administration",
    "Writing",
]

POSITION_TYPES = {
    "full-time": "ft",
    "part-time": "pt",
    "contract": "fr",
    "freelance": "fr",
}

EXPERIENCE_LEVELS = {
    "entry": "ENTRY_LEVEL",
    "entry-level": "ENTRY_LEVEL",
    "mid": "MID_LEVEL",
    "mid-level": "MID_LEVEL",
    "senior": "SENIOR_LEVEL",
    "senior-level": "SENIOR_LEVEL",
    "management": "MANAGEMENT",
    "executive": "EXECUTIVE",
}


def _escape_query_string(value: str) -> str:
    """Escape characters that have special meaning in Elasticsearch query_string."""
    # Mirrors the site's escapeSpecialChars (escapes backslash and double quote).
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _build_search_query(keyword: Optional[str]) -> Optional[Dict[str, Any]]:
    """Build the query clause for a keyword search.

    The site builds a query_string over title^2, description, company.
    - Plain terms are quoted.
    - Terms containing ' AND ' are split and joined with AND inside parentheses.
    - Terms prefixed with 'title:' search only the title field.
    """
    if not keyword or not keyword.strip():
        return None

    # Support comma-separated keywords as OR terms (common convenience).
    # Also accept a single keyword/phrase as-is.
    raw_parts = [p.strip() for p in keyword.split(",") if p.strip()]
    if not raw_parts:
        return None

    title_parts: List[str] = []
    general_parts: List[str] = []

    for part in raw_parts:
        if part.lower().startswith("title:"):
            title_value = part[6:].strip().lower()
            if title_value:
                title_parts.append('"' + _escape_query_string(title_value) + '"')
            continue

        if " AND " in part.upper():
            # Preserve the user's AND structure but normalize the operator.
            # Split on AND (case-insensitive) while keeping tokens.
            import re

            tokens = [t.strip() for t in re.split(r"\s+AND\s+", part, flags=re.IGNORECASE) if t.strip()]
            if tokens:
                and_clause = "(" + " AND ".join('"' + _escape_query_string(t) + '"' for t in tokens) + ")"
                general_parts.append(and_clause)
        else:
            general_parts.append('"' + _escape_query_string(part) + '"')

    queries: List[Dict[str, Any]] = []
    if general_parts:
        queries.append(
            {
                "query_string": {
                    "query": " OR ".join(general_parts),
                    "fields": ["title^2", "description", "company"],
                }
            }
        )
    if title_parts:
        queries.append(
            {
                "query_string": {
                    "query": " OR ".join(title_parts),
                    "fields": ["title^2"],
                }
            }
        )

    if not queries:
        return None
    if len(queries) == 1:
        return {"bool": {"must": queries[0]}}
    return {"bool": {"should": queries, "minimum_should_match": 1}}


@dataclass
class Job:
    """Normalized job record returned by the client."""

    id: int
    title: str
    company: str
    category: str
    locations: List[str]
    tags: List[str]
    published_date: str
    job_url: str
    slug: str = ""
    position_type: str = ""
    experience_level: str = ""
    salary_range: str = ""
    location_base: str = ""
    description: str = ""
    apply_url: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class WorkingNomadsError(RuntimeError):
    """Raised when the Working Nomads API returns an error response."""


class WorkingNomadsClient:
    """Client for the Working Nomads internal jobs search API.

    This uses the same endpoint the website uses: POST /jobsapi/_search.
    No authentication is required.
    """

    SOURCE_FIELDS = [
        "company",
        "company_slug",
        "category_name",
        "locations",
        "location_base",
        "salary_range",
        "salary_range_short",
        "number_of_applicants",
        "instructions",
        "id",
        "external_id",
        "slug",
        "title",
        "pub_date",
        "tags",
        "source",
        "apply_option",
        "apply_email",
        "apply_email_subject",
        "apply_url",
        "premium",
        "expired",
        "position_type",
        "annual_salary_usd",
        "experience_level",
    ]

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: int = 30,
        session: Optional[requests.Session] = None,
    ) -> None:
        env_base = os.environ.get("WORKINGNOMADS_BASE_URL", "").strip()
        self.base_url = (base_url or env_base or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json;charset=UTF-8",
                "Origin": self.base_url,
                "Referer": self.base_url + "/jobs",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
            }
        )

    def _post(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = urljoin(self.base_url + "/", path.lstrip("/"))
        resp = self.session.post(url, json=payload, timeout=self.timeout)
        if resp.status_code >= 400:
            raise WorkingNomadsError(
                f"HTTP {resp.status_code} for {url}: {resp.text[:500]}"
            )
        try:
            return resp.json()
        except ValueError as exc:
            raise WorkingNomadsError(f"Invalid JSON response from {url}") from exc

    def _build_payload(
        self,
        *,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        categories: Optional[List[str]] = None,
        location: Optional[str] = None,
        locations: Optional[List[str]] = None,
        position_type: Optional[str] = None,
        experience_level: Optional[str] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        sort: str = "date",
        include_description: bool = False,
    ) -> Dict[str, Any]:
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be between 1 and {MAX_PAGE_SIZE}")

        source = list(self.SOURCE_FIELDS)
        if include_description:
            source.append("description")

        payload: Dict[str, Any] = {
            "track_total_hits": True,
            "from": (page - 1) * page_size,
            "size": page_size,
            "_source": source,
            "sort": self._build_sort(sort=sort, has_keyword=bool(keyword)),
        }

        query: Dict[str, Any] = {"bool": {}}

        search_query = _build_search_query(keyword)
        if search_query:
            # The site puts the query_string clause under bool.must
            if "bool" in search_query and "must" in search_query["bool"]:
                query["bool"]["must"] = search_query["bool"]["must"]
            else:
                query["bool"]["must"] = search_query
            payload["min_score"] = 2

        filters: List[Dict[str, Any]] = []

        cat_values: List[str] = []
        if category:
            cat_values.append(category)
        if categories:
            cat_values.extend(categories)
        cat_values = [c.strip() for c in cat_values if c and c.strip()]
        if cat_values:
            filters.append({"terms": {"category_name.raw": cat_values}})

        loc_values: List[str] = []
        if location:
            loc_values.append(location)
        if locations:
            loc_values.extend(locations)
        loc_values = [l.strip() for l in loc_values if l and l.strip()]
        if loc_values:
            filters.append({"terms": {"locations": loc_values}})

        if position_type:
            pt = POSITION_TYPES.get(position_type.strip().lower(), position_type.strip())
            filters.append({"terms": {"position_type": [pt]}})

        if experience_level:
            el = EXPERIENCE_LEVELS.get(
                experience_level.strip().lower(), experience_level.strip()
            )
            filters.append({"terms": {"experience_level": [el]}})

        if filters:
            query["bool"]["filter"] = filters

        if query["bool"]:
            payload["query"] = query

        return payload

    @staticmethod
    def _build_sort(*, sort: str, has_keyword: bool) -> List[Dict[str, Any]]:
        sort_key = (sort or "date").strip().lower()
        # The public site puts premium first for non-subscribers. We mirror that
        # default behavior to match what the site returns.
        if sort_key in ("relevance", "relevant", "score") and has_keyword:
            return [
                {"premium": {"order": "desc"}},
                {"_score": {"order": "desc"}},
                {"pub_date": {"order": "desc"}},
            ]
        # Default: newest first (premium still pinned first like the site).
        return [
            {"premium": {"order": "desc"}},
            {"pub_date": {"order": "desc"}},
        ]

    @staticmethod
    def _normalize_job(source: Dict[str, Any]) -> Job:
        slug = source.get("slug") or ""
        job_url = f"https://www.workingnomads.com/jobs/{slug}" if slug else ""
        locations = source.get("locations") or []
        if not isinstance(locations, list):
            locations = [str(locations)]
        tags = source.get("tags") or []
        if not isinstance(tags, list):
            tags = [str(tags)]
        return Job(
            id=int(source.get("id") or 0),
            title=source.get("title") or "",
            company=source.get("company") or "",
            category=source.get("category_name") or "",
            locations=[str(x) for x in locations],
            tags=[str(x) for x in tags],
            published_date=source.get("pub_date") or "",
            job_url=job_url,
            slug=slug,
            position_type=source.get("position_type") or "",
            experience_level=source.get("experience_level") or "",
            salary_range=source.get("salary_range") or "",
            location_base=source.get("location_base") or "",
            description=source.get("description") or "",
            apply_url=source.get("apply_url") or "",
        )

    def search_jobs(
        self,
        *,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        location: Optional[str] = None,
        position_type: Optional[str] = None,
        experience_level: Optional[str] = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        sort: str = "date",
        include_description: bool = False,
    ) -> Dict[str, Any]:
        """Search jobs and return a normalized result.

        Args:
            keyword: Search term (matches title, description, company). Supports
                comma-separated terms and 'title:' prefix (e.g. 'title:python').
            category: Category name (e.g. 'Development', 'Marketing'). See CATEGORIES.
            location: Location filter (e.g. 'USA', 'Europe', 'Anywhere').
            position_type: 'full-time', 'part-time', 'contract'/'freelance'.
            experience_level: 'entry', 'mid', 'senior', 'management', 'executive'.
            page: 1-based page number.
            page_size: Results per page (1-100). The site uses 50 by default.
            sort: 'date' (default) or 'relevance' (only meaningful with keyword).
            include_description: Include full HTML description in results.

        Returns:
            Dict with keys: total, page, page_size, pages, jobs (list of dicts).
        """
        payload = self._build_payload(
            keyword=keyword,
            category=category,
            location=location,
            position_type=position_type,
            experience_level=experience_level,
            page=page,
            page_size=page_size,
            sort=sort,
            include_description=include_description,
        )
        data = self._post("/jobsapi/_search", payload)
        hits = data.get("hits", {})
        total_info = hits.get("total", {})
        total = total_info.get("value", 0) if isinstance(total_info, dict) else int(total_info or 0)
        raw_hits = hits.get("hits", []) or []
        jobs = [self._normalize_job(h.get("_source", {})).to_dict() for h in raw_hits]
        pages = (total + page_size - 1) // page_size if page_size else 0
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
            "count": len(jobs),
            "jobs": jobs,
        }

    def iter_jobs(
        self,
        *,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        location: Optional[str] = None,
        position_type: Optional[str] = None,
        experience_level: Optional[str] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        sort: str = "date",
        include_description: bool = False,
        max_pages: Optional[int] = None,
    ):
        """Yield jobs across pages until exhausted or max_pages reached."""
        page = 1
        while True:
            if max_pages is not None and page > max_pages:
                return
            result = self.search_jobs(
                keyword=keyword,
                category=category,
                location=location,
                position_type=position_type,
                experience_level=experience_level,
                page=page,
                page_size=page_size,
                sort=sort,
                include_description=include_description,
            )
            jobs = result.get("jobs", [])
            if not jobs:
                return
            for job in jobs:
                yield job
            if page >= result.get("pages", 0):
                return
            page += 1


def _print_job(job: Dict[str, Any]) -> None:
    locs = ", ".join(job.get("locations") or [])
    tags = ", ".join(job.get("tags") or [])
    print(f"- {job.get('title')} | {job.get('company')} | {job.get('category')}")
    print(f"  Locations: {locs}")
    print(f"  Tags: {tags}")
    print(f"  Published: {job.get('published_date')}")
    print(f"  URL: {job.get('job_url')}")


def main() -> None:
    """Example usage: search remote jobs by keyword/category with pagination."""
    client = WorkingNomadsClient()

    print("=== Example 1: Search by keyword 'python' (page 1) ===")
    result = client.search_jobs(keyword="python", page=1, page_size=10, sort="relevance")
    print(f"Total matches: {result['total']} (showing {result['count']} on page {result['page']}/{result['pages']})")
    for job in result["jobs"][:5]:
        _print_job(job)

    print("\n=== Example 2: Category + keyword (Development, 'python') ===")
    result = client.search_jobs(keyword="python", category="Development", page=1, page_size=5)
    print(f"Total matches: {result['total']}")
    for job in result["jobs"][:5]:
        _print_job(job)

    print("\n=== Example 3: Paginate through results (first 2 pages) ===")
    count = 0
    for job in client.iter_jobs(keyword="python", category="Development", page_size=5, max_pages=2):
        count += 1
        print(f"{count:>2}. {job['title']} @ {job['company']}")
    print(f"Fetched {count} jobs across up to 2 pages.")


if __name__ == "__main__":
    main()
