"""GraphQL introspection compatibility report for Scryer."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from scryer_sentinel.scryer import ScryerClient, ScryerError

logger = logging.getLogger("scryer_sentinel")

# Scryer 0.23.3 names the roots QueryRoot/MutationRoot. Discover them instead of
# assuming the GraphQL defaults Query/Mutation. { __typename } is not an auth
# check: that query can return HTTP 200 without an API key.
SCHEMA_ROOTS_QUERY = """
query InspectSchemaRoots {
  __schema {
    queryType { name }
    mutationType { name }
  }
}
"""

SCHEMA_TYPES_QUERY = """
query InspectSchemaTypes($queryType: String!, $mutationType: String!) {
  queryType: __type(name: $queryType) {
    name
    fields { name }
  }
  mutationType: __type(name: $mutationType) {
    name
    fields { name }
  }
  queueItem: __type(name: "DownloadQueueItemPayload") {
    fields { name }
  }
}
"""

AUTH_CHECK_QUERY = """
query InspectAuth {
  scryerVersion
}
"""

REQUIRED_QUERIES = (
    "downloadQueuePage",
    "downloadImport",
    "scryerVersion",
)
OPTIONAL_QUERIES = (
    "downloadQueue",
    "titleReleaseBlocklist",
)
REQUIRED_MUTATIONS = (
    "deleteDownload",
    "markTrackedDownloadFailed",
    "triggerAcquisitionSearch",
)
OPTIONAL_MUTATIONS = (
    "queueBestRelease",
    "ignoreTrackedDownload",
)
REQUIRED_QUEUE_FIELDS = (
    "downloadClientItemId",
    "displayState",
    "importErrorMessage",
    "attentionReason",
    "trackedState",
    "clientId",
    "clientType",
    "titleId",
)
OPTIONAL_QUEUE_FIELDS = (
    "seedingState",
    "trackedStatusMessages",
    "sizeBytes",
)


@dataclass
class CompatibilityReport:
    version: str | None
    query_root: str | None
    mutation_root: str | None
    auth_verified: bool
    auth_detail: str
    present_queries: list[str]
    missing_required_queries: list[str]
    missing_optional_queries: list[str]
    present_mutations: list[str]
    missing_required_mutations: list[str]
    missing_optional_mutations: list[str]
    missing_required_fields: list[str]
    missing_optional_fields: list[str]

    @property
    def compatible(self) -> bool:
        return not (
            self.missing_required_queries
            or self.missing_required_mutations
            or self.missing_required_fields
        )

    def render(self) -> str:
        lines = [
            "Scryer GraphQL compatibility report",
            f"Version: {self.version or 'unknown'}",
            f"Query root: {self.query_root or 'unknown'}",
            f"Mutation root: {self.mutation_root or 'unknown'}",
            f"Auth: {self.auth_detail}",
            f"Compatible: {'yes' if self.compatible else 'no'}",
            "",
            "Queries:",
        ]
        for name in REQUIRED_QUERIES:
            status = "missing" if name in self.missing_required_queries else "present"
            lines.append(f"  [{status}] {name} (required)")
        for name in OPTIONAL_QUERIES:
            status = "missing" if name in self.missing_optional_queries else "present"
            lines.append(f"  [{status}] {name} (optional fallback)")
        lines.append("")
        lines.append("Mutations:")
        for name in REQUIRED_MUTATIONS:
            status = "missing" if name in self.missing_required_mutations else "present"
            lines.append(f"  [{status}] {name} (required)")
        for name in OPTIONAL_MUTATIONS:
            status = "missing" if name in self.missing_optional_mutations else "present"
            lines.append(f"  [{status}] {name} (optional fallback)")
        lines.append("")
        lines.append("DownloadQueueItemPayload fields:")
        for name in REQUIRED_QUEUE_FIELDS:
            status = "missing" if name in self.missing_required_fields else "present"
            lines.append(f"  [{status}] {name} (required)")
        for name in OPTIONAL_QUEUE_FIELDS:
            status = "missing" if name in self.missing_optional_fields else "present"
            lines.append(f"  [{status}] {name} (optional)")
        if not self.compatible:
            lines.append("")
            lines.append(
                "Required schema fields are missing. Cleanup queries may fail until the client is updated."
            )
        return "\n".join(lines)


def _field_names(type_payload: dict | None) -> set[str]:
    if not isinstance(type_payload, dict):
        return set()
    fields = type_payload.get("fields") or []
    names = set()
    for field in fields:
        if isinstance(field, dict) and field.get("name"):
            names.add(str(field["name"]))
    return names


def _root_name(schema: dict | None, key: str) -> str | None:
    if not isinstance(schema, dict):
        return None
    root = schema.get(key)
    if not isinstance(root, dict):
        return None
    name = root.get("name")
    return str(name) if name else None


def inspect_schema(client: ScryerClient) -> CompatibilityReport:
    try:
        auth_data = client.execute(AUTH_CHECK_QUERY, operation="scryerVersion")
    except ScryerError as exc:
        logger.error("Authenticated Scryer check failed: %s", exc)
        raise
    version_value = auth_data.get("scryerVersion")
    version = str(version_value) if version_value is not None else None
    auth_detail = (
        "verified with authenticated scryerVersion query; "
        "{ __typename } is not used because it can succeed without an API key"
    )

    try:
        roots = client.execute(SCHEMA_ROOTS_QUERY, operation="schema roots")
    except ScryerError as exc:
        logger.error("GraphQL schema root lookup failed: %s", exc)
        raise

    schema = roots.get("__schema") if isinstance(roots.get("__schema"), dict) else {}
    query_root = _root_name(schema, "queryType")
    mutation_root = _root_name(schema, "mutationType")
    if not query_root or not mutation_root:
        raise ScryerError(
            "Scryer schema did not report queryType/mutationType names; "
            "cannot inspect QueryRoot/MutationRoot fields"
        )

    try:
        data = client.execute(
            SCHEMA_TYPES_QUERY,
            {"queryType": query_root, "mutationType": mutation_root},
            operation="introspection",
        )
    except ScryerError as exc:
        logger.error("GraphQL introspection failed: %s", exc)
        raise

    queries = _field_names(data.get("queryType"))
    mutations = _field_names(data.get("mutationType"))
    queue_fields = _field_names(data.get("queueItem"))
    return CompatibilityReport(
        version=version,
        query_root=query_root,
        mutation_root=mutation_root,
        auth_verified=True,
        auth_detail=auth_detail,
        present_queries=sorted(queries),
        missing_required_queries=[name for name in REQUIRED_QUERIES if name not in queries],
        missing_optional_queries=[name for name in OPTIONAL_QUERIES if name not in queries],
        present_mutations=sorted(mutations),
        missing_required_mutations=[name for name in REQUIRED_MUTATIONS if name not in mutations],
        missing_optional_mutations=[name for name in OPTIONAL_MUTATIONS if name not in mutations],
        missing_required_fields=[name for name in REQUIRED_QUEUE_FIELDS if name not in queue_fields],
        missing_optional_fields=[name for name in OPTIONAL_QUEUE_FIELDS if name not in queue_fields],
    )
