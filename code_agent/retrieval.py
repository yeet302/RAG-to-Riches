"""Only the approved OpenTelemetry Demo repository; any existing Git ref is allowed.

All GitHub code references are resolved to immutable commit SHAs for attribution.
"""

import base64
import contextvars
import logging
import re
import requests
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import threading
import time
from azure.core.exceptions import AzureError
from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient
from .config import Settings, APPROVED_REPOSITORY
from .budget import azure_options, network_timeout, perform

log = logging.getLogger("code_agent")
# Same file types index_repo.py ingests, so the fallback sees what the index would.
_SOURCE_SUFFIXES = ('.java', '.py', '.go', '.ts', '.tsx', '.js', '.json', '.yaml', '.yml', '.md', '.proto', '.cs', '.rs')
_SKIP_PARTS = ('node_modules/', 'dist/', 'vendor/', 'package-lock.json')
_FALLBACK_MAX_FILES = 80
# After a search failure, skip Azure for this long instead of re-paying its timeout per call.
_SEARCH_RETRY_AFTER_SECONDS = 600


class CodeRetriever:
    def __init__(self, settings: Settings):
        if settings.repo != APPROVED_REPOSITORY:
            raise ValueError("Repository not approved")
        self.settings = settings
        self._immutable_cache = OrderedDict()
        self._cache_lock = threading.Lock()
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "User-Agent": "rag-to-riches-code-agent",
            }
        )
        if settings.github_token:
            self.session.headers["Authorization"] = f"Bearer {settings.github_token}"
        self.search = SearchClient(
            settings.search_endpoint, settings.search_index, DefaultAzureCredential()
        )
        self._search_down_until = 0.0

    def _get(self, endpoint, **kwargs):
        params = kwargs.get("params") or {}
        # Only commit-pinned trees and contents are stable enough to reuse.
        # Branch resolution, issues and other mutable responses stay uncached.
        immutable = (endpoint.startswith("git/trees/") and re.fullmatch(r"[0-9a-fA-F]{40}", endpoint.rsplit("/", 1)[-1])) or (
            endpoint.startswith("contents/") and re.fullmatch(r"[0-9a-fA-F]{40}", params.get("ref", "")))
        key = (endpoint, tuple(sorted(params.items())))
        if immutable:
            with self._cache_lock:
                if key in self._immutable_cache:
                    # Refresh recency, not freshness: this commit cannot change.
                    self._immutable_cache.move_to_end(key)
                    return self._immutable_cache[key]
        url = f"https://api.github.com/repos/{APPROVED_REPOSITORY}/{endpoint}".rstrip(
            "/"
        )
        r = perform("github.request", self.session.get, url,
                    timeout=network_timeout(self.settings.request_timeout_seconds), **kwargs)
        r.raise_for_status()
        result = r.json()
        if immutable:
            with self._cache_lock:
                self._immutable_cache[key] = result
                # Bound process memory while sharing verified immutable reads.
                if len(self._immutable_cache) > 64:
                    self._immutable_cache.popitem(last=False)
        return result

    def resolve_commit(self, ref=None):
        """Resolve branch, tag, or SHA to an immutable commit for a consistent investigation."""
        chosen = ref or self.settings.default_ref
        if not chosen:
            chosen = self._get("")["default_branch"]
        if (
            not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", chosen)
            or ".." in chosen
            or chosen.startswith(("/", "-"))
        ):
            raise ValueError("Invalid Git ref")
        if re.fullmatch(r"[0-9a-fA-F]{40}", chosen):
            # Tool calls already receive the investigation's pinned SHA. Their
            # actual GitHub reads verify it without another commits API request.
            return chosen.lower()
        return self._get("commits/" + chosen)["sha"]

    def list_repository_files(self, path_prefix="", limit=150, ref=None, contains=""):
        if (
            path_prefix.startswith("/")
            or ".." in path_prefix.split("/")
            or "\\" in path_prefix
        ):
            raise ValueError("Invalid path prefix")
        needle = (contains or "").strip().lower()
        sha = self.resolve_commit(ref)
        tree = self._get("git/trees/" + sha, params={"recursive": 1})
        # Filter BEFORE applying the limit so a keyword can reach files deep in the tree.
        paths = [
            x["path"]
            for x in tree.get("tree", [])
            if x.get("type") == "blob"
            and x.get("path", "").startswith(path_prefix)
            and (not needle or needle in x["path"].lower())
        ]
        limit = max(1, min(500, int(limit)))
        return {
            "files": paths[:limit],
            "total_matching": len(paths),
            "truncated": bool(tree.get("truncated")) or len(paths) > limit,
            "commit": sha,
        }

    def search_code(self, query, top=6, ref=None):
        sha = self.resolve_commit(ref)
        top = max(1, min(10, int(top)))
        if time.monotonic() < self._search_down_until:
            return self._scan_github(query, top, sha)
        # Filter IN Azure, not after top-K. Each hit includes its source revision.
        options = azure_options(self.settings.request_timeout_seconds)
        options["connection_timeout"] = min(options["connection_timeout"], 5)
        try:
            hits = self.search.search(
                search_text=query,
                top=top,
                filter=f"commit eq '{sha}'",
                select=["path", "start_line", "end_line", "content", "commit"],
                **options,
            )
            return [
                {
                    "path": h["path"],
                    "start_line": h["start_line"],
                    "end_line": h["end_line"],
                    "content": h["content"][:5000],
                    "commit": h["commit"],
                }
                for h in hits
            ]
        except AzureError as exc:
            # Missing index, denied access or unreachable service: scan GitHub at the same commit.
            log.warning("search index unavailable (%s); using GitHub content scan", type(exc).__name__)
            self._search_down_until = time.monotonic() + _SEARCH_RETRY_AFTER_SECONDS
            return self._scan_github(query, top, sha)

    def _scan_github(self, query, top, sha):
        phrase = query.strip().lower()
        terms = {t for t in re.findall(r"[a-z0-9]+", phrase) if len(t) >= 3}
        if not terms:
            return []
        tree = self._get("git/trees/" + sha, params={"recursive": 1})
        scored = []
        for item in tree.get("tree", []):
            path = item.get("path", "")
            if (item.get("type") != "blob" or not path.endswith(_SOURCE_SUFFIXES)
                    or item.get("size", 0) > 150000 or any(p in path for p in _SKIP_PARTS)):
                continue
            score = sum(t in path.lower() for t in terms)
            if score:
                scored.append((score, path))
        scored.sort(key=lambda s: -s[0])
        candidates = [p for _, p in scored[:_FALLBACK_MAX_FILES]]

        def fetch(path):
            obj = self._get("contents/" + path, params={"ref": sha})
            return path, base64.b64decode(obj.get("content", "")).decode("utf-8", "replace").splitlines()

        with ThreadPoolExecutor(max_workers=8) as pool:
            # Copy the caller's context so each fetch keeps the investigation deadline.
            futures = [pool.submit(contextvars.copy_context().run, fetch, p) for p in candidates]
            files = [f.result() for f in futures]

        ranked = []
        for path, lines in files:
            best = None
            for i, line in enumerate(lines):
                low = line.lower()
                hit = (2 if phrase in low else 0) + sum(t in low for t in terms)
                if hit and (best is None or hit > best[0]):
                    best = (hit, i)
            if best:
                ranked.append((best[0], path, lines, best[1]))
        ranked.sort(key=lambda r: -r[0])
        results = []
        for _, path, lines, i in ranked[:top]:
            lo, hi = max(0, i - 20), min(len(lines), i + 40)
            results.append({
                "path": path,
                "start_line": lo + 1,
                "end_line": hi,
                "content": "\n".join(f"{n + 1}: {lines[n]}" for n in range(lo, hi))[:5000],
                "commit": sha,
            })
        return results

    def read_source(self, path, start_line=1, end_line=180, ref=None):
        if not path or path.startswith("/") or "\\" in path or ".." in path.split("/"):
            raise ValueError("Invalid repository path")
        lo, hi = int(start_line), int(end_line)
        if lo < 1 or hi < lo or hi - lo > 200:
            raise ValueError("Invalid line range")
        sha = self.resolve_commit(ref)
        obj = self._get("contents/" + path, params={"ref": sha})
        if not isinstance(obj, dict) or obj.get("type") != "file":
            raise ValueError("Not a source file")
        if obj.get("size", 0) > 400000:
            raise ValueError("Source file too large")
        lines = base64.b64decode(obj["content"]).decode("utf-8", "replace").splitlines()
        out = [
            {"line": i + 1, "text": lines[i]}
            for i in range(lo - 1, min(hi, len(lines)))
        ]
        return {
            "path": path,
            "commit": sha,
            "lines": out,
            "url": self.url(path, lo, min(hi, len(lines)), sha),
        }

    def get_issue(self, number):
        obj = self._get("issues/" + str(int(number)))
        return {
            "number": obj["number"],
            "title": obj["title"],
            "body": (obj.get("body") or "")[:8000],
            "url": obj["html_url"],
        }

    def url(self, path, start, end, commit):
        return f"https://github.com/{APPROVED_REPOSITORY}/blob/{commit}/{path}#L{start}-L{end}"
