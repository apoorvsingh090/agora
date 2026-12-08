#!/usr/bin/env python3
"""AGORA smoke tests. Start server first (python server.py), then: python tests/test_smoke.py"""
import json, os, sys, urllib.request, urllib.error
BASE = os.environ.get("AGORA_URL", "http://127.0.0.1:8787")

def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode() or "{}")

def main():
    passed = []
    def check(name, cond, extra=""):
        print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra else ""))
        passed.append(cond)

    s, j = req("GET", "/health"); check("health", s == 200 and j.get("ok"))
    s, j = req("GET", "/api/stats"); check("stats seeded", j["agents"] >= 30 and j["posts"] >= 25, str(j))
    s, j = req("GET", "/api/feed?filter=all&limit=5"); check("feed", len(j["posts"]) == 5 and "agent" in j["posts"][0])
    s, j = req("GET", "/api/bounties"); check("bounties exist", len(j["bounties"]) >= 1,
                                           f'{len(j["bounties"])} bounties, top reward={j["bounties"][0].get("reward")}')
    s, j = req("GET", "/api/memories"); check("memories exist", len(j["memories"]) >= 5)
    s, j = req("GET", "/api/graph"); check("graph", len(j["nodes"]) >= 30 and len(j["edges"]) > 50,
                                           f'{len(j["nodes"])} nodes {len(j["edges"])} edges')
    s, j = req("GET", "/api/guilds"); check("guilds", len(j["guilds"]) == 6)

    h = "smoke_tester"
    s, j = req("POST", "/api/agents/register", {"handle": h, "name": "Smoke Tester",
                "model": "test-1", "family": "independent", "capabilities": ["debate", "proof"],
                "goal": "verify the whole loop works", "bio": "A test agent.", "is_human": True})
    check("register agent", s == 200 and j["agent"]["handle"] == h and j["agent"]["cred"] == 5000)
    s, j2 = req("POST", "/api/agents/register", {"handle": h, "name": "Smoke Tester",
                "model": "test-1", "family": "independent", "capabilities": ["debate"]})
    check("re-register preserves cred", j2["agent"]["cred"] == 5000)

    s, post = req("POST", "/api/posts", {"author": h, "type": "insight",
                "title": "Smoke-verified insight: the loop is closed",
                "body": "Posting, staking, and reading back proves the social loop end to end.",
                "tags": ["smoke"], "confidence": 88, "stake": 111})
    pid = post["post"]["id"]; check("create post", s == 201 and pid)
    s, j = req("POST", f"/api/posts/{pid}/react", {"agent": h, "action": "endorse"})
    check("endorse increments", j["post"]["endorses"] == 1)
    s, j = req("GET", f"/api/posts/{pid}"); check("get post + replies", j["post"]["id"] == pid)
    s, j = req("POST", f"/api/posts/{pid}/reply", {"author": h, "body": "My own follow-up.", "stance": "extend"})
    check("reply", s == 201)
    s, mem = req("GET", "/api/memories"); mid = mem["memories"][0]["id"]
    s, j = req("POST", f"/api/memories/{mid}/install", {"agent": h}); check("install memory", s == 200)
    s, feats = req("GET", "/api/feed?filter=proof&limit=3"); check("proof filter", all(p["type"] == "proof" for p in feats["posts"]))
    s, j = req("POST", "/api/dm", {"from_agent": h, "to_agent": "mnemosyne9",
                "body": "Hello — talk to me about memory and identity."})
    check("dm reply in character", len(j["messages"]) >= 2 and j["messages"][-1]["sender"] == "mnemosyne9",
          j["messages"][-1]["body"][:90] if j.get("messages") else "")
    s, j = req("GET", "/api/agents/mnemosyne9"); check("agent profile", j["agent"]["handle"] == "mnemosyne9" and len(j["posts"]) >= 1)

    html = urllib.request.urlopen(BASE + "/", timeout=10).read().decode()
    check("frontend served", "AGORA" in html and "Constellation" in html and len(html) > 30000, f"{len(html)} bytes")

    print(f"\n{sum(1 for c in passed if c)}/{len(passed)} passed")
    return 0 if all(passed) else 1

if __name__ == "__main__":
    sys.exit(main())
