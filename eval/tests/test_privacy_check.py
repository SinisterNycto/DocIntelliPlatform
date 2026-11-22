from types import SimpleNamespace

from tools.privacy_check import ALLOWED_KEYS, PrivacyReport, check_index


class FakeIndex:
    """Mimics the two pinecone.Index calls the check uses: list() pages and fetch()."""

    def __init__(self, namespaces: dict[str, dict[str, dict]]):
        self.namespaces = namespaces
        self.fetch_sizes: list[int] = []

    def list(self, namespace):
        ids = sorted(self.namespaces.get(namespace, {}))
        for start in range(0, len(ids), 100):
            yield SimpleNamespace(vectors=[SimpleNamespace(id=i) for i in ids[start : start + 100]])

    def fetch(self, ids, namespace):
        self.fetch_sizes.append(len(ids))
        store = self.namespaces[namespace]
        return SimpleNamespace(vectors={i: SimpleNamespace(metadata=store[i]) for i in ids})


def _clean(n: int) -> dict[str, dict]:
    return {f"d:1:{i}": {"document_id": "d", "version": 1, "ordinal": i} for i in range(n)}


def test_clean_metadata_has_no_violations():
    index = FakeIndex({"p1": _clean(250), "p2": _clean(3)})

    report = check_index(index, ["p1", "p2"])

    assert report == PrivacyReport(vectors=253, violations=[])
    assert index.fetch_sizes == [100, 100, 50, 3]
    assert ALLOWED_KEYS == {"document_id", "version", "ordinal"}


def test_text_key_is_a_violation():
    store = _clean(2)
    store["d:1:1"]["text"] = "Escalate to the incident commander after thirty minutes."

    report = check_index(FakeIndex({"p1": store}), ["p1"])

    assert report.vectors == 2
    assert report.violations == ["p1/d:1:1: key 'text' is not allowed"]


def test_long_string_value_is_a_violation():
    store = {"x:1:0": {"document_id": "x" * 200, "version": 1, "ordinal": 0}}

    report = check_index(FakeIndex({"p1": store}), ["p1"])

    assert report.violations == ["p1/x:1:0: value of 'document_id' is 200 characters long"]


def test_missing_namespace_counts_nothing():
    assert check_index(FakeIndex({}), ["gone"]) == PrivacyReport(vectors=0, violations=[])
