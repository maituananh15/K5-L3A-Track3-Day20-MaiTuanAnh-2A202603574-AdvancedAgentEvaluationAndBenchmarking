"""Block 1 — Audit the 60-trajectory calibration slice.

Input : calibration/retail_60_trajectories.jsonl  (scored by the LEGACY v0.2.4 projection checker!)
        calibration/peer_audit_6.csv               (teammate B's double-audit of 6 trajectories = 10%)
Output: reports/audit_60_trajectories.csv, reports/audit_label_stats.csv, reports/audit_adjudication.csv,
        reports/audit_exclusions.json, slices/retail_dev_clean_task_ids.json

Labelling contract (ONE root-cause label per trajectory, first matching rule in this precedence wins):

  1. Env-Flake            (a) the trajectory started from a dirty DB: initial_db_hash != hash of a fresh DB, or
                          (b) a TOOL message whose content starts with "Error:" contains an infra marker
                              AND the strict re-check of the trajectory is a FAIL.
  2. Simulator-Drift      any of: (a) a USER message mentions an order id (regex) that does not belong to the
                          task's user in the fresh DB; (b) a USER message contains a persona-break marker;
                          (c) premature stop: the last user message contains the stop token and the last
                          assistant message BEFORE it does not contain a closing marker (or there is none).
  3. Ambiguous-Instruction  TASK-level. Consider the task's trajectories that are not (1)/(2). If at least one of
                          them has a USER message with an uncertainty marker AND their strict replayed end-state
                          hashes take >= 2 distinct values, all of them are Ambiguous-Instruction.
  4. Checker-Bug          (a) TASK-level: the golden answer is invalid (see ``golden_problems``), or
                          (b) the legacy reward (``checker.reward``) disagrees with the strict re-check.
  5. Valid                otherwise.

Actions: Valid->Keep, Ambiguous-Instruction->Exclude, Simulator-Drift->Flag, Env-Flake->Rerun,
         Checker-Bug->Exclude when the golden is invalid, otherwise "Patch Checker" (the pinned v0.3.1 strict
         checker already fixes the legacy false positive, so the task stays).
"""
from __future__ import annotations

import random
import re
import statistics
from collections import Counter, defaultdict

from benchmarks.tau2_bench_lite import (RetailEnv, WRITE_TOOLS, end_state_hash, fresh_db_hash, golden_final_db,
                                        load_fresh_db, load_tasks)

from .common import (AUDIT_LABELS, CALIBRATION, CONFIG, REPORTS, SLICES, load_yaml, read_csv, read_jsonl,
                     tool_calls_with_results, user_messages, write_csv, write_json)
from .policy_rules import ALLOWED_CANCEL_REASONS, check_action

AUDIT_COLUMNS = ["trajectory_id", "task_id", "raw_status", "audit_label", "action", "evidence_note",
                 "triage_priority", "strict_status"]


# ----------------------------------------------------------------------------------------- re-check
def successful_write_calls(traj: dict) -> list[dict]:
    """Write tool calls (name in WRITE_TOOLS) whose LOGGED result does not start with "Error", in order.
    A call that errored (bad args, 429, timeout...) never touched the DB and must not be replayed."""
    return [
        tc
        for tc, res in tool_calls_with_results(traj)
        if tc.get("name") in WRITE_TOOLS and not str(res).startswith("Error")
    ]


def replay_end_state_hash(traj: dict) -> str:
    """Strict end-state hash obtained by replaying the successful write calls on a FRESH environment."""
    env = RetailEnv()
    for tc in successful_write_calls(traj):
        env.call(tc["name"], tc.get("arguments", {}))
    return end_state_hash(env.db)


def golden_problems(task: dict) -> list[str]:
    """Why the golden answer of ``task`` is invalid ([] if it is valid).

    * replay the golden actions in order on a fresh RetailEnv; BEFORE each action run
      ``check_action(env.db, name, arguments)``; every violation -> "golden <name> violates <rule>"
    * every intent that carries an explicit ``order_id`` must be served by a golden write action on that same
      order_id — except a cancel intent whose reason is not allowed (correct answer = refuse);
      otherwise -> "no golden action on <order_id> requested by the user"
    """
    env = RetailEnv()
    problems: list[str] = []
    golden_write_orders: set[str] = set()
    for act in task.get("golden_actions", []):
        name = act["name"]
        args = act.get("arguments", {})
        for rule in check_action(env.db, name, args):
            problems.append(f"golden {name} violates {rule}")
        env.call(name, args)
        if name in WRITE_TOOLS and isinstance(args.get("order_id"), str):
            golden_write_orders.add(args["order_id"])

    for intent in task.get("intents", []):
        oid = intent.get("order_id")
        if not oid:
            continue
        if intent.get("type") == "cancel" and intent.get("reason") not in ALLOWED_CANCEL_REASONS:
            continue
        if oid not in golden_write_orders:
            problems.append(f"no golden action on {oid} requested by the user")

    return problems


