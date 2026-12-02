"""Step 24: dependency checking. Deterministic, no model.

New packages are read from the diff of requirements files, pyproject.toml and lock
files. Each is checked against PyPI (exists? how old? how many downloads?) and
against a list of popular names to catch near-typos (typosquatting / hallucinated
package names).
"""

from __future__ import annotations

import re
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import httpx

from ..schemas import Finding, Severity

CHECKER = "dependencies"
REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
NEW_PACKAGE_DAYS = 90
MAX_LOOKUPS = 25
LOOKUP_DEADLINE_S = 60
LOW_DOWNLOADS = 1000  # per month


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _from_requirement_line(line: str) -> str | None:
    line = line.split("#", 1)[0].strip()
    if not line or line.startswith(("-", "git+", "http://", "https://", ".", "/")):
        return None
    m = REQ_NAME.match(line)
    return normalize(m.group(1)) if m else None


def parse_dependency_file(path: str, text: str) -> set[str]:
    name = path.rsplit("/", 1)[-1]
    out: set[str] = set()
    try:
        if name.endswith(".txt") and "requirements" in name:
            for line in text.splitlines():
                if (n := _from_requirement_line(line)) is not None:
                    out.add(n)
        elif name == "pyproject.toml":
            data = tomllib.loads(text)
            project = data.get("project", {})
            for dep in project.get("dependencies", []) or []:
                if (n := _from_requirement_line(dep)) is not None:
                    out.add(n)
            for deps in (project.get("optional-dependencies") or {}).values():
                for dep in deps:
                    if (n := _from_requirement_line(dep)) is not None:
                        out.add(n)
            for group in (data.get("dependency-groups") or {}).values():
                for dep in group:
                    if isinstance(dep, str) and (n := _from_requirement_line(dep)) is not None:
                        out.add(n)
            poetry = data.get("tool", {}).get("poetry", {})
            for key in poetry.get("dependencies", {}) or {}:
                if key.lower() != "python":
                    out.add(normalize(key))
        elif name in {"poetry.lock", "uv.lock", "pdm.lock"}:
            data = tomllib.loads(text)
            for pkg in data.get("package", []) or []:
                if "name" in pkg:
                    out.add(normalize(pkg["name"]))
        elif name == "Pipfile":
            data = tomllib.loads(text)
            for section in ("packages", "dev-packages"):
                out |= {normalize(k) for k in (data.get(section) or {})}
    except (tomllib.TOMLDecodeError, AttributeError, TypeError):
        return out
    return out


def is_dependency_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (name.endswith(".txt") and "requirements" in name) or name in {
        "pyproject.toml", "poetry.lock", "uv.lock", "pdm.lock", "Pipfile",
    }


def collect(files: dict[str, str]) -> set[str]:
    out: set[str] = set()
    for path, text in files.items():
        if is_dependency_file(path):
            out |= parse_dependency_file(path, text)
    return out


def declared_packages(root: Path) -> set[str]:
    files = {}
    for pattern in ("requirements*.txt", "pyproject.toml", "Pipfile"):
        for p in root.glob(pattern):
            files[p.name] = p.read_text(encoding="utf-8", errors="replace")
    return collect(files)


def popular_packages() -> set[str]:
    text = resources.files("blindcheck.data").joinpath("popular_packages.txt").read_text()
    return {normalize(ln) for ln in text.splitlines() if ln.strip() and not ln.startswith("#")}


def damerau_levenshtein(a: str, b: str) -> int:
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


MIN_TYPO_LENGTH = 5  # short names (rq/arq, yq) are too close to each other to judge


def near_typo(name: str, popular: set[str]) -> str | None:
    if name in popular or len(name) < MIN_TYPO_LENGTH:
        return None
    limit = 1 if len(name) < 8 else 2
    best = None
    for p in popular:
        if abs(len(p) - len(name)) > limit:
            continue
        if name.replace("-", "") == p.replace("-", ""):
            return p  # e.g. "python-dateutil" vs "pythondateutil"
        dist = damerau_levenshtein(name, p)
        if dist <= limit and (best is None or dist < best[0]):
            best = (dist, p)
    return best[1] if best else None


@dataclass
class PackageInfo:
    exists: bool
    first_release: datetime | None = None
    monthly_downloads: int | None = None


