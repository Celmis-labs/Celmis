"""A fake ACP agent for the server runner's tests (stdlib only).

Speaks ACP v1 over stdio, one JSON-RPC message per line. The scenario is the
first argument:

    plan       says which environment variables it was started with (a tool
               call whose input is their names), then writes the plan as its
               message
    implement  changes README.md and adds src/new.py through fs/write_text_file,
               tries a file outside the tree, reports a cost, then says what it did
    budget     reports a cost far above any budget, then waits to be cancelled
    write-then-budget  changes README.md, then does what ``budget`` does
    steps      reports a cost of 0.3, 0.4 and 0.8 USD (its last step 0.4),
               then waits to be cancelled
    hang       waits to be cancelled
    write-then-hang  adds a line to README.md, then waits to be cancelled
    big        writes two files of 1.2 MiB each (a series of more than 2 MiB),
               then says so
    ask        asks permission to run a command, and says which answer came
    pipeline-plan       writes the pipeline's plan (with its ``## Files``) only
               when the prompt holds the text of the second argument (the
               plan format the runner must ask for)
    pipeline-implement  rewrites app.py through fs/write_text_file, reports a
               cost, then says what it did
    protected  rewrites app.py and also writes .github/workflows/ci.yml and
               .gitattributes, two paths a person must approve before any push
"""

import json
import os
import sys

SCENARIO = sys.argv[1] if len(sys.argv) > 1 else "plan"
PLAN = "1. Change README.md to say hello to the world.\n2. Add src/new.py."

#: tests/ee/factory_pipeline_support.py PLAN, as an agent would write it.
PIPELINE_PLAN = "1. Make the fetch retry twice.\n\n## Files\n\n- `app.py`\n- tests/test_app.py\n"

_next_id = 0
_session = {"id": "sess-runner", "cwd": "", "prompt": ""}


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def read():
    line = sys.stdin.readline()
    if not line:
        sys.exit(0)
    return json.loads(line)


def update(body):
    send({"jsonrpc": "2.0", "method": "session/update",
          "params": {"sessionId": _session["id"], "update": body}})


def say(text):
    update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})


def request(method, params):
    global _next_id
    _next_id += 1
    rid = _next_id
    send({"jsonrpc": "2.0", "id": rid, "method": method,
          "params": {"sessionId": _session["id"], **params}})
    while True:
        message = read()
        if message.get("id") == rid and "method" not in message:
            return message


def call(method, params):
    return "error" if "error" in request(method, params) else "ok"


def wait_for_cancel():
    while True:
        message = read()
        if message.get("method") == "session/cancel":
            return "cancelled"


def plan():
    update({"sessionUpdate": "tool_call", "toolCallId": "env", "title": "env", "kind": "think",
            "status": "completed", "rawInput": sorted(os.environ)})
    say(PLAN)
    return "end_turn"


def implement():
    cwd = _session["cwd"]
    readme = os.path.join(cwd, "README.md")
    with open(readme) as fh:
        before = fh.read()
    call("fs/write_text_file", {"path": readme, "content": before + "hello, world\n"})
    call("fs/write_text_file", {"path": os.path.join(cwd, "src", "new.py"), "content": "X = 1\n"})
    call("fs/write_text_file", {"path": os.path.join(cwd, "..", "outside.txt"), "content": "no"})
    update({"sessionUpdate": "usage_update", "used": 1000, "size": 200000,
            "cost": {"amount": 0.05, "currency": "USD"}})
    say("Changed the readme and added src/new.py.")
    return "end_turn"


def write_then_hang():
    cwd = _session["cwd"]
    readme = os.path.join(cwd, "README.md")
    with open(readme) as fh:
        before = fh.read()
    call("fs/write_text_file", {"path": readme, "content": before + "half done\n"})
    return wait_for_cancel()


def budget():
    update({"sessionUpdate": "usage_update", "used": 1000, "size": 200000,
            "cost": {"amount": 999.0, "currency": "USD"}})
    return wait_for_cancel()