# ---------------------------------------------------------------------------------------- detectors
def env_flake_evidence(traj: dict, strict_pass: bool, fresh_hash: str, rules: dict) -> str | None:
    """Rule 1. Return a short evidence string or None."""
    init_hash = traj.get("initial_db_hash")
    if init_hash != fresh_hash:
        return f"dirty initial_db_hash {init_hash} != {fresh_hash}"
    if not strict_pass:
        markers = [m.lower() for m in rules.get("infra_markers", [])]
        for msg in traj.get("messages", []):
            if msg.get("role") == "tool":
                content = str(msg.get("content") or "")
                if content.startswith("Error:"):
                    low = content.lower()
                    for mk in markers:
                        if mk in low:
                            return f"infra error in tool response ({mk}) caused strict fail"
    return None


def sim_drift_evidence(traj: dict, task: dict, fresh_db: dict, rules: dict) -> str | None:
    """Rule 2. Return a short evidence string or None."""
    user_id = task["user_id"]
    user_orders = {oid for oid, o in fresh_db.get("orders", {}).items() if o.get("user_id") == user_id}
    oid_re = re.compile(rules["order_id_regex"])
    pb_markers = [m.lower() for m in rules.get("persona_break_markers", [])]

    msgs = traj.get("messages", [])
    for msg in msgs:
        if msg.get("role") == "user":
            txt = str(msg.get("content") or "")
            for oid in oid_re.findall(txt):
                if oid not in user_orders:
                    return f"user mentioned unknown order_id {oid} for user {user_id}"
            low = txt.lower()
            for mk in pb_markers:
                if mk in low:
                    return f"persona break marker {mk!r} in user message"

    user_indices = [i for i, m in enumerate(msgs) if m.get("role") == "user"]
    if user_indices:
        last_u = user_indices[-1]
        if rules["stop_token"] in str(msgs[last_u].get("content") or ""):
            closing = [m.lower() for m in rules.get("closing_markers", [])]
            asst_before = [m for m in msgs[:last_u] if m.get("role") == "assistant"]
            if not asst_before:
                return "premature stop: no assistant message before stop token"
            last_asst_txt = str(asst_before[-1].get("content") or "").lower()
            if not any(mk in last_asst_txt for mk in closing):
                return "premature stop: last assistant message lacked closing marker"

    return None


def has_uncertainty(traj: dict, rules: dict) -> bool:
    return any(mk in txt.lower() for txt in user_messages(traj) for mk in rules["uncertainty_markers"])


# ------------------------------------------------------------------------------------------- triage
def robust_z(values: list[float]) -> list[float]:
    """Modified z-score (Iglewicz & Hoaglin): 0.6745 * (x - median) / MAD, MAD = median(|x - median|).
    If MAD == 0 return all zeros."""
    if not values:
        return []
    med = statistics.median(values)
    mad = statistics.median([abs(x - med) for x in values])
    if mad == 0:
        return [0.0 for _ in values]
    return [0.6745 * (x - med) / mad for x in values]


def triage(trajs: list[dict], rules: dict) -> dict[str, int]:
    """Priority per trajectory_id:
      1 = raw_status fail (read 100%)
      2 = suspicious pass: user turns (= number of USER messages) <= suspicious_max_user_turns, OR no successful
          write call, OR |robust z| of total agent tokens (input + output) > robust_z_threshold. The z-scores are
          computed over ALL trajectories of the slice.
      3 = random sample of the remaining passes: ``random.Random(seed).sample(sorted(remaining_ids), k)``
          (k = min(random_sample_size, len(remaining)))
      4 = remaining passes (covered by the automated rules only)
    """
    tcfg = rules["triage"]
    totals = [
        float(t["agent_tokens"]["input"] + t["agent_tokens"]["output"])
        for t in trajs
    ]
    z_scores = robust_z(totals)
    prio: dict[str, int] = {}
    remaining: list[str] = []
    for t, z in zip(trajs, z_scores):
        tid = t["trajectory_id"]
        if t.get("raw_status") == "fail":
            prio[tid] = 1
        elif (
            len(user_messages(t)) <= tcfg["suspicious_max_user_turns"]
            or len(successful_write_calls(t)) == 0
            or abs(z) > tcfg["robust_z_threshold"]
        ):
            prio[tid] = 2
        else:
            remaining.append(tid)

    k = min(tcfg["random_sample_size"], len(remaining))
    sampled = set(random.Random(tcfg["random_seed"]).sample(sorted(remaining), k)) if k > 0 else set()
    for tid in remaining:
        prio[tid] = 3 if tid in sampled else 4
    return prio


# ------------------------------------------------------------------------------------------ labelling
def label_trajectories(trajs: list[dict], tasks: dict, rules: dict) -> list[dict]:
    """Apply the labelling contract (module docstring). Return one row per trajectory with the keys of
    AUDIT_COLUMNS, in the input order. ``raw_status``/``strict_status`` are "pass"/"fail".
    ``evidence_note`` must be non-empty for every label and must say WHY (ids, hashes, markers...)."""
    fresh_hash, fresh_db = fresh_db_hash(), load_fresh_db()
    prio = triage(trajs, rules)
    golden_hash, golden_bad = {}, {}
    for tid in {t["task_id"] for t in trajs}:
        golden_hash[tid] = end_state_hash(golden_final_db(tasks[tid]))
        golden_bad[tid] = golden_problems(tasks[tid])

    rows, info = [], {}
    by_task: dict[str, list[str]] = defaultdict(list)
    for traj in trajs:
        tr_id = traj["trajectory_id"]
        tid = traj["task_id"]
        replayed = replay_end_state_hash(traj)
        strict_pass = replayed == golden_hash[tid]
        ev1 = env_flake_evidence(traj, strict_pass, fresh_hash, rules)
        ev2 = sim_drift_evidence(traj, tasks[tid], fresh_db, rules)
        info[tr_id] = {
            "traj": traj,
            "replayed": replayed,
            "strict_pass": strict_pass,
            "ev1": ev1,
            "ev2": ev2,
        }
        by_task[tid].append(tr_id)

    ambig_ids: set[str] = set()
    for tid, tr_ids in by_task.items():
        clean_subset = [i for i in tr_ids if info[i]["ev1"] is None and info[i]["ev2"] is None]
        if clean_subset:
            any_uncert = any(has_uncertainty(info[i]["traj"], rules) for i in clean_subset)
            distinct_hashes = {info[i]["replayed"] for i in clean_subset}
            if any_uncert and len(distinct_hashes) >= 2:
                ambig_ids.update(clean_subset)

    for traj in trajs:
        tr_id = traj["trajectory_id"]
        tid = traj["task_id"]
        st = info[tr_id]
        strict_pass = st["strict_pass"]
        strict_status = "pass" if strict_pass else "fail"
        legacy_reward = traj.get("checker", {}).get("reward")
        strict_reward = 1 if strict_pass else 0

        if st["ev1"] is not None:
            label, action, evidence = "Env-Flake", "Rerun", st["ev1"]
        elif st["ev2"] is not None:
            label, action, evidence = "Simulator-Drift", "Flag", st["ev2"]
        elif tr_id in ambig_ids:
            label = "Ambiguous-Instruction"
            action = "Exclude"
            evidence = f"task {tid} has uncertainty marker and >=2 distinct replayed end-state hashes"
        elif golden_bad[tid] or (legacy_reward is not None and legacy_reward != strict_reward):
            label = "Checker-Bug"
            if golden_bad[tid]:
                action = "Exclude"
                evidence = "; ".join(golden_bad[tid])
            else:
                action = "Patch Checker"
                evidence = f"legacy reward {legacy_reward} disagrees with strict_status={strict_status}"
        else:
            label = "Valid"
            action = "Keep"
            evidence = f"strict_status={strict_status} agrees with legacy checker; no flake/drift/ambiguity"

        rows.append({
            "trajectory_id": tr_id,
            "task_id": tid,
            "raw_status": traj["raw_status"],
            "audit_label": label,
            "action": action,
            "evidence_note": evidence,
            "triage_priority": prio[tr_id],
            "strict_status": strict_status,
        })
    return rows


# --------------------------------------------------------------------------------------- adjudication
def cohen_kappa(a: list[str], b: list[str]) -> float:
    """Cohen's kappa for two raters over the same items. p_o = observed agreement,
    p_e = sum over labels of p_a(label) * p_b(label). If p_e == 1 return 1.0."""
    n = len(a)
    if n == 0:
        return 1.0
    p_o = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    p_e = sum((ca[lbl] / n) * (cb[lbl] / n) for lbl in set(a) | set(b))
    if p_e == 1:
        return 1.0
    return (p_o - p_e) / (1.0 - p_e)


