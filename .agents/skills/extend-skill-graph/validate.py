#!/usr/bin/env python3
"""Validate a Skill Graph file against the contract in docs/specs/core-capabilities.md §1.

Usage: python3 -I validate.py [path/to/graph.json]
Exit code 0 = valid (warnings may still be printed), 1 = errors found.
"""
import json
import re
import sys
from collections import defaultdict

DEFAULT_PATH = "docs/example-skill-graph.json"
LEVELS = {0: "None", 1: "Basic", 2: "Intermediate", 3: "Advanced", 4: "Expert"}
GOAL_KINDS = {"role", "project", "stack"}
STRENGTHS = {"partial", "strong"}
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TOPIC_MINUTES = (15, 25)
REASON_MAX = 120


def main(path):
    errors, warnings = [], []
    err, warn = errors.append, warnings.append

    try:
        with open(path, encoding="utf-8") as f:
            g = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"ERROR: cannot read {path}: {e}")
        return 1

    if not isinstance(g.get("version"), str) or not g["version"]:
        err("version: must be a non-empty string")

    levels = {int(k): v for k, v in (g.get("levels") or {}).items()}
    names = {k: v.get("name") if isinstance(v, dict) else v for k, v in levels.items()}
    if names != LEVELS:
        err(f"levels: must name exactly {LEVELS}")
    for k, v in sorted(levels.items()):
        description = v.get("description") if isinstance(v, dict) else None
        if not isinstance(description, str) or not description.strip():
            err(f"levels[{k}]: must be {{name, description}} with a non-empty description")

    # nodes
    ids, names = set(), {}
    for i, n in enumerate(g.get("nodes", [])):
        nid, name = n.get("id"), n.get("name")
        if not isinstance(nid, int):
            err(f"nodes[{i}]: id must be an integer")
            continue
        if nid in ids:
            err(f"nodes[{i}]: duplicate id {nid}")
        ids.add(nid)
        if not isinstance(name, str) or not name.strip():
            err(f"nodes[{i}] (id {nid}): name must be a non-empty string")
            continue
        key = re.sub(r"[^a-z0-9+#]", "", name.lower())
        if key in names:
            warn(f"nodes: '{name}' (id {nid}) looks like a duplicate of id {names[key]}")
        names[key] = nid

    def ref(where, sid):
        if sid not in ids:
            err(f"{where}: unknown skill id {sid!r}")
            return False
        return True

    # prerequisites
    edges = defaultdict(set)
    seen = set()
    for i, p in enumerate(g.get("prerequisites", [])):
        w = f"prerequisites[{i}]"
        s, r, lvl = p.get("skill"), p.get("requires"), p.get("minLevel")
        ok = ref(w, s) & ref(w, r)
        if s == r:
            err(f"{w}: skill requires itself")
        if lvl not in (1, 2, 3, 4):
            err(f"{w}: minLevel must be 1-4, got {lvl!r}")
        if (s, r) in seen:
            err(f"{w}: duplicate prerequisite {s} -> {r}")
        seen.add((s, r))
        if ok and s != r:
            edges[s].add(r)

    # cycle detection (iterative DFS)
    WHITE, GREY, BLACK = 0, 1, 2
    color = defaultdict(int)
    for start in list(edges):
        if color[start]:
            continue
        stack = [(start, iter(edges[start]))]
        color[start] = GREY
        trail = [start]
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                color[node] = BLACK
                stack.pop()
                trail.pop()
            elif color[nxt] == GREY:
                cyc = trail[trail.index(nxt):] + [nxt]
                err(f"prerequisites: cycle {' -> '.join(map(str, cyc))}")
                color[nxt] = BLACK  # report each cycle once
            elif color[nxt] == WHITE:
                color[nxt] = GREY
                trail.append(nxt)
                stack.append((nxt, iter(edges[nxt])))

    # redundant prerequisites (A->C when A->B->...->C)
    def reachable(a, skip_direct):
        out, todo = set(), [b for b in edges[a] if b != skip_direct]
        while todo:
            x = todo.pop()
            if x in out:
                continue
            out.add(x)
            todo.extend(edges[x])
        return out

    for a in edges:
        for c in edges[a]:
            if c in reachable(a, c):
                warn(f"prerequisites: {a} -> {c} is implied by a longer chain")

    # transfers
    seen = set()
    for i, t in enumerate(g.get("transfers", [])):
        w = f"transfers[{i}]"
        a, b = t.get("from"), t.get("to")
        ref(w, a) and ref(w, b)
        if a == b:
            err(f"{w}: transfer from a skill to itself")
        if t.get("strength") not in STRENGTHS:
            err(f"{w}: strength must be one of {sorted(STRENGTHS)}")
        reason = t.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            err(f"{w}: reason is required")
        elif len(reason) > REASON_MAX:
            warn(f"{w}: reason is {len(reason)} chars (aim for <= {REASON_MAX})")
        if (a, b) in seen:
            err(f"{w}: duplicate transfer {a} -> {b}")
        seen.add((a, b))

    # goal templates
    gids = set()
    for i, goal in enumerate(g.get("goalTemplates", [])):
        w = f"goalTemplates[{i}]"
        gid = goal.get("id")
        if not isinstance(gid, str) or not SLUG.match(gid):
            err(f"{w}: id must be a kebab-case slug")
        elif gid in gids:
            err(f"{w}: duplicate id {gid}")
        gids.add(gid)
        if goal.get("kind") not in GOAL_KINDS:
            err(f"{w}: kind must be one of {sorted(GOAL_KINDS)}")
        if not isinstance(goal.get("name"), str) or not goal["name"].strip():
            err(f"{w}: name is required")
        target = goal.get("target") or []
        if not target:
            err(f"{w}: target must list at least one skill")
        tseen = set()
        for j, e in enumerate(target):
            tw = f"{w}.target[{j}]"
            ref(tw, e.get("skill"))
            if e.get("level") not in (1, 2, 3, 4):
                err(f"{tw}: level must be 1-4")
            if e.get("skill") in tseen:
                err(f"{tw}: skill listed twice")
            tseen.add(e.get("skill"))
        if len(target) > 10:
            warn(f"{w}: target has {len(target)} skills (aim for 4-10)")

    # topics
    tids = set()
    orders = defaultdict(list)
    for i, tp in enumerate(g.get("topics", [])):
        w = f"topics[{i}]"
        tid = tp.get("id")
        if not isinstance(tid, str) or not SLUG.match(tid):
            err(f"{w}: id must be a kebab-case slug")
        elif tid in tids:
            err(f"{w}: duplicate id {tid}")
        tids.add(tid)
        ref(w, tp.get("skill"))
        lvl = tp.get("level")
        if lvl not in (1, 2, 3, 4):
            err(f"{w}: level must be 1-4")
        m = tp.get("minutes")
        if not isinstance(m, int) or not TOPIC_MINUTES[0] <= m <= TOPIC_MINUTES[1]:
            err(f"{w}: minutes must be an integer {TOPIC_MINUTES[0]}-{TOPIC_MINUTES[1]}")
        if not isinstance(tp.get("title"), str) or not tp["title"].strip():
            err(f"{w}: title is required")
        for k, r in enumerate(tp.get("resources") or []):
            if not str(r.get("url", "")).startswith("https://"):
                err(f"{w}.resources[{k}]: url must be https")
        orders[(tp.get("skill"), lvl)].append(tp.get("order"))
    for (s, lvl), os_ in orders.items():
        if sorted(o for o in os_ if isinstance(o, int)) != list(range(1, len(os_) + 1)):
            err(f"topics: skill {s} level {lvl}: order must be 1..{len(os_)} with no gaps or repeats")

    # coverage hints
    for goal in g.get("goalTemplates", []):
        for e in goal.get("target") or []:
            s = e.get("skill")
            for lvl in range(1, (e.get("level") or 0) + 1):
                if (s, lvl) not in orders:
                    warn(f"goal {goal.get('id')}: skill {s} level {lvl} has no topics (path will use a placeholder step)")
                    break

    for w_ in warnings:
        print(f"WARN:  {w_}")
    for e_ in errors:
        print(f"ERROR: {e_}")
    print(f"{path}: {len(ids)} skills, {len(g.get('prerequisites', []))} prerequisites, "
          f"{len(g.get('transfers', []))} transfers, {len(g.get('goalTemplates', []))} goal templates, "
          f"{len(g.get('topics', []))} topics — {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH))
