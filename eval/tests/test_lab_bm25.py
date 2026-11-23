from lab.bm25 import Bm25Index, identifier_tokens, standard_tokens

DOCS = {
    "limits": "Use max_keepalive_connections to cap idle sockets. See httpx.Limits for the rest.",
    "pool": "Connections are kept alive in the pool and reused for later requests.",
    "ssl": "Certificates are verified with the certifi bundle unless verification is disabled.",
}


def ids(index: Bm25Index, query: str, k: int = 3) -> list[str]:
    return [doc for doc, _ in index.search(query, k)]


def test_standard_tokens_keep_identifiers_whole():
    assert standard_tokens("Use max_keepalive_connections, see httpx.Limits.") == [
        "use",
        "max_keepalive_connections",
        "see",
        "httpx.limits",
    ]


def test_identifier_tokens_add_the_parts():
    assert identifier_tokens("max_keepalive_connections") == [
        "max_keepalive_connections",
        "max",
        "keepalive",
        "connections",
    ]
    assert identifier_tokens("httpx.Limits") == ["httpx.limits", "httpx", "limits"]
    assert identifier_tokens("PoolTimeout") == ["pooltimeout", "pool", "timeout"]


def test_exact_identifier_ranks_first_under_standard():
    index = Bm25Index(DOCS, "standard")

    assert ids(index, "max_keepalive_connections")[0] == "limits"


def test_parts_only_match_under_the_identifier_analyzer():
    standard, identifier = Bm25Index(DOCS, "standard"), Bm25Index(DOCS, "identifier")

    assert ids(standard, "keepalive") == []
    assert ids(identifier, "keepalive")[0] == "limits"
    assert ids(standard, "limits") == []
    assert ids(identifier, "limits")[0] == "limits"


def test_rarer_terms_weigh_more_and_results_are_ranked():
    index = Bm25Index(DOCS, "standard")

    ranked = index.search("certifi connections", 3)

    assert [doc for doc, _ in ranked] == ["ssl", "pool"]
    assert ranked[0][1] > ranked[1][1] > 0


def test_a_query_with_no_terms_matches_nothing():
    assert Bm25Index(DOCS, "standard").search("???", 3) == []
