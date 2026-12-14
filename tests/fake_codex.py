#!/usr/bin/env python3
"""A temporary Codex CLI for testing the bundled adapter without a model call."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch


@contextmanager
def fake_codex(root, events=(), **overrides):
    """Put a fake codex on PATH and yield its JSONL invocation log under root."""
    directory = Path(tempfile.mkdtemp(prefix="fake-codex-", dir=root)).resolve()
    executable = directory / "codex"
    shutil.copyfile(__file__, executable)
    executable.chmod(0o755)
    (directory / "events.json").write_text(json.dumps(list(events)), encoding="utf-8")
    log = directory / "invocations.jsonl"
    log.touch()
    with patch.dict(os.environ):
        for key in ("CMEM_CODEX_MODEL", "CMEM_CODEX_AGENT_MODEL", "CMEM_CODEX_REVIEWER_MODEL",
                    "CMEM_CODEX_REASONING_EFFORT"):
            os.environ.pop(key, None)
        os.environ.update(overrides)
        os.environ["PATH"] = os.pathsep.join((str(directory), os.environ["PATH"]))
        yield log


def review_receipt(mode, payload):
    if mode == "learning":
        results = [row["id"] for row in payload.get("history", []) if row["kind"] == "stage-result"]
        return {
            "decision": "unchanged",
            "reason": "Synthetic stage completed.",
            "evidence_ids": results[-1:],
            "alternative": "The fixture supplies all build outcomes.",
            "next_test": "Check outcomes in a comparable build.",
            "skill": "", "new_text": "", "pattern": "", "hypothesis": "", "instruction_excerpt": "",
            "prior_assessment": {"status": "not-comparable", "reason": "Synthetic run.", "evidence_ids": []},
        }
    assessments = []
    if mode == "stage":
        assessments = [
            {"intent_id": intent["id"], "status": "planned", "evidence_ids": payload["event"]["evidence"],
             "reason": "The fixture provides planning evidence."}
            for intent in payload.get("intentions", [])
        ]
    return {"decision": "accept" if mode == "stage" else "observe", "reason": "Synthetic review.",
            "message": "", "assessments": assessments}


def main():
    args = sys.argv[1:]
    directory = Path(__file__).parent
    schema = Path(args[args.index("--output-schema") + 1])
    fields = json.loads(schema.read_text(encoding="utf-8"))["properties"]
    prompt = sys.stdin.read()
    payload = {} if "status" in fields else json.loads(prompt.rstrip("\n").rsplit("\n", 1)[-1])
    mode = payload.get("type", "agent")
    with (directory / "invocations.jsonl").open("a", encoding="utf-8") as log:
        print(json.dumps({"mode": mode, "argv": args}), file=log)
    if mode == "agent":
        for event in json.loads((directory / "events.json").read_text(encoding="utf-8")):
            print(json.dumps(event), flush=True)
        result = {"status": "complete", "summary": "Synthetic stage completed.", "evidence": [
            {"kind": "document", "ref": "fixture:plan", "description": "Synthetic planning evidence."}
        ]}
    else:
        result = review_receipt(mode, payload)
        assert result["decision"] in fields["decision"]["enum"], "Unexpected reviewer schema"
    output = Path(args[args.index("--output-last-message") + 1])
    output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
