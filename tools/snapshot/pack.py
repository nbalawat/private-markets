"""Pack a captured snapshot (tools/snapshot/capture.cjs) into the read-only app's data files.

    python tools/snapshot/pack.py <raw.json> <dist-snapshot dir>

Writes <dist>/data/:
  index.json            personas captured and which map file is each one's
  r-<n>.json            one persona's map: "<investor>|<path>" (or "X|<explain path>") -> body hash
  b-<n>.json            response bodies by hash, stored once and sharded so a screen loads only what it shows
  shared.json           persona-independent paths (definitions, metric registry) -> body hash
and adds the page's title and search description to <dist>/index.html.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

SHARD_MB = 3  # body shards: small enough that a screen loads quickly


def body(text: str):
    try:
        return json.loads(text)
    except Exception:
        return {"detail": text[:500]}


def main(raw_path: str, dist: str) -> None:
    raw = json.load(open(raw_path))
    out = os.path.join(dist, "data")
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        os.remove(os.path.join(out, f))

    bodies: dict[str, list] = {}  # content hash -> [status, body]; identical bodies are stored once

    def put(status: int, text: str) -> str:
        v = [status, body(text)]
        h = hashlib.sha1(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
        bodies.setdefault(h, v)
        return h

    maps: dict[str, dict[str, str]] = {}
    for k, (status, text) in raw["responses"].items():
        persona, investor, path = k.split("|", 2)
        maps.setdefault(persona, {})[f"{investor}|{path}"] = put(status, text)
    explains: dict[str, dict[str, str]] = {}
    for k, (status, text) in raw["explains"].items():
        persona, path = k.split("|", 1)
        explains.setdefault(persona, {})[f"X|{path}"] = put(status, text)
    # GP staff all see every investor's numbers: personas captured without explanations reuse the admin's
    gp_admin = next((p for p in explains if p.endswith("@halcyon-crest.example")), None)
    for persona, m in maps.items():
        is_gp = persona.endswith("@halcyon-crest.example") or persona == "outsider@example.com"
        m.update(explains.get(persona) or (explains.get(gp_admin, {}) if is_gp else {}))
    shared = {path: put(s_, t) for k, (s_, t) in raw["shared"].items() for path in [k.split("|", 1)[1]]}

    total = sum(len(json.dumps(v, separators=(",", ":"))) for v in bodies.values())
    shards = max(1, -(-total // int(SHARD_MB * 1e6)))
    buckets: list[dict] = [{} for _ in range(shards)]
    for h, v in bodies.items():
        buckets[int(h[:8], 16) % shards][h] = v
    for n, b in enumerate(buckets):
        json.dump(b, open(os.path.join(out, f"b-{n}.json"), "w"), separators=(",", ":"))

    personas = {}
    for i, (persona, m) in enumerate(sorted(maps.items())):
        json.dump(m, open(os.path.join(out, f"r-{i}.json"), "w"), separators=(",", ":"))
        personas[persona] = f"r-{i}.json"
    json.dump(shared, open(os.path.join(out, "shared.json"), "w"), separators=(",", ":"))
    json.dump({"captured_at": raw["captured_at"], "data_as_of": "2026-09-30", "personas": personas, "body_shards": shards},
              open(os.path.join(out, "index.json"), "w"), indent=1)

    idx = os.path.join(dist, "index.html")
    html = open(idx).read()
    if "claude:search" not in html:
        html = html.replace("<title>Halcyon Crest · Private Markets</title>",
                            "<title>Private markets platform: live snapshot</title>\n"
                            '    <meta name="claude:search" content="A read-only, clickable snapshot of a private equity and private credit '
                            "reporting platform: an LP portal and a GP workbench with briefings, fund and loan pages, capital-call "
                            "workflows and an explanation behind every number. Switch between investor and manager personas. "
                            'All firms and figures are fictional." />', 1)
        open(idx, "w").write(html)

    sizes = sorted(((os.path.getsize(os.path.join(out, f)), f) for f in os.listdir(out)), reverse=True)
    print(f"{len(personas)} personas, {len(raw['responses'])} responses, {len(raw['explains'])} explanations, "
          f"{len(bodies)} distinct bodies in {shards} shards")
    print(f"data files: {len(sizes)}, total {sum(s for s, _ in sizes) / 1e6:.1f} MB, largest {sizes[0][1]} {sizes[0][0] / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