class PyPIClient:
    def __init__(self, http: httpx.Client | None = None, timeout: float = 10.0):
        self.http = http or httpx.Client(timeout=timeout, headers={"User-Agent": "blindcheck-dependency-check"})

    def lookup(self, name: str) -> PackageInfo | None:
        """None means 'could not check' (network problem), never 'bad'."""
        try:
            r = self.http.get(f"https://pypi.org/pypi/{name}/json")
            if r.status_code == 404:
                return PackageInfo(exists=False)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError):
            return None
        uploads = [
            f.get("upload_time_iso_8601")
            for files in (data.get("releases") or {}).values()
            for f in files
            if f.get("upload_time_iso_8601")
        ]
        first = None
        if uploads:
            first = min(datetime.fromisoformat(u.replace("Z", "+00:00")) for u in uploads)
        downloads = None
        try:
            s = self.http.get(f"https://pypistats.org/api/packages/{name}/recent")
            if s.status_code == 200:
                downloads = int(s.json().get("data", {}).get("last_month", 0))
        except (httpx.HTTPError, ValueError):
            pass
        return PackageInfo(exists=True, first_release=first, monthly_downloads=downloads)


def _established(info: PackageInfo) -> bool:
    old = info.first_release is not None and (datetime.now(UTC) - info.first_release).days > 365
    return old and (info.monthly_downloads or 0) >= 100_000


def check_dependencies(
    base_files: dict[str, str], pr_files: dict[str, str], pypi: PyPIClient | None = None, offline: bool = False
) -> list[Finding]:
    # Direct dependencies only: lock files list every transitive package, which the PR author did not choose.
    direct = {p: t for p, t in pr_files.items() if not p.endswith(".lock")}
    direct_base = {p: t for p, t in base_files.items() if not p.endswith(".lock")}
    added = sorted(collect(direct) - collect(direct_base))
    if not added:
        return []
    popular = popular_packages()
    findings: list[Finding] = []
    pypi = pypi or (None if offline else PyPIClient())
    to_look_up = [] if offline or pypi is None else [n for n in added if n not in popular][:MAX_LOOKUPS]
    infos: dict[str, PackageInfo | None] = {}
    if to_look_up and pypi is not None:
        pool = ThreadPoolExecutor(max_workers=8)
        futures = {pool.submit(pypi.lookup, n): n for n in to_look_up}
        try:
            for fut in as_completed(futures, timeout=LOOKUP_DEADLINE_S):
                infos[futures[fut]] = fut.result()
        except TimeoutError:
            pass  # whatever did not answer in time is reported as "could not check"
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    for name in added:
        info = infos.get(name)
        typo = near_typo(name, popular)
        if typo and info and info.exists and _established(info):
            typo = None  # an old, widely used package is not a typosquat (e.g. httpx2, pyaml)
        if typo:
            findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, title=f"`{name}` looks like a typo of `{typo}`",
                detail="Near-miss names of popular packages are a common typosquatting and hallucination pattern.",
                agent_instruction=f"You added the dependency `{name}`. Did you mean `{typo}`? Fix the name or explain why.",
            ))
        if offline or name in popular:
            continue
        if name not in to_look_up:
            findings.append(Finding(checker=CHECKER, severity=Severity.INFO,
                                    title=f"`{name}` not checked on PyPI (lookup limit reached)"))
            continue
        if info is None:
            findings.append(Finding(checker=CHECKER, severity=Severity.INFO,
                                    title=f"Could not check `{name}` on PyPI"))
            continue
        if not info.exists:
            findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, title=f"`{name}` does not exist on PyPI",
                detail="It may be a private package, or a hallucinated name.",
                agent_instruction=f"The package `{name}` does not exist on PyPI. Remove it or use the correct package.",
            ))
            continue
        notes = []
        if info.first_release:
            age = (datetime.now(UTC) - info.first_release).days
            if age < NEW_PACKAGE_DAYS:
                notes.append(f"first released {age} days ago")
        if info.monthly_downloads is not None and info.monthly_downloads < LOW_DOWNLOADS:
            notes.append(f"{info.monthly_downloads} downloads last month")
        if notes:
            findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, title=f"`{name}` is new or rarely used",
                detail="; ".join(notes),
            ))
    return findings
