"""Migration four for the single Store. All statements execute in Store's DDL transaction."""
from . import research_features, spatial, indicators, research_decision_schema, archive_schema, document_intake, knowledge, material_flow, research_graph

SCHEMA = (*research_graph.SCHEMA, *archive_schema.SCHEMA, *research_decision_schema.SCHEMA, *material_flow.SCHEMA,
          *document_intake.SCHEMA, *knowledge.SCHEMA, *indicators.SCHEMA, *spatial.SCHEMA, *research_features.SCHEMA)