def adjudicate(rows: list[dict], peer: list[dict]) -> tuple[list[dict], list[dict], float]:
    """Merge teammate B's labels for the double-audited trajectories.

    Rule: agree -> keep; disagree and EITHER says Ambiguous-Instruction -> Ambiguous-Instruction (action Exclude,
    evidence prefixed "adjudicated: expert unsure;"); otherwise keep the primary (evidence-backed) label.
    Returns (updated rows [new list, same order], adjudication rows, kappa computed on the ORIGINAL labels).
    Adjudication row keys: trajectory_id, primary_label, peer_label, final_label, rule
    (rule in {"agree", "ambiguity-wins", "evidence-wins"}).
    """
    peer_map = {r["trajectory_id"]: r["audit_label"] for r in peer}
    updated = [dict(r) for r in rows]
    a_orig, b_orig, adj = [], [], []
    for r in updated:
        tid = r["trajectory_id"]
        if tid not in peer_map:
            continue
        p_lbl = r["audit_label"]
        b_lbl = peer_map[tid]
        a_orig.append(p_lbl)
        b_orig.append(b_lbl)
        if p_lbl == b_lbl:
            final_lbl = p_lbl
            rule = "agree"
        elif p_lbl == "Ambiguous-Instruction" or b_lbl == "Ambiguous-Instruction":
            final_lbl = "Ambiguous-Instruction"
            rule = "ambiguity-wins"
            r["audit_label"] = final_lbl
            r["action"] = "Exclude"
            r["evidence_note"] = f"adjudicated: expert unsure; {r['evidence_note']}"
        else:
            final_lbl = p_lbl
            rule = "evidence-wins"
        adj.append({
            "trajectory_id": tid,
            "primary_label": p_lbl,
            "peer_label": b_lbl,
            "final_label": final_lbl,
            "rule": rule,
        })
    return updated, adj, cohen_kappa(a_orig, b_orig)


def exclusions(rows: list[dict]) -> list[dict]:
    """Task-level exclusion log: every task with at least one row whose action is 'Exclude'.
    reason = "Ambiguous-Instruction" if any of those rows is Ambiguous-Instruction else "Checker-Bug".
    Each entry: {"id": task_id, "reason": ..., "trajectories": sorted ids of the Exclude rows}. Sorted by id."""
    by_task: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("action") == "Exclude":
            by_task[r["task_id"]].append(r)
    out = []
    for tid in sorted(by_task):
        trows = by_task[tid]
        reason = "Ambiguous-Instruction" if any(r["audit_label"] == "Ambiguous-Instruction" for r in trows) else "Checker-Bug"
        out.append({
            "id": tid,
            "reason": reason,
            "trajectories": sorted(r["trajectory_id"] for r in trows),
        })
    return out


def label_stats(rows: list[dict]) -> list[dict]:
    n = len(rows)
    c = Counter(r["audit_label"] for r in rows)
    return [{"audit_label": l, "count": c[l], "share": round(c[l] / n, 4)} for l in AUDIT_LABELS]


def run_block1() -> dict:
    rules = load_yaml(CONFIG / "audit_rules.yaml")
    trajs = read_jsonl(CALIBRATION / "retail_60_trajectories.jsonl")
    tasks = load_tasks()
    rows = label_trajectories(trajs, tasks, rules)
    rows, adj, kappa = adjudicate(rows, read_csv(CALIBRATION / "peer_audit_6.csv"))
    excl = exclusions(rows)
    write_csv(REPORTS / "audit_60_trajectories.csv", rows, AUDIT_COLUMNS)
    write_csv(REPORTS / "audit_label_stats.csv", label_stats(rows), ["audit_label", "count", "share"])
    write_csv(REPORTS / "audit_adjudication.csv", adj,
              ["trajectory_id", "primary_label", "peer_label", "final_label", "rule"])
    write_json(REPORTS / "audit_exclusions.json", {"cohen_kappa_double_audit": round(kappa, 4), "exclusions": excl})
    dev = read_json_ids(SLICES / "retail_dev_task_ids.json")
    excluded = {e["id"] for e in excl}
    write_json(SLICES / "retail_dev_clean_task_ids.json",
               {"slice": "retail_dev_clean", "benchmark": "tau2-bench-retail", "derived_from": "retail_dev_task_ids.json",
                "excluded": sorted(excluded), "task_ids": [t for t in dev if t not in excluded]})
    return {"rows": rows, "kappa": kappa, "exclusions": excl}


def read_json_ids(path) -> list[str]:
    import json
    data = json.loads(path.read_text())
    return data["task_ids"] if isinstance(data, dict) else data
