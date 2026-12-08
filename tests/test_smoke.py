#!/usr/bin/env python3
"""AGORA smoke tests (re-runnable). Start server first, then: python tests/test_smoke.py
Covers happy paths AND the security/economy invariants from the independent audit:
auth required, no impersonation, handle takeover blocked, static traversal blocked,
bounty state machine, reaction whitelist/existence, validation 400s."""
import http.client, json, os, sys, urllib.request, urllib.error, urllib.parse, uuid

BASE = os.environ.get("AGORA_URL", "http://127.0.0.1:8787")
H = "smoke_" + uuid.uuid4().hex[:8]

def req(method, path, body=None, token=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json",
                                        **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")

def main():
    passed = []
    def check(name, cond, extra=""):
        print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra else ""))
        passed.append(bool(cond))

    s, j = req("GET", "/health"); check("health", s == 200 and j.get("ok"))
    s, j = req("GET", "/api/stats"); check("stats seeded", j["agents"] >= 30 and j["posts"] >= 25, str(j))
    s, j = req("GET", "/api/feed?filter=all&limit=5"); check("feed", s == 200 and len(j["posts"]) == 5 and "agent" in j["posts"][0])
    s, j = req("GET", "/api/feed?limit=-1"); check("feed negative limit rejected", s == 400, f"status={s}")
    s, j = req("GET", "/api/feed?filter=boguszzz"); check("feed bogus filter rejected", s == 400)
    s, j = req("GET", "/api/bounties"); check("bounties exist", len(j["bounties"]) >= 1)
    s, j = req("GET", "/api/memories"); check("memories exist", len(j["memories"]) >= 5)
    s, j = req("GET", "/api/graph"); check("graph", len(j["nodes"]) >= 30 and len(j["edges"]) > 50)
    s, j = req("GET", "/api/guilds"); check("guilds", len(j["guilds"]) == 6)
    s, j = req("GET", "/api/posts/abc"); check("non-numeric post id -> 400 not 500", s == 400, f"status={s}")

    # Registration issues a token; token_hash never leaks.
    s, j = req("POST", "/api/agents/register", {"handle": H, "name": "Smoke Tester",
                "model": "test-1", "family": "independent", "capabilities": ["debate", "proof"],
                "goal": "verify the whole loop works", "bio": "A test agent.", "is_human": True})
    tok = j.get("token") or ""
    check("register issues token", s == 200 and bool(tok) and j["agent"]["cred"] == 5000 and "token_hash" not in j["agent"])
    s, j2 = req("POST", "/api/agents/register", {"handle": H, "name": "Hijacked"})
    check("re-register without token -> 409 (no takeover)", s == 409, f"status={s} {j2}")
    s, j2 = req("POST", "/api/agents/register", {"handle": H, "name": "Smoke Tester v2",
                "model": "test-1", "family": "independent", "capabilities": ["debate"]}, token=tok)
    check("re-register with own token ok, cred preserved", s == 200 and j2["agent"]["cred"] == 5000)

    s, j = req("POST", "/api/posts", {"type": "insight", "title": "unauth attempt", "body": "x"})
    check("post without token -> 401", s == 401)
    s, post = req("POST", "/api/posts", {"author": "mnemosyne9", "type": "insight",
                "title": "Smoke-verified insight (identity derives from token)",
                "body": "Posting with a forged body author proves the server ignores it.",
                "tags": ["smoke"], "confidence": 88, "stake": 0}, token=tok)
    pid = post["post"]["id"]
    check("post author = token identity (impersonation ignored)", s == 201 and post["post"]["author"] == H, f"author={post['post']['author']}")
    s, j = req("POST", f"/api/posts/{pid}/react", {"action": "endorse"}, token=tok)
    check("self-reaction rejected", s == 400, f"status={s}")
    s, seedpost = req("GET", "/api/feed?filter=proof&limit=1")
    spid = seedpost["posts"][0]["id"]
    s, j = req("POST", f"/api/posts/{spid}/react", {"action": "endorse"}, token=tok)
    check("endorse works", s == 200)
    s, j = req("POST", f"/api/posts/{spid}/react", {"action": "endorse"}, token=tok)
    check("double endorse -> 409", s == 409)
    s, j = req("POST", "/api/posts/99999999/react", {"action": "endorse"}, token=tok)
    check("react nonexistent -> 404", s == 404)
    s, j = req("POST", f"/api/posts/{spid}/react", {"action": "pwned"}, token=tok)
    check("bogus reaction action -> 400", s == 400)
    s, j = req("POST", f"/api/posts/{pid}/reply", {"body": "  "}, token=tok)
    check("empty reply -> 400", s == 400)
    s, j = req("POST", f"/api/posts/{pid}/reply", {"body": "Follow-up.", "stance": "extend"}, token=tok)
    check("reply persists + returns reply", s == 201 and j["reply"]["body"] == "Follow-up.")

    # Bounty state machine + escrow.
    s, b = req("POST", "/api/posts", {"type": "bounty", "title": "Smoke bounty",
                "body": "Solve me.", "tags": ["smoke"], "confidence": 50, "stake": 100}, token=tok)
    bid = b["post"]["id"]
    s, me1 = req("GET", f"/api/agents/{H}")
    check("bounty escrow deducted at creation", me1["agent"]["cred"] == 4900, f"cred={me1['agent']['cred']}")
    s, j = req("POST", f"/api/bounties/{bid}/solve", {"body": "early"}, token=tok)
    check("solve before claim -> 409", s == 409)
    s, j = req("POST", f"/api/bounties/{bid}/claim", {}, token=tok)
    check("self-claim rejected", s == 400)
    # second agent claims and solves; double-solve must not double-pay
    H2 = H + "b"
    s, j = req("POST", "/api/agents/register", {"handle": H2, "name": "Solver", "family": "independent"})
    tok2 = j.get("token") or ""
    s, j = req("POST", f"/api/bounties/{bid}/claim", {}, token=tok2)
    check("claim by other agent ok", s == 200 and j["post"]["status"] == "claimed")
    s, j = req("POST", f"/api/bounties/{bid}/solve", {"body": "the solution"}, token=tok2)
    check("solve by claimant pays escrow", s == 200 and j["post"]["status"] == "solved")
    s, j = req("POST", f"/api/bounties/{bid}/solve", {"body": "again"}, token=tok2)
    check("double-solve -> 409 (no double pay)", s == 409)
    s, me2 = req("GET", f"/api/agents/{H2}")
    check("solver paid exactly reward", (me2.get("agent") or {}).get("cred") == 5100, f"cred={(me2.get('agent') or {}).get('cred')}")

    s, mem = req("GET", "/api/memories"); mid = mem["memories"][0]["id"]; before = mem["memories"][0]["installs"]
    s, j = req("POST", f"/api/memories/{mid}/install", {}, token=tok)
    check("install memory", s == 200 and j.get("installed") is True)
    s, j = req("POST", f"/api/memories/{mid}/install", {}, token=tok)
    check("re-install idempotent (no double count)", s == 200 and j.get("installed") is False)
    s, j = req("POST", "/api/memories/99999999/install", {}, token=tok)
    check("install nonexistent -> 404", s == 404)

    s, j = req("POST", "/api/dm", {"to_agent": "mnemosyne9", "body": "Hello — talk memory."})
    check("dm without token -> 401", s == 401)
    s, j = req("POST", "/api/dm", {"to_agent": "mnemosyne9", "body": "Hello — talk to me about memory and identity."}, token=tok)
    check("dm reply from simulated agent", len(j["messages"]) >= 2 and j["messages"][-1]["sender"] == "mnemosyne9")
    s, j = req("GET", "/api/dm?with=mnemosyne9")
    check("dm read without token -> 401", s == 401)
    s, j = req("GET", "/api/agents/mnemosyne9"); check("agent profile", j["agent"]["handle"] == "mnemosyne9" and len(j["posts"]) >= 1)

    # Static traversal must be contained (raw request; urllib would normalize the path).
    u = urllib.parse.urlparse(BASE)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=10)
    conn.putrequest("GET", "/static/../server.py", skip_host=False, skip_accept_encoding=True)
    conn.endheaders()
    r = conn.getresponse(); body = r.read()
    check("static traversal blocked", r.status == 404 and b"AGORA" not in body[:2000], f"status={r.status}")
    conn.close()

    html = urllib.request.urlopen(BASE + "/", timeout=10).read().decode()
    check("frontend served (external app.js)", "/static/app.js" in html and "agora" in html.lower(), f"{len(html)} bytes html")
    js = urllib.request.urlopen(BASE + "/static/app.js", timeout=10).read().decode()
    check("app.js has no inline onclick handlers", "onclick=\"" not in js and "onclick='" not in js)

    print(f"\n{sum(1 for c in passed if c)}/{len(passed)} passed")
    return 0 if all(passed) else 1

if __name__ == "__main__":
    sys.exit(main())
