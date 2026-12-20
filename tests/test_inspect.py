from scryer_sentinel.inspect_schema import inspect_schema


def test_inspect_discovers_query_root_and_mutation_root(clients, fake_session):
    fake_session.query_root_name = "QueryRoot"
    fake_session.mutation_root_name = "MutationRoot"
    _qbit, scryer = clients

    report = inspect_schema(scryer)

    assert report.compatible is True
    assert report.query_root == "QueryRoot"
    assert report.mutation_root == "MutationRoot"
    assert report.missing_required_queries == []
    assert report.missing_required_mutations == []
    type_calls = [
        call
        for call in fake_session.calls
        if call.url.endswith("/graphql")
        and "__type" in str((call.json_body or {}).get("query") or "")
    ]
    assert type_calls
    variables = type_calls[0].json_body["variables"]
    assert variables["queryType"] == "QueryRoot"
    assert variables["mutationType"] == "MutationRoot"


def test_inspect_hardcoded_query_name_would_miss_fields(clients, fake_session):
    fake_session.query_root_name = "QueryRoot"
    fake_session.mutation_root_name = "MutationRoot"
    _qbit, scryer = clients
    report = inspect_schema(scryer)
    assert "downloadQueuePage" in report.present_queries
    assert "deleteDownload" in report.present_mutations
