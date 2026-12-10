#!/usr/bin/env python3
"""Create compose lineage from actual PPTX slide identities and model order.

This helper does not infer identity from a part filename or a guessed numeric slide
id. It validates the case/model/template registry, reads the real candidate through
native_parts.snapshot_presentation, and maps each current native UID in order to a
meaningful compose:<model-slide-id> UID.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import ContractError, file_hash, read_json, write_json
from native_parts import snapshot_presentation


def fail_unless(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--deck", required=True, help="Actual composed candidate PPTX")
    parser.add_argument("--registry", required=True, help="Current baseline registry, before checkpoint")
    parser.add_argument("--baseline-snapshot", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        case, model = read_json(args.case), read_json(args.model)
        registry, baseline = read_json(args.registry), read_json(args.baseline_snapshot)
        deck = Path(args.deck).expanduser().resolve(strict=True)
        fail_unless(isinstance(case.get("case_id"), str) and bool(case["case_id"]), "Actual case_id is missing")
        fail_unless(model.get("case_id") == case["case_id"], "Model case_id differs from actual case")
        fail_unless(model.get("operation") == "compose", "Compose origins require operation=compose")
        slides = model.get("slides")
        fail_unless(isinstance(slides, list) and bool(slides), "Model has no slides")
        fail_unless(len({slide.get("id") for slide in slides}) == len(slides), "Model slide ids are not unique")
        fail_unless(all(isinstance(slide.get("id"), str) and slide["id"].strip() for slide in slides),
                    "Every model slide needs a meaningful id")
        expected = model.get("presentation", {}).get("expected_slide_count")
        fail_unless(expected == len(slides), "Model slide count differs from expected_slide_count")

        versions = registry.get("versions", [])
        fail_unless(registry.get("head") == "v000-source" and len(versions) == 1,
                    "Compose origins require the unadvanced v000-source baseline")
        source_record = versions[0]
        fail_unless(source_record.get("kind") == "template", "Baseline kind must be template, not starting_deck")
        fail_unless(not baseline.get("slides"), "The synthetic compose template baseline must have zero source slides")
        template = Path(model["presentation"]["source_deck"]).expanduser().resolve(strict=True)
        template_hash = file_hash(template)
        fail_unless(template_hash == model["presentation"].get("source_deck_sha256"),
                    "Model template hash is stale")
        fail_unless(Path(source_record["source_path"]).resolve() == template and
                    source_record.get("source_sha256") == template_hash,
                    "Baseline source is not the model's actual target template")
        fail_unless(baseline.get("source_sha256") == template_hash,
                    "Baseline snapshot does not match the actual empty template")

        current = snapshot_presentation(deck)  # Actual native ids, without preassigning any lineage.
        fail_unless(len(current["slides"]) == len(slides), "Candidate/model slide counts differ")
        lineage: dict[str, str] = {}
        assignments = []
        for model_slide, native_slide in zip(slides, current["slides"]):
            uid = f"compose:{model_slide['id']}"
            native_uid = native_slide["native_uid"]
            fail_unless(native_uid not in lineage, "Duplicate actual native UID")
            lineage[native_uid] = uid
            assignments.append({"ordinal": native_slide["ordinal"], "model_slide_id": model_slide["id"],
                                "native_slide_id": native_slide["slide_id"], "native_uid": native_uid,
                                "native_partname": native_slide["partname"], "uid": uid,
                                "identity_source": "actual p:sldIdLst/r:id resolution in current candidate"})
        relined = snapshot_presentation(deck, lineage)
        fail_unless(relined["slide_uid_order"] == [f"compose:{slide['id']}" for slide in slides],
                    "Lineage readback does not preserve model order")
        origins = {
            "schema": "evidence-preserving-compose-origins/v1",
            "case_id": case["case_id"],
            "operation": "compose",
            "synthetic_only": True,
            "registry_path": str(Path(args.registry).resolve(strict=True)),
            "baseline_version_id": registry["head"],
            "template_path": str(template),
            "template_sha256": template_hash,
            "model_path": str(Path(args.model).resolve(strict=True)),
            "model_sha256": file_hash(args.model),
            "deck_path": str(deck),
            "deck_sha256": current["source_sha256"],
            "baseline_slide_count": 0,
            "slide_count": len(slides),
            "lineage_map": lineage,
            "slides": assignments,
            "note": "UIDs come from model slide ids and actual native identities; no part-name or numeric-id guess is used."
        }
        write_json(args.out, origins)
        print(json.dumps({"out": str(Path(args.out).resolve()), "case_id": case["case_id"],
                          "slides": len(slides), "lineage_map": lineage}, ensure_ascii=False))
    except (ContractError, OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
