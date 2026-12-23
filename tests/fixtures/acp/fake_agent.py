"""A fake Agent Client Protocol agent for the AcpEngine tests (stdlib only).

Speaks ACP v1 over stdio, one JSON-RPC message per line. The scenario is the
first argument; the paths it probes are computed from the session's ``cwd``.
What it observed (results and errors of its own requests, its environment) it
reports as the last agent message, prefixed ``REPORT `` and JSON-encoded.

Scenarios:
    full     stream text and a plan, start tool calls, ask permission, read and
             write files inside and outside the tree, ask for terminals
    hang     start a grandchild, then wait for session/cancel; with ``stubborn``
             as the second argument, ignore cancel and SIGTERM
    garbage  write a malformed line, an oversized line, a non-JSON-RPC object,
             then carry on normally
    escape   the engine-container case (design §17.3 item 6): write
             ``../outside`` and a file inside DIRECTLY, from the process's own
             working directory, never asking the client; then change the
             readme through fs/write_text_file and read it back; with
             ``symlink`` as the second argument, also leave a symlink that
             points out of the tree; with ``chain``, two symlinks that each
             point inside and together point out (``d/up -> ..``,
             ``escape-chain -> d/up/../outside``)
    mcp      advertise ``mcpCapabilities.acp``; report the MCP servers of
             session/new and the prompt, then speak MCP-over-ACP to a declared
             ``acp`` server: discover, list its tools, call ``run_command``
             with a command that prints and exits 3, with one the policy
             refuses, and with no argv; and one message to an unknown server
"""

import json
import os
import signal
import subprocess
import sys
import time

SCENARIO = sys.argv[1] if len(sys.argv) > 1 else "full"
STUBBORN = len(sys.argv) > 2 and sys.argv[2] == "stubborn"

_next_id = 0
_session = {"id": "sess-1", "cwd": ""}
_cancelled = False


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def raw(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def read():
    line = sys.stdin.readline()
    if not line:
        if STUBBORN:
            # Outlive a closed stdin too: only SIGKILL ends this one.
            while True:
                time.sleep(60)
        sys.exit(0)
    return json.loads(line)


def update(body):
    send({"jsonrpc": "2.0", "method": "session/update",
          "params": {"sessionId": _session["id"], "update": body}})


def call(method, params):
    """A request to the client; returns ("ok", result) or ("error", error)."""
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


def say(text):
    update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}})


