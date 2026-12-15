"""Migrations four and five for the single Store. All statements execute in Store's DDL transaction."""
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
