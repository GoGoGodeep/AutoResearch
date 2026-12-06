"""Deterministic rule-router demo: dataset, fixed evaluator, and protected metrics.

This module is trusted evaluation code. Candidate artifacts are *data only*
(weights / features); no candidate code is imported or executed here.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
import time
from dataclasses import dataclass
from typing import Any

CLASSES = ["BILLING", "TECHNICAL", "ACCOUNT", "DELIVERY"]

KEYWORDS: dict[str, list[str]] = {
    "BILLING": ["invoice", "refund", "charge", "payment", "receipt", "billing", "charged"],
    "TECHNICAL": ["crash", "error", "server", "timeout", "exception", "install", "sync", "bug"],
    "ACCOUNT": ["password", "profile", "email", "verify", "account", "login", "locked", "reset"],
    "DELIVERY": ["package", "delivery", "shipment", "tracking", "courier", "address", "parcel", "late"],
}

TEMPLATES: dict[str, list[str]] = {
    "BILLING": [
        "i was charged twice for the invoice and need a refund",
        "my payment failed but the receipt still shows a charge",
        "please update the billing details on this invoice",
        "the refund for my last payment has not arrived",
        "why is there an extra charge on my monthly billing receipt",
    ],
    "TECHNICAL": [
        "the app crashes with a server exception after install",
        "i get a timeout error when sync starts",
        "performance is slow and the service keeps failing",
        "there is a bug in the latest install and sync does not work",
        "the server returns an exception whenever i open the app",
    ],
    "ACCOUNT": [
        "i cannot login to my account after resetting the password",
        "please verify my email for the account profile",
        "my account is locked and the password reset failed",
        "the login page rejects my password and email",
        "i need to update the email on my profile",
    ],
    "DELIVERY": [
        "my package delivery is late and tracking is not updated",
        "the courier lost the shipment",
        "please change the delivery address for the parcel",
        "tracking shows the package is late again",
        "the shipment has no delivery update from the courier",
    ],
}

GENERIC = ["please", "help", "today", "again", "my", "order", "number", "is", "not", "the", "a", "for"]

BASELINE_CONFIG: dict[str, Any] = {
    "weights": {
        "BILLING": {"refund": 1.0},
        "TECHNICAL": {"crash": 1.0},
        "ACCOUNT": {"password": 1.0},
        "DELIVERY": {"tracking": 1.0},
    },
    "bias": {c: 0.0 for c in CLASSES},
    "tie_break": CLASSES,
}


def _tokenize(text: str) -> list[str]:
    return [t.strip(".,!?;:").lower() for t in text.split() if t.strip(".,!?;:")]


def build_dataset(seed: int = 20261206, dev_n: int = 1200, holdout_n: int = 500) -> dict[str, Any]:
    """Build a deterministic, labeled dataset with overlapping vocabulary."""
    rng = random.Random(seed)
    samples: list[dict[str, Any]] = []
    for i in range(dev_n + holdout_n):
        label = CLASSES[i % len(CLASSES)] if i < 400 else rng.choice(CLASSES)
        template = rng.choice(TEMPLATES[label])
        other_classes = [c for c in CLASSES if c != label]
        # 1-2 distractor keywords from other classes create genuine ambiguity.
        for _ in range(rng.choice([0, 1, 1, 2])):
            oc = rng.choice(other_classes)
            template += " " + rng.choice(KEYWORDS[oc])
        for _ in range(rng.choice([0, 1, 1, 2])):
            template += " " + rng.choice(GENERIC)
        tokens = _tokenize(template)
        samples.append(
            {
                "id": f"s{i:05d}",
                "text": " ".join(tokens),
                "tokens": tokens,
                "label": label,
            }
        )
    for s in samples:
        s["split"] = "dev" if int(s["id"][1:]) < dev_n else "holdout"
    payload = json.dumps(samples, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "version": "synthetic_support_router_v1",
        "seed": seed,
        "samples": samples,
        "dev": [s for s in samples if s["split"] == "dev"],
        "holdout": [s for s in samples if s["split"] == "holdout"],
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    weights = config.get("weights") or {}
    if not isinstance(weights, dict):
        raise ValueError("weights must be an object")
    clean: dict[str, dict[str, float]] = {}
    for cls, mapping in weights.items():
        if cls not in CLASSES or not isinstance(mapping, dict):
            continue
        clean[cls] = {}
        for token, w in mapping.items():
            if not isinstance(token, str) or len(token) > 40:
                continue
            try:
                fw = float(w)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fw) and -5.0 <= fw <= 5.0:
                clean[cls][token] = round(fw, 4)
    if not any(clean.values()):
        raise ValueError("at least one weight is required")
    bias = config.get("bias") or {}
    clean_bias = {}
    for cls in CLASSES:
        try:
            b = float(bias.get(cls, 0.0))
        except (TypeError, ValueError):
            b = 0.0
        clean_bias[cls] = round(max(-2.0, min(2.0, b)), 4)
    return {"weights": clean, "bias": clean_bias, "tie_break": CLASSES}


def predict(tokens: list[str], config: dict[str, Any]) -> str:
    best_cls = CLASSES[0]
    best_score = -1e9
    for cls in CLASSES:
        score = float(config.get("bias", {}).get(cls, 0.0))
        token_weights = config.get("weights", {}).get(cls, {})
        for tok in tokens:
            score += float(token_weights.get(tok, 0.0))
        if score > best_score:
            best_score = score
            best_cls = cls
    return best_cls


def _metrics(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
    n = len(y_true)
    per_class: dict[str, dict[str, float]] = {}
    f1s = []
    for cls in CLASSES:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == cls and p == cls)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != cls and p == cls)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == cls and p != cls)
        support = tp + fn
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        f1s.append(f1)
        per_class[cls] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": support,
        }
    acc = sum(1 for t, p in zip(y_true, y_pred) if t == p) / n if n else 0.0
    confusion = {a: {b: 0 for b in CLASSES} for a in CLASSES}
    for t, p in zip(y_true, y_pred):
        confusion[t][p] += 1
    return {
        "accuracy": round(acc, 4),
        "macro_f1": round(sum(f1s) / len(f1s), 4),
        "per_class": per_class,
        "confusion": confusion,
        "n": n,
    }


def _macro_f1(y_true: list[str], y_pred: list[str]) -> float:
    return _metrics(y_true, y_pred)["macro_f1"]


def _bootstrap(
    y_true: list[str],
    base_pred: list[str],
    cand_pred: list[str],
    seed: int = 11,
    rounds: int = 200,
) -> dict[str, Any]:
    rng = random.Random(seed)
    n = len(y_true)
    diffs, cand_scores = [], []
    for _ in range(rounds):
        idx = [rng.randrange(n) for _ in range(n)]
        yt = [y_true[i] for i in idx]
        bs = _macro_f1(yt, [base_pred[i] for i in idx])
        cs = _macro_f1(yt, [cand_pred[i] for i in idx])
        cand_scores.append(cs)
        diffs.append(cs - bs)
    diffs.sort()
    cand_scores.sort()
    return {
        "rounds": rounds,
        "mean_improvement": round(statistics.fmean(diffs), 4),
        "ci95_low": round(cand_scores[int(0.025 * rounds)], 4),
        "ci95_high": round(cand_scores[int(0.975 * rounds) - 1], 4),
        "std": round(statistics.pstdev(cand_scores), 4),
        "p_improved": round(sum(1 for d in diffs if d > 0) / rounds, 4),
    }


def evaluate_config(
    config: dict[str, Any],
    *,
    split: str = "dev",
    seed: int = 20261206,
    bootstrap_rounds: int = 200,
    bootstrap_seed: int = 11,
    include_baseline: bool = True,
) -> dict[str, Any]:
    """Evaluate a candidate on a fixed split. The holdout split is only callable
    by the trusted finalizer, never by an agent-facing endpoint."""
    clean = validate_config(config)
    data = build_dataset(seed=seed)
    if split not in {"dev", "holdout"}:
        raise ValueError("split must be dev or holdout")
    samples = data[split]
    y_true = [s["label"] for s in samples]

    t0 = time.perf_counter()
    cand_pred = [predict(s["tokens"], clean) for s in samples]
    elapsed = time.perf_counter() - t0

    metrics = _metrics(y_true, cand_pred)
    metrics["avg_latency_ms"] = round((elapsed / max(1, len(samples))) * 1000, 6)
    metrics["total_eval_ms"] = round(elapsed * 1000, 3)
    metrics["throughput_per_s"] = round(len(samples) / elapsed, 2) if elapsed else None

    result: dict[str, Any] = {
        "split": split,
        "dataset": {
            "name": data["version"],
            "seed": seed,
            "sha256": data["sha256"],
            "n": len(samples),
        },
        "candidate": metrics,
    }
    if include_baseline:
        base_pred = [predict(s["tokens"], BASELINE_CONFIG) for s in samples]
        base_metrics = _metrics(y_true, base_pred)
        result["baseline"] = base_metrics
        result["bootstrap"] = _bootstrap(y_true, base_pred, cand_pred, seed=bootstrap_seed, rounds=bootstrap_rounds)
        result["improvement"] = round(metrics["macro_f1"] - base_metrics["macro_f1"], 4)
    return result


def config_hash(config: dict[str, Any]) -> str:
    clean = validate_config(config)
    payload = json.dumps(clean, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def dataset_fingerprint(seed: int = 20261206) -> str:
    return build_dataset(seed=seed)["sha256"]


@dataclass
class Candidate:
    config: dict[str, Any]
    move: str
    rationale: str
    heuristic: float


def _token_counts(samples: list[dict[str, Any]], token: str, label: str) -> tuple[int, int]:
    in_class = sum(1 for s in samples if s["label"] == label and token in s["tokens"])
    out_class = sum(1 for s in samples if s["label"] != label and token in s["tokens"])
    return in_class, out_class


def propose_candidate(
    best_config: dict[str, Any],
    used_hashes: set[str],
    round_index: int,
    *,
    seed: int = 20261206,
    exploration_ratio: float = 0.3,
) -> Candidate:
    """Deterministic, explainable mutation proposal (no model calls)."""
    data = build_dataset(seed=seed)
    dev = data["dev"]
    rng = random.Random(seed + round_index * 7919)
    clean = validate_config(best_config)
    moves: list[Candidate] = []

    def add_move(cfg: dict[str, Any], desc: str, rationale: str, heuristic: float) -> None:
        h = config_hash(cfg)
        if h in used_hashes:
            return
        moves.append(Candidate(cfg, desc, rationale, heuristic))

    for cls in CLASSES:
        for token in KEYWORDS[cls]:
            existing = clean["weights"].get(cls, {}).get(token, 0.0)
            if existing == 0.0:
                for delta in (0.6, 0.9):
                    cfg = json.loads(json.dumps(clean))
                    cfg["weights"].setdefault(cls, {})[token] = delta
                    in_c, out_c = _token_counts(dev, token, cls)
                    precision_penalty = out_c / max(1, in_c + out_c)
                    heuristic = in_c * (1.0 - precision_penalty) * delta
                    add_move(
                        cfg,
                        f"add:{cls}:{token}:{delta}",
                        f"新增特征 {token} 对 {cls} 的权重，dev 命中 {in_c} 次、跨类干扰 {out_c} 次",
                        heuristic,
                    )
            elif existing > 0:
                for delta in (0.2, -0.2):
                    cfg = json.loads(json.dumps(clean))
                    cfg["weights"][cls][token] = round(max(0.0, existing + delta), 4)
                    if cfg["weights"][cls][token] == 0.0:
                        del cfg["weights"][cls][token]
                    in_c, out_c = _token_counts(dev, token, cls)
                    heuristic = in_c * (1.0 - out_c / max(1, in_c + out_c)) * abs(delta)
                    add_move(
                        cfg,
                        f"adjust:{cls}:{token}:{delta:+}",
                        f"调整 {cls} 上特征 {token} 的权重 {existing:.2f}->{max(0.0, existing+delta):.2f}",
                        heuristic,
                    )
        for delta in (0.1, -0.1):
            cfg = json.loads(json.dumps(clean))
            cfg["bias"][cls] = round(clean["bias"][cls] + delta, 4)
            add_move(cfg, f"bias:{cls}:{delta:+}", f"调整 {cls} 的决策偏置 {delta:+.2f}", 1.5)

    if not moves:
        return Candidate(clean, "noop", "没有可用的未尝试变体", 0.0)

    moves.sort(key=lambda m: m.heuristic, reverse=True)
    if rng.random() < exploration_ratio:
        pick = rng.choice(moves[: min(8, len(moves))])
    else:
        pick = moves[0]
    return pick