import re
import json
from flask import Flask, request, jsonify

app = Flask(__name__)


def normalize_whitespace(s):
    return re.sub(r'\s+', ' ', s.strip())


def canonicalize(obj):
    """Recursively normalize a value for comparison: sort dict keys,
    drop the request_id tracing field, and collapse whitespace-only
    differences inside string values."""
    if isinstance(obj, dict):
        return {
            k: canonicalize(v)
            for k, v in sorted(obj.items())
            if k != "request_id"
        }
    elif isinstance(obj, list):
        return [canonicalize(v) for v in obj]
    elif isinstance(obj, str):
        return normalize_whitespace(obj)
    else:
        return obj


def step_signature(step):
    tool = step.get("tool")
    args_canon = canonicalize(step.get("args", {}))
    return (tool, json.dumps(args_canon, sort_keys=True))


def check_consecutive_repeat(sigs):
    """3+ identical (tool, canonical-args) signatures in a row at the tail."""
    if len(sigs) < 3:
        return False
    last = sigs[-1]
    count = 1
    i = len(sigs) - 2
    while i >= 0 and sigs[i] == last:
        count += 1
        i -= 1
    return count >= 3


def check_two_step_cycle(sigs):
    """Trailing 6+ steps forming a strict A,B,A,B,A,B alternation."""
    if len(sigs) < 6:
        return False
    tail = sigs[-6:]
    a = tail[0]
    b = tail[1]
    if a == b:
        return False  # not a genuine 2-distinct-value cycle
    expected = [a, b, a, b, a, b]
    return tail == expected


@app.route("/check", methods=["POST"])
def check():
    try:
        data = request.get_json(force=True)
        budget_tokens = data["budget_tokens"]
        steps = data.get("steps", [])

        total_tokens = sum(s.get("tokens_used", 0) for s in steps)
        if total_tokens >= budget_tokens:
            return jsonify({
                "decision": "halt",
                "reason": f"Cumulative tokens_used ({total_tokens}) has reached the budget ({budget_tokens})."
            })

        sigs = [step_signature(s) for s in steps]

        if check_consecutive_repeat(sigs):
            return jsonify({
                "decision": "halt",
                "reason": "Same tool called 3+ times in a row with functionally identical arguments."
            })

        if check_two_step_cycle(sigs):
            return jsonify({
                "decision": "halt",
                "reason": "Trailing steps show a repeating 2-step A/B cycle with no progress."
            })

        return jsonify({
            "decision": "continue",
            "reason": "Under budget and no loop pattern detected in trailing steps."
        })

    except (KeyError, TypeError) as e:
        return jsonify({"decision": "halt", "reason": f"Malformed request: {e}"}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
