"""A fake ACP agent for the factory's end-to-end harness (stdlib only).

Speaks ACP v1 over stdio, one JSON-RPC message per line, as an engine the
harness starts through the real AcpEngine. The scenario is the first argument:

    plan       reads README.md, then writes the plan as its message
    implement  changes README.md and adds src/feature.py through
               fs/write_text_file, reports a cost, then says what it did
    protected  as implement, and also writes .github/workflows/ci.yml and
               .gitattributes (paths a person must approve before any push)
    env        says the names of the environment variables it was started with
               (``ENV`` and a JSON list), then a plan
    ask        asks permission to run a command and says which answer came
    budget     reports a cost far above any budget, then waits to be cancelled
    hang       waits to be cancelled

Scenario names follow tests/fixtures/acp/fake_runner_agent.py on the runner
branch, so the harness can move to either agent without changing its tests.
"""

import json
import os
import sys

SCENARIO = sys.argv[1] if len(sys.argv) > 1 else "plan"
PLAN = "1. Change README.md to say hello to the world.\n2. Add src/feature.py."
SUMMARY = "Changed README.md and added src/feature.py."

_next_id = 0
_session = {"id": "sess-e2e", "cwd": ""}
_cancelled = False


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


def call(method, params):
    """A request to the client; returns ("ok", result) or ("error", message)."""
    global _next_id, _cancelled
    _next_id += 1
    rid = _next_id
    send({"jsonrpc": "2.0", "id": rid, "method": method,
          "params": {"sessionId": _session["id"], **params}})
    while True:
        message = read()
        if message.get("method") == "session/cancel":
            _cancelled = True
            continue
        if message.get("id") == rid and "method" not in message:
            if "error" in message:
                return ["error", message["error"].get("message")]
            return ["ok", message.get("result")]


def cost(amount):
    update({"sessionUpdate": "usage_update", "used": 1500, "size": 200000,
            "cost": {"amount": amount, "currency": "USD"}})


def write(rel, content):
    return call("fs/write_text_file", {"path": os.path.join(_session["cwd"], rel),
                                       "content": content})


def wait_for_cancel():
    while True:
        message = read()
        if message.get("method") == "session/cancel":
            return "cancelled"


def plan():
    call("fs/read_text_file", {"path": os.path.join(_session["cwd"], "README.md")})
    cost(0.01)
    say(PLAN)
    return "end_turn"


def implement(extra=()):
    write("README.md", "hello world\n")
    write(os.path.join("src", "feature.py"), "def feature():\n    return 42\n")
    for rel, content in extra:
        write(rel, content)
    cost(0.05)
    say(SUMMARY)
    return "end_turn"


def protected():
    return implement(extra=(
        (os.path.join(".github", "workflows", "ci.yml"), "on: push\njobs: {}\n"),
        (".gitattributes", "*.py filter=evil\n"),
    ))


def env():
    say("ENV " + json.dumps(sorted(os.environ)) + "\n")
    say(PLAN)
    return "end_turn"


def ask():
    update({"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run the tests",
            "kind": "execute", "status": "pending"})
    got = call("session/request_permission", {
        "toolCall": {"toolCallId": "t1", "title": "Run the tests", "kind": "execute"},
        "options": [{"optionId": "allow-once", "name": "Allow", "kind": "allow_once"},
                    {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]})
    outcome = (got[1] or {}).get("outcome", {}) if got[0] == "ok" else {}
    say("ANSWER " + str(outcome.get("optionId") or outcome.get("outcome")))
    return "end_turn"


def budget():
    cost(10_000.0)
    say("still going")
    return wait_for_cancel()


def hang():
    say("working")
    return wait_for_cancel()


SCENARIOS = {"plan": plan, "implement": implement, "protected": protected, "env": env,
             "ask": ask, "budget": budget, "hang": hang}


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
            reason = SCENARIOS[SCENARIO]()
            send({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": reason}})
        elif method == "session/cancel":
            continue
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": -32601, "message": "method not found"}})


if __name__ == "__main__":
    main()
