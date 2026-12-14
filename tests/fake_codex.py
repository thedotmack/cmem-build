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
def fake_codex(root, events=(), *, stage_artifacts=None, **overrides):
    """Put a fake codex on PATH and yield its JSONL invocation log under root."""
    directory = Path(tempfile.mkdtemp(prefix="fake-codex-", dir=root)).resolve()
    executable = directory / "codex"
    shutil.copyfile(__file__, executable)
    executable.chmod(0o755)
    (directory / "events.json").write_text(json.dumps(list(events)), encoding="utf-8")
    if stage_artifacts is not None:
        (directory / "stage_artifacts.json").write_text(json.dumps(stage_artifacts), encoding="utf-8")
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
            "pillar_check": None,
            "prior_assessment": {"status": "not-comparable", "reason": "Synthetic run.", "evidence_ids": []},
        }
    assessments = []
    if mode == "stage":
        assessments = [
            {"intent_id": intent["id"], "status": "planned", "evidence_ids": payload["event"]["evidence"],
             "reason": "The fixture provides planning evidence."}
            for intent in payload.get("intentions", [])
        ]
    steer = os.environ.get("FAKE_CODEX_LIVE_STEER")
    marker = Path(__file__).parent / "steered"
    if mode == "live" and steer and not marker.exists():
        marker.touch()  # steer once
        return {"decision": "steer", "reason": "Synthetic drift.", "message": steer, "assessments": []}
    if mode == "stage" and payload.get("event", {}).get("status", "complete") != "complete":
        return {"decision": "revise", "reason": "Unfinished.", "message": "Finish the outstanding correction.",
                "assessments": assessments}
    return {"decision": "accept" if mode == "stage" else "observe", "reason": "Synthetic review.",
            "message": "", "assessments": assessments}


def probe(args, prompt):
    """Answer a Claude-Mem readiness probe and record what Claude-Mem's hooks would, in a fixture database."""
    import re
    import sqlite3
    mode = os.environ.get("FAKE_CODEX_PROBE", "ok")
    token = re.search(r"cmem-build-probe-[0-9a-f]+", prompt).group(0)
    with open(Path(__file__).parent / "invocations.jsonl", "a", encoding="utf-8") as log:
        print(json.dumps({"mode": "probe", "argv": args}), file=log)
    log_path = Path(__file__).parent / "invocations.jsonl"
    first = sum('"probe"' in line for line in log_path.read_text().splitlines()) == 1
    if mode == "no-context-first":  # only the first launch (the first stage agent) misses its timeline
        mode = "no-context" if first else "ok"
    answer = {"context": "no" if mode == "no-context" else "yes", "project": "fixture",
              "first_row_id": {"foreign-row": "#S2", "empty-project": "", "blank-row": ""}.get(mode, "#S1")}
    if mode == "no-context":
        answer.update(project="", first_row_id="")
    db = sqlite3.connect(os.environ["FAKE_CLAUDE_MEM_DB"])
    with db:
        db.execute("INSERT INTO user_prompts (content_session_id, prompt_text) VALUES (?, ?)", (token, prompt))
        db.execute("INSERT INTO sdk_sessions (content_session_id, memory_session_id, project) VALUES (?, ?, ?)",
                   (token, "m-" + token, "new" if mode == "empty-project" else "proj"))
        if mode != "no-tool-events":
            db.execute("INSERT INTO tool_uses (content_session_id, project) VALUES (?, 'proj')", (token,))
            db.execute("INSERT INTO observations (memory_session_id, project, created_at_epoch) VALUES (?, 'proj', 99999999999999)", ("m-" + token,))
    db.close()
    output = Path(args[args.index("--output-last-message") + 1])
    output.write_text(json.dumps(answer), encoding="utf-8")


def main():
    args = sys.argv[1:]
    directory = Path(__file__).parent
    schema = Path(args[args.index("--output-schema") + 1])
    fields = json.loads(schema.read_text(encoding="utf-8"))["properties"]
    prompt = sys.stdin.read()
    if "first_row_id" in fields:
        return probe(args, prompt)
    payload = {} if "status" in fields else json.loads(prompt.rstrip("\n").rsplit("\n", 1)[-1])
    mode = payload.get("type", "agent")
    invocation = {"mode": mode, "argv": args}
    artifacts_file = directory / "stage_artifacts.json"
    if artifacts_file.exists() and mode == "agent":
        context = prompt.split("\n# Current build context\n", 1)[1]
        data = json.JSONDecoder().raw_decode(context)[0]
        invocation["stage"] = data["stage"]
        invocation["accepted_artifacts"] = {
            row["stage"]: Path(row["artifact"]).read_text(encoding="utf-8")
            for row in data["prior_results"] if row["decision"] == "accept"
        }
    if mode == "stage":
        invocation["payload"] = payload
    with (directory / "invocations.jsonl").open("a", encoding="utf-8") as log:
        print(json.dumps(invocation), file=log)
    if mode == "agent":
        for event in json.loads((directory / "events.json").read_text(encoding="utf-8")):
            print(json.dumps(event), flush=True)
        result = {"status": "complete", "summary": "Synthetic stage completed.", "artifact": None, "evidence": [
            {"kind": "document", "ref": "fixture:plan", "description": "Synthetic planning evidence."}
        ]}
        if os.environ.get("FAKE_CODEX_ACK_STEERING"):
            # Acknowledge every correction the prompt carried, plus an ID the prompt never showed.
            context = prompt.rsplit("\n# Current build context\n", 1)[1]
            carried = [s["id"] for s in json.JSONDecoder().raw_decode(context)[0]["steering"]]
            result["steering_applied"] = carried + ["never-delivered"]
            invocation["carried"] = carried
            with (directory / "invocations.jsonl").open("a", encoding="utf-8") as log:
                print(json.dumps({"mode": "ack", "carried": carried}), file=log)
        if artifacts_file.exists():
            assert "artifact" in fields, "Agent schema must support the artifact field"
            result["artifact"] = json.loads(artifacts_file.read_text(encoding="utf-8"))[invocation["stage"]]
    else:
        result = review_receipt(mode, payload)
        assert result["decision"] in fields["decision"]["enum"], "Unexpected reviewer schema"
    output = Path(args[args.index("--output-last-message") + 1])
    output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
