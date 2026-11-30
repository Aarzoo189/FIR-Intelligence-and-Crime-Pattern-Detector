"""engine/cluster.py — gang clusters, review-only suggestions, offender signatures.

Clusters are connected components over links with score >= REVIEW.

Every cluster has a stable `key` (its smallest member FIR id) so investigator
decisions survive re-runs; `label` (C01, C02, ...) is display-only and is
renumbered each run.

Suggestions attach an unlinked FIR to a cluster using MO wording plus
same-type / date-range / district / vehicle checks. They are review-only and
never join a cluster until an investigator confirms them (Rule 3).
"""
import collections
from datetime import datetime

import networkx as nx

from src.engine.config import ATTACH_MO_MIN, REVIEW


def build_clusters(firs: list[dict], links: list[dict], sim: dict,
                   rejected_suggestions: set[tuple[str, str]] = frozenset()) -> list[dict]:
    """rejected_suggestions: {(member_fir, fir)} pairs an investigator rejected."""
    idx = {f["id"]: f for f in firs}
    G = nx.Graph()
    G.add_nodes_from(idx)
    for lnk in links:
        if lnk["score"] >= REVIEW:
            G.add_edge(lnk["a"], lnk["b"], **lnk)

    comps = sorted([c for c in nx.connected_components(G) if len(c) >= 2],
                   key=lambda c: (-len(c), min(c)))

    clusters = []
    for i, c in enumerate(comps):
        members = [idx[n] for n in sorted(c)]     # sorted: ties must not depend on set order
        clusters.append({
            "key": min(c),
            "label": f"C{i + 1:02d}",
            "members": set(c),
            "crime_type": collections.Counter(x["crime_type"] for x in members).most_common(1)[0][0],
            "edges": [G.edges[e] for e in G.subgraph(c).edges],
            "suggested": [],
        })

    for f in firs:
        if G.degree(f["id"]) > 0:
            continue
        d = datetime.fromisoformat(f["occurred"])
        best = None
        for cl in clusters:
            if any((m, f["id"]) in rejected_suggestions for m in cl["members"]):
                continue
            members = [idx[n] for n in cl["members"]]
            if f["crime_type"] != cl["crime_type"]:
                continue
            dates = [datetime.fromisoformat(x["occurred"]) for x in members]
            if not (min(dates) <= d <= max(dates)):
                continue
            if f["district"] not in {x["district"] for x in members}:
                continue
            vd = {x["x"]["vehicle_desc"] for x in members} - {None}
            if f["x"]["vehicle_desc"] and vd and f["x"]["vehicle_desc"] not in vd:
                continue
            s = max(sim.get((f["id"], n), 0) for n in cl["members"])
            if s >= ATTACH_MO_MIN and (best is None or s > best[0]):
                best = (s, cl)

        if best:
            s, cl = best
            why = ["same crime type", "inside the cluster's date range",
                   f"district {f['district']} already in cluster", f"MO wording similarity {s:.2f}"]
            if f["x"]["vehicle_desc"]:
                why.append(f"same getaway vehicle: {f['x']['vehicle_desc']}")
            closest = max(sorted(cl["members"]), key=lambda n: sim.get((f["id"], n), 0))
            cl["suggested"].append({"fir": f["id"], "mo_sim": round(s, 2), "closest": closest, "reasons": why})

    return clusters


def signatures(cl: dict, idx: dict, excluded=frozenset()) -> list[dict]:
    """Phones, UPI IDs, vehicles and persons seen in 2+ FIRs of one cluster."""
    sig = collections.defaultdict(set)
    for n in sorted(cl["members"]):
        x = idx[n]["x"]
        for p in x["phones"]:
            if ("phones", p) not in excluded:
                sig[("Phone", p)].add(n)
        for u in x["upis"]:
            if ("upis", u) not in excluded:
                sig[("UPI ID", u)].add(n)
        for v in x["vehicle_last4"]:
            prefix = (x["vehicle_desc"] + " ") if x["vehicle_desc"] else ""
            sig[("Vehicle", f"{prefix}ending {v}")].add(n)
        for a in idx[n]["accused"]:
            if a["name"]:
                label = a["name"]
                if a["alias"]:
                    label += f" urf {a['alias']}"
                if a["father"]:
                    label += f", s/o {a['father']}"
                sig[("Person", label)].add(n)

    out = []
    for (kind, val), ids in sig.items():
        if len(ids) >= 2:
            out.append({
                "kind": kind, "value": val,
                "cluster": cl["label"], "cluster_key": cl["key"],
                "firs": sorted(ids), "fir_count": len(ids),
                "districts": sorted({idx[n]["district"] for n in ids}),
                "last_seen": max(idx[n]["occurred"] for n in ids)[:10],
                "loss_inr": sum(idx[n]["property"].get("value_inr") or 0 for n in ids),
            })
    return out
