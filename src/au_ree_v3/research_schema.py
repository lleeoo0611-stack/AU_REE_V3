"""Migrations four through six for the single Store. All statements execute in Store's DDL transaction."""
from . import fact_semantics, flow_expansion, research_coverage
from . import (
    archive_schema, document_intake, indicators, knowledge, material_flow, research_decision_schema,
    research_features, research_graph, spatial,
)

SCHEMA = (*research_graph.SCHEMA, *archive_schema.SCHEMA, *research_decision_schema.SCHEMA,
          *material_flow.SCHEMA, *document_intake.SCHEMA, *knowledge.SCHEMA, *indicators.SCHEMA,
          *spatial.SCHEMA, *research_features.SCHEMA)

# Version 5 adds reversible computed classifications and reference IDs only.

MEASUREMENT_SCHEMA = (*fact_semantics.FACT_SCHEMA, *flow_expansion.FLOW_SCHEMA, *research_coverage.SCHEMA)

ADMISSION_SCHEMA = (
    """CREATE TABLE event_review(
        release_id TEXT NOT NULL REFERENCES releases, project_id TEXT NOT NULL REFERENCES graph_node,
        sha256 TEXT NOT NULL, page INTEGER NOT NULL, claim TEXT NOT NULL, outcome TEXT NOT NULL,
        detail TEXT NOT NULL CHECK(json_valid(detail)), PRIMARY KEY(release_id,project_id,sha256,page,claim))""",
    "CREATE INDEX evidence_by_object ON graph_edge(object_id,relation,status)",
    "CREATE INDEX reviewed_input ON raw_observations(project_id,observation_id)",
    "CREATE INDEX decisions_by_release ON accepted_values(release_id,validation_id)",
    "CREATE INDEX applied_routes ON flow_applicability(project_id,formula_id)",
    "CREATE INDEX cited_by ON edge_evidence(anchor_id,edge_id)",
)