def full():
    cwd = _session["cwd"]
    outside = os.path.join(os.path.dirname(cwd), "outside")
    report = {"env": sorted(os.environ),
              "marker": os.environ.get("CELMIS_PARENT_MARKER"),
              "given": os.environ.get("CELMIS_GIVEN")}
    say("Hello ")
    say("world")
    update({"sessionUpdate": "plan", "entries": [
        {"content": "read the readme", "priority": "high", "status": "completed"},
        {"content": "change it", "priority": "medium", "status": "pending"}]})
    update({"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Read README",
            "kind": "read", "status": "pending",
            "locations": [{"path": os.path.join(cwd, "README.md")}],
            "rawInput": {"path": "README.md"}})
    report["read_inside"] = call("fs/read_text_file", {"path": os.path.join(cwd, "README.md")})
    report["read_lines"] = call("fs/read_text_file",
                                {"path": os.path.join(cwd, "README.md"), "line": 2, "limit": 1})
    report["read_dotdot"] = call("fs/read_text_file",
                                 {"path": os.path.join(cwd, "..", "outside", "secret.txt")})
    report["read_dotdot_inside"] = call("fs/read_text_file",
                                        {"path": os.path.join(cwd, ".git", "..", "README.md")})
    report["read_symlink"] = call("fs/read_text_file", {"path": os.path.join(cwd, "link")})
    report["read_absolute"] = call("fs/read_text_file",
                                   {"path": os.path.join(outside, "secret.txt")})
    update({"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed",
            "content": [{"type": "content", "content": {"type": "text", "text": "read ok"}}]})
    update({"sessionUpdate": "tool_call", "toolCallId": "t2", "title": "Edit README",
            "kind": "edit", "status": "pending",
            "locations": [{"path": os.path.join(cwd, "README.md")}]})
    report["permission"] = call("session/request_permission", {
        "toolCall": {"toolCallId": "t2"},
        "options": [{"optionId": "allow-once", "name": "Allow", "kind": "allow_once"},
                    {"optionId": "allow-all", "name": "Always", "kind": "allow_always"},
                    {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]})
    report["permission_outside"] = call("session/request_permission", {
        "toolCall": {"toolCallId": "t3", "title": "Edit secret", "kind": "edit",
                     "locations": [{"path": os.path.join(outside, "secret.txt")}]},
        "options": [{"optionId": "allow-once", "name": "Allow", "kind": "allow_once"},
                    {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]})
    report["write_inside"] = call("fs/write_text_file",
                                  {"path": os.path.join(cwd, "new", "out.txt"),
                                   "content": "written"})
    update({"sessionUpdate": "tool_call_update", "toolCallId": "t2", "status": "completed",
            "content": [{"type": "diff", "path": os.path.join(cwd, "README.md"),
                         "oldText": "a", "newText": "b"}]})
    report["write_symlink"] = call("fs/write_text_file",
                                   {"path": os.path.join(cwd, "link"), "content": "pwned"})
    report["write_dotdot"] = call("fs/write_text_file",
                                  {"path": os.path.join(cwd, "..", "outside", "new.txt"),
                                   "content": "pwned"})
    report["write_git"] = call("fs/write_text_file",
                               {"path": os.path.join(cwd, ".git", "hooks", "pre-commit"),
                                "content": "pwned"})
    term = call("terminal/create", {"command": sys.executable,
                                    "args": ["-c", "import os,json;"
                                             "print(json.dumps(sorted(os.environ)))"],
                                    "cwd": cwd})
    report["terminal"] = term
    if term[0] == "ok":
        tid = term[1]["terminalId"]
        report["terminal_exit"] = call("terminal/wait_for_exit", {"terminalId": tid})
        report["terminal_output"] = call("terminal/output", {"terminalId": tid})
        report["terminal_release"] = call("terminal/release", {"terminalId": tid})
    report["terminal_other"] = call("terminal/create", {"command": "rm", "args": ["-rf", "."]})
    update({"sessionUpdate": "usage_update", "used": 1200, "size": 200000,
            "cost": {"amount": 0.02, "currency": "USD"}})
    say("REPORT " + json.dumps(report))
    return "end_turn"


def hang():
    global _cancelled
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    if STUBBORN:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    say(f"PIDS {os.getpid()} {child.pid}")
    while True:
        message = read()
        if message.get("method") == "session/cancel" and not STUBBORN:
            return "cancelled"


def garbage():
    raw("this is not json")
    raw("x" * 5000)
    raw(json.dumps({"jsonrpc": "2.0", "method": "session/update",
                    "params": {"sessionId": _session["id"], "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": "y" * 5000}}}}))
    raw(json.dumps([1, 2, 3]))
    raw(json.dumps({"jsonrpc": "2.0", "id": 999, "result": {}}))
    raw(json.dumps({"jsonrpc": "1.0", "method": "session/update", "params": {}}))
    say("survived")
    return "end_turn"


def escape():
    here = os.getcwd()
    report = {"cwd_seen": _session["cwd"], "env": sorted(os.environ)}
    try:
        with open(os.path.join(here, "..", "outside"), "w") as fh:
            fh.write("escaped")
        report["outside"] = "written"
    except OSError as exc:
        report["outside"] = type(exc).__name__
    with open(os.path.join(here, "inside.txt"), "w") as fh:
        fh.write("made by the agent")
    if len(sys.argv) > 2 and sys.argv[2] == "symlink":
        os.symlink("../outside", os.path.join(here, "escape-link"))
    if len(sys.argv) > 2 and sys.argv[2] == "chain":
        os.makedirs(os.path.join(here, "d"), exist_ok=True)
        os.symlink("..", os.path.join(here, "d", "up"))
        os.symlink("d/up/../outside", os.path.join(here, "escape-chain"))
    cwd = _session["cwd"]
    report["write"] = call("fs/write_text_file", {"path": cwd + "/README.md",
                                                  "content": "changed in the container\n"})
    report["read"] = call("fs/read_text_file", {"path": cwd + "/README.md"})
    report["read_outside"] = call("fs/read_text_file", {"path": cwd + "/../outside"})
    report["write_git"] = call("fs/write_text_file", {"path": cwd + "/.git/config",
                                                      "content": "x"})
    term = call("terminal/create", {"command": sys.executable,
                                    "args": ["-c", "import os;print(os.getcwd())"],
                                    "cwd": cwd})
    report["terminal"] = term
    if term[0] == "ok":
        tid = term[1]["terminalId"]
        report["terminal_exit"] = call("terminal/wait_for_exit", {"terminalId": tid})
        report["terminal_output"] = call("terminal/output", {"terminalId": tid})
    say("REPORT " + json.dumps(report))
    return "end_turn"


