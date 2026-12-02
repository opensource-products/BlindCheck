import httpx

from blindcheck.checkers.deps import (
    PyPIClient,
    check_dependencies,
    collect,
    near_typo,
    parse_dependency_file,
    popular_packages,
)


def test_parsers():
    assert parse_dependency_file("requirements.txt", "Requests>=2\n# c\n-r other.txt\nfoo_bar==1 ; python_version>'3'\n") == {
        "requests", "foo-bar"}
    toml = '[project]\ndependencies = ["httpx>=0.27", "pydantic"]\n[project.optional-dependencies]\ndev = ["pytest"]\n'
    assert parse_dependency_file("pyproject.toml", toml) == {"httpx", "pydantic", "pytest"}
    lock = '[[package]]\nname = "Flask"\nversion = "3"\n'
    assert parse_dependency_file("poetry.lock", lock) == {"flask"}
    assert parse_dependency_file("pyproject.toml", "not = [toml") == set()
    assert collect({"README.md": "requests"}) == set()


def test_typosquat_detection():
    popular = popular_packages()
    assert near_typo("reqeusts", popular) == "requests"
    assert near_typo("python-dateutils", popular) == "python-dateutil"
    assert near_typo("requests", popular) is None
    assert near_typo("my-internal-lib", popular) is None


def test_offline_only_checks_typos():
    out = check_dependencies({"requirements.txt": "flask\n"}, {"requirements.txt": "flask\nreqeusts\nobscure-lib\n"},
                             offline=True)
    assert [f.title for f in out] == ["`reqeusts` looks like a typo of `requests`"]


def mock_pypi(handler):
    return PyPIClient(http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_pypi_lookups():
    def handler(request: httpx.Request):
        if "missing-pkg" in request.url.path:
            return httpx.Response(404)
        if "pypistats" in request.url.host:
            return httpx.Response(200, json={"data": {"last_month": 12}})
        return httpx.Response(200, json={"releases": {"0.1": [{"upload_time_iso_8601": "2026-11-20T00:00:00Z"}]}})

    out = check_dependencies({}, {"requirements.txt": "missing-pkg\nfresh-pkg\n"}, pypi=mock_pypi(handler))
    titles = [f.title for f in out]
    assert "`missing-pkg` does not exist on PyPI" in titles
    assert "`fresh-pkg` is new or rarely used" in titles


def test_network_failure_is_info_only():
    def handler(request):
        raise httpx.ConnectError("offline")

    out = check_dependencies({}, {"requirements.txt": "some-pkg\n"}, pypi=mock_pypi(handler))
    assert [f.severity.value for f in out] == ["info"]
