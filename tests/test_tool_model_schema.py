"""The smaller model payload must not weaken validation or third-party tool contracts."""

import json

from astroagent.tool_catalog import ToolCatalogEntry, build_turn_tool_catalog
from astroagent.tool_model_schema import compact_builtin_schema


def test_compaction_distinguishes_keywords_from_argument_names_and_literal_values():
    raw = {
        "title": "Root",
        "description": "Metadata",
        "$defs": {"Leaf": {"title": "Model", "type": "integer", "minimum": 1}},
        "type": "object",
        "required": ["title"],
        "properties": {
            "title": {"title": "Field", "$ref": "#/$defs/Leaf"},
            "value": {"const": {"title": "must stay", "default": 3}},
            "note": {"type": "string", "description": "keep useful context"},
        },
        "additionalProperties": False,
    }
    result = compact_builtin_schema("fixture", raw)
    assert result["required"] == raw["required"]
    assert result["properties"]["title"] == {"$ref": "#/$defs/Leaf"}
    assert result["properties"]["value"]["const"] == {"title": "must stay", "default": 3}
    assert result["properties"]["note"]["description"] == "keep useful context"
    assert result["$defs"]["Leaf"]["minimum"] == 1
    assert result["additionalProperties"] is False
    assert "title" not in result and "description" not in result and raw["title"] == "Root"


def test_model_payload_is_smaller_without_changing_tool_names_or_raw_schema():
    catalog = build_turn_tool_catalog(
        include_paper_collab=True, include_shared_catalogs=True, include_literature_save=True
    )
    wire = {item["function"]["name"]: item["function"] for item in catalog.model_tool_definitions()}
    assert list(wire) == catalog.tool_ids
    raw = {entry.tool_id: entry.input_schema for entry in catalog.entries}
    compact = {name: item["parameters"] for name, item in wire.items()}
    assert len(json.dumps(compact, ensure_ascii=False)) < 0.77 * len(
        json.dumps(raw, ensure_ascii=False)
    )
    raw_focus = raw["inspect_collaborative_paper"]["properties"]["focus"]
    compact_focus = compact["inspect_collaborative_paper"]["properties"]["focus"]
    assert raw_focus["title"]
    assert compact_focus["enum"] == raw_focus["enum"]
    table_parameters = compact["prepare_table_analysis"]["properties"]["parameters"]
    assert "crossmatch" in table_parameters["description"]


def test_external_tool_payload_and_metadata_are_not_compacted():
    schema = {"type": "object", "properties": {"key": {"title": "Key", "type": "string"}}}
    entry = ToolCatalogEntry(
        tool_id="mcp__fixture__lookup",
        title="Fixture lookup",
        description="Read only",
        source="external_mcp",
        access_scope="account_readonly",
        side_effect_level="readonly",
        input_schema=schema,
        requires_confirmation=True,
        definition_sha256="fixture-digest",
    )
    assert entry.to_model_tool_definition()["function"]["parameters"] == schema
    assert entry.requires_confirmation
    assert entry.definition_sha256 == "fixture-digest"