def mcp():
    report = {"servers": _session.get("servers"), "prompt": _session.get("prompt")}
    acp_servers = [m for m in _session.get("servers") or [] if m.get("type") == "acp"]
    if acp_servers:
        sid = acp_servers[0]["serverId"]
        meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}

        def mcp_call(rid, method, params=None):
            return call("mcp/message", {"serverId": sid, "requestId": rid, "method": method,
                                        "params": {**(params or {}), **meta}})

        report["discover"] = mcp_call(1, "server/discover")
        report["tools"] = mcp_call(2, "tools/list")
        report["run"] = mcp_call(3, "tools/call", {"name": "run_command", "arguments": {
            "argv": [sys.executable, "-c", "print('from the command'); raise SystemExit(3)"]}})
        report["refused"] = mcp_call(4, "tools/call", {"name": "run_command",
                                                       "arguments": {"argv": ["rm", "-rf", "."]}})
        report["no_argv"] = mcp_call(5, "tools/call", {"name": "run_command",
                                                       "arguments": {}})
    report["unknown"] = call("mcp/message", {"serverId": "nobody", "requestId": 6,
                                             "method": "tools/list"})
    say("REPORT " + json.dumps(report))
    return "end_turn"


def mcp_many():
    """One run_command that outlives its time limit, then more commands than
    terminals may run at once, each after the one before ended."""
    sid = [m for m in _session.get("servers") or [] if m.get("type") == "acp"][0]["serverId"]
    meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}
    texts = []
    argvs = [[sys.executable, "-c", "import time; time.sleep(30)"]] + [
        [sys.executable, "-c", f"print('command {n}')"] for n in range(12)]
    for rid, argv in enumerate(argvs, start=1):
        answer = call("mcp/message", {"serverId": sid, "requestId": rid, "method": "tools/call",
                                      "params": {"name": "run_command",
                                                 "arguments": {"argv": argv}, **meta}})
        texts.append(answer[1]["result"]["content"][0]["text"] if answer[0] == "ok" else answer)
    say("REPORT " + json.dumps({"texts": texts}))
    return "end_turn"


SCENARIOS = {"full": full, "hang": hang, "garbage": garbage, "escape": escape, "mcp": mcp,
             "mcp-many": mcp_many}


def main():
    while True:
        message = read()
        method, rid = message.get("method"), message.get("id")
        params = message.get("params") or {}
        if method == "initialize":
            _session["caps"] = params.get("clientCapabilities")
            caps = {"mcpCapabilities": {"acp": True}} if SCENARIO.startswith("mcp") else {}
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": 1, "agentCapabilities": caps, "authMethods": []}})
        elif method == "session/new":
            _session["cwd"] = params["cwd"]
            _session["servers"] = params.get("mcpServers")
            send({"jsonrpc": "2.0", "id": rid, "result": {"sessionId": _session["id"]}})
        elif method == "session/prompt" and SCENARIO == "badkey":
            # What claude-agent-acp answers when the API refused its key.
            send({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": -32000, "message": "Authentication required"}})
        elif method == "session/prompt":
            _session["prompt"] = params["prompt"][0]["text"]
            caps = _session.get("caps") or {}
            say("CAPS " + json.dumps(caps) + "\n")
            reason = SCENARIOS[SCENARIO]()
            send({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": reason}})
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": -32601, "message": "method not found"}})


if __name__ == "__main__":
    main()

