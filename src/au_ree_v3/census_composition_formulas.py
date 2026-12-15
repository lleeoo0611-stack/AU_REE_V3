"""Historical name for the release-pinned composition rules."""

from .composition_formulas import *  # noqa: F403

from .composition_formulas import BY_ID, REGISTRIES, CLASSIFIED_FORMULA, REGISTRY_V2_SHA256, FORMULAS, REGISTRY_SHA256
from .observations import digest
from importlib.resources import files
import json

_BY_COLUMN = {row["column_id"]: row["display_name"] for row in
              json.loads(files(__package__).joinpath("census_projection_policy_v1.json").read_bytes())["columns"]}

COLUMNS = {key: _BY_COLUMN[key] for formula in FORMULAS if formula.unit != "boolean" for key in formula.outputs}


def registered_formula(column, formula_id, registry=REGISTRY_SHA256):
    rule = BY_ID.get(formula_id)
    if (registry in REGISTRIES and rule and (rule != CLASSIFIED_FORMULA or registry == REGISTRY_V2_SHA256)
            and any(COLUMNS.get(output) == column for output in rule.outputs)):
        return {**rule.spec, "sha256": digest(rule.spec)}
    return None