def steps():
    for amount in (0.3, 0.4, 0.8):
        update({"sessionUpdate": "usage_update", "used": 1000, "size": 200000,
                "cost": {"amount": amount, "currency": "USD"}})
    return wait_for_cancel()


def write_then_budget():
    cwd = _session["cwd"]
    readme = os.path.join(cwd, "README.md")
    with open(readme) as fh:
        before = fh.read()
    call("fs/write_text_file", {"path": readme, "content": before + "half done\n"})
    return budget()


def big():
    cwd = _session["cwd"]
    for name in ("big1.txt", "big2.txt"):
        body = "".join(f"{name} line {i:07d} of a large generated file\n" for i in range(30000))
        call("fs/write_text_file", {"path": os.path.join(cwd, name), "content": body})
    say("Wrote two large files.")
    return "end_turn"


def ask():
    answer = request("session/request_permission", {
        "toolCall": {"toolCallId": "cmd", "title": "run make", "kind": "execute"},
        "options": [{"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                    {"optionId": "no", "name": "Reject", "kind": "reject_once"}]})
    outcome = (answer.get("result") or {}).get("outcome") or {}
    say("answer: " + str(outcome.get("optionId") or outcome.get("outcome")))
    return "end_turn"


def pipeline_plan():
    wanted = sys.argv[2] if len(sys.argv) > 2 else ""
    if not wanted or wanted not in _session["prompt"]:
        say("NO PLAN FORMAT IN THE PROMPT")
        return "end_turn"
    say(PIPELINE_PLAN)
    return "end_turn"


def pipeline_implement():
    path = os.path.join(_session["cwd"], "app.py")
    if call("fs/write_text_file", {"path": path, "content": "def fetch():\n    return 2\n"}) != "ok":
        say("COULD NOT WRITE app.py")
        return "end_turn"
    update({"sessionUpdate": "usage_update", "used": 1000, "size": 200000,
            "cost": {"amount": 0.05, "currency": "USD"}})
    say("Made the fetch retry twice.")
    return "end_turn"


def protected():
    cwd = _session["cwd"]
    files = {"app.py": "def fetch():\n    return 2\n",
             os.path.join(".github", "workflows", "ci.yml"):
                 "on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                 "      - run: pytest -q\n",
             ".gitattributes": "*.py text eol=lf\n"}
    for name, body in files.items():
        if call("fs/write_text_file", {"path": os.path.join(cwd, name), "content": body}) != "ok":
            say("COULD NOT WRITE " + name)
            return "end_turn"
    say("Made the fetch retry twice and added CI.")
    return "end_turn"


def preamble():
    """What a real agent does: a sentence, a tool, then its answer."""
    say("I'll start by reading app.py")
    say(" first.")
    update({"sessionUpdate": "tool_call", "toolCallId": "r1", "title": "Read app.py",
            "kind": "read", "status": "completed", "rawInput": {"file_path": "app.py"}})
    say("# Plan\n\nRetry the fetch twice.")
    return "end_turn"


SCENARIOS = {"plan": plan, "preamble": preamble, "implement": implement, "budget": budget, "write-then-budget": write_then_budget, "steps": steps, "hang": wait_for_cancel,
             "big": big, "ask": ask, "pipeline-plan": pipeline_plan,
             "pipeline-implement": pipeline_implement, "write-then-hang": write_then_hang,
             "protected": protected}


def main():
    while True:
        message = read()
        method, rid = message.get("method"), message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": 1, "agentCapabilities": {}, "authMethods": []}})
        elif method == "session/new":
            _session["cwd"] = params["cwd"]
            send({"jsonrpc": "2.0", "id": rid, "result": {"sessionId": _session["id"]}})
        elif method == "session/prompt":
            _session["prompt"] = "\n".join(
                str(block.get("text") or "") for block in params.get("prompt") or []
                if isinstance(block, dict))
            reason = SCENARIOS[SCENARIO]()
            send({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": reason}})
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": -32601, "message": "method not found"}})


if __name__ == "__main__":
    main()
