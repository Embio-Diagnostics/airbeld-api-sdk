"""Generate the facade's wire models from the pinned OpenAPI components.

Only the selected schemas and their transitive references enter the public SDK;
the original backend snapshot is vendored without edits.
"""

import argparse
import ast
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "docs/contracts/v2-current.yaml"
OUTPUT = ROOT / "src/airbeld/_generated.py"
SCHEMAS = (
    "DeviceV2List",
    "DeviceV2Detail",
    "DeviceStatusEntry",
    "UserPreferences",
    "BatchReadingsResponseV2",
    "BatchScoresResponseV2",
    "LegacyDeviceId",
    "LegacyDeviceIdsResolveRequest",
    "ReadingsBatchRequestRequest",
    "ScoresBatchRequestRequest",
    "AlexaGrantInputRequest",
    "IntegrationLink",
    "VoiceDeviceStatesInputRequest",
    "VoiceDeviceStatesResponse",
)


def generate() -> bytes:
    pin = json.loads((CONTRACT.parent / "pin.json").read_text())
    digest = hashlib.sha256(CONTRACT.read_bytes()).hexdigest()
    if digest != pin["sha256"]:
        raise SystemExit("contract checksum mismatch")
    contract = yaml.safe_load(CONTRACT.read_text())
    components = contract["components"]["schemas"]
    selected: dict[str, Any] = {}

    def visit(name: str) -> None:
        if name in selected:
            return
        selected[name] = components[name]
        walk(components[name])

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "$ref" in value:
                visit(value["$ref"].rsplit("/", 1)[1])
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for name in SCHEMAS:
        visit(name)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "facade.json"
        target = Path(directory) / "models.py"

        # Convert OpenAPI 3.0 nullable to JSON Schema unions. The generator's
        # OpenAPI mode otherwise drops required on nullable response fields.
        def json_schema(value: Any) -> Any:
            if isinstance(value, list):
                return [json_schema(item) for item in value]
            if not isinstance(value, dict):
                return value
            converted = {key: json_schema(item) for key, item in value.items() if key != "nullable"}
            if "$ref" in converted:
                converted["$ref"] = converted["$ref"].replace("#/components/schemas/", "#/$defs/")
            if value.get("nullable"):
                return {"anyOf": [converted, {"type": "null"}]}
            return converted

        source.write_text(json.dumps({"$defs": json_schema(selected)}))
        subprocess.run(
            [
                sys.executable,
                "-m",
                "datamodel_code_generator",
                "--input",
                str(source),
                "--input-file-type",
                "jsonschema",
                "--output",
                str(target),
                "--output-model-type",
                "pydantic_v2.BaseModel",
                "--target-python-version",
                "3.10",
                "--snake-case-field",
                "--allow-population-by-field-name",
                "--use-union-operator",
                "--enum-field-as-literal",
                "all",
                "--disable-timestamp",
                "--strict-nullable",
                "--use-annotated",
                "--field-constraints",
                "--use-standard-collections",
            ],
            check=True,
        )
        # Restore required-but-nullable from the schema's required list, not a
        # hand-maintained set of response fields or generator optional defaults.
        tree = ast.parse(target.read_text())
        for node in tree.body:
            if not isinstance(node, ast.ClassDef) or node.name not in selected:
                continue
            required = selected[node.name].get("required", [])
            for field in node.body:
                if not isinstance(field, ast.AnnAssign) or not isinstance(field.target, ast.Name):
                    continue
                wire_name = field.target.id
                for child in ast.walk(field.annotation):
                    if (
                        isinstance(child, ast.keyword)
                        and child.arg == "alias"
                        and isinstance(child.value, ast.Constant)
                    ):
                        wire_name = child.value.value
                if (
                    wire_name in required
                    and isinstance(field.value, ast.Constant)
                    and field.value.value is None
                ):
                    field.value = None
        target.write_text(
            "# Generated from the pinned v2 contract; do not edit.\n" + ast.unparse(tree) + "\n"
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--config",
                str(ROOT / ".ruff.toml"),
                "--fix",
                str(target),
            ],
            check=True,
        )
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ruff",
                "format",
                "--config",
                str(ROOT / ".ruff.toml"),
                str(target),
            ],
            check=True,
        )
        return target.read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    generated = generate()
    if args.check:
        if OUTPUT.read_bytes() != generated:
            raise SystemExit("generated model drift: run scripts/generate_models.py")
        print("contract-check: checksum and generated models match pinned backend snapshot")
    else:
        OUTPUT.write_bytes(generated)
        print("generated models from pinned backend snapshot")


if __name__ == "__main__":
    main()
