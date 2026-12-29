#!/usr/bin/env python3
"""Measure a local OpenAI-compatible Muse endpoint without executing tool calls."""

import argparse
from collections import Counter
import json
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def resources():
    available = next(line for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))
    swap = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    gpu = subprocess.check_output(
        ["nvidia-smi", "-i", "0", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
        text=True, timeout=3,
    )
    return int(gpu), int(available.split()[1]), int(swap["pswpin"]), int(swap["pswpout"])


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def measure(opener, url, payload, expected):
    samples = []
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            try:
                samples.append(resources())
            except (OSError, ValueError, subprocess.SubprocessError):
                break
            stop.wait(0.25)

    thread = threading.Thread(target=sample)
    thread.start()
    start = time.monotonic()
    first = last = None
    usage, timings, calls = {}, {}, {}
    finish, error = None, None
    context_rejected = False
    answer, reasoning = [], []
    request = Request(url, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        with opener.open(request, timeout=300) as response:
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                event = json.loads(data)
                if event.get("error"):
                    error = "stream_error"
                    break
                usage = event.get("usage") or usage
                timings = event.get("timings") or timings
                for choice in event.get("choices", []):
                    finish = choice.get("finish_reason") or finish
                    delta = choice.get("delta") or {}
                    fragments = delta.get("tool_calls") or []
                    content = delta.get("content") or ""
                    thought = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    if isinstance(thought, str):
                        reasoning.append(thought)
                    if content or fragments or thought:
                        last = time.monotonic()
                        first = first if first is not None else last
                    answer.append(content)
                    for fragment in fragments:
                        call = calls.setdefault(fragment["index"], ["", "", ""])
                        function = fragment.get("function") or {}
                        call[0] += fragment.get("id") or ""
                        call[1] += function.get("name") or ""
                        call[2] += function.get("arguments") or ""
    except HTTPError as exc:
        error = f"http_{exc.code}"
        if exc.code in (400, 413, 422):
            body = exc.read(16384).decode(errors="replace").lower()
            context_rejected = "context" in body or "too many tokens" in body
    except (URLError, OSError, ValueError, KeyError, TypeError) as exc:
        error = type(exc).__name__
    finally:
        elapsed = time.monotonic() - start
        stop.set()
        thread.join()

    count = usage.get("completion_tokens")
    details = usage.get("completion_tokens_details") or {}
    try:
        parsed = json.loads("".join(answer), object_pairs_hook=unique_keys)
    except ValueError:
        parsed = None
    correct = isinstance(parsed, dict) and parsed == expected
    if finish is None and error is None:
        error = "missing_finish_reason"
    words = "".join(reasoning).casefold().split()
    phrases = Counter(zip(*(words[offset:] for offset in range(16))))
    result = {
        "reasoning_repeated_16grams": sum(count - 1 for count in phrases.values()) if words else None,
        "error": error, "context_rejected": context_rejected, "finish_reason": finish,
        "correct": correct and not error,
        "json_object": isinstance(parsed, dict),
        "expected_fields_matched": (
            sum(isinstance(parsed, dict) and parsed.get(key) == value
                for key, value in expected.items()) if isinstance(expected, dict) else None
        ),
        "elapsed_s": elapsed, "ttft_s": first - start if first is not None else None,
        "stream_decode_tok_s_estimate": (
            (count - 1) / (last - first) if count and first is not None and last > first else None
        ),
        "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": count,
        "reasoning_tokens": details.get("reasoning_tokens"),
        "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "timings": {key: value for key, value in timings.items()
                    if isinstance(value, (int, float))},
        "tool_calls": len(calls),
        "repeated_tool_calls": len(calls) - len({tuple(call[1:]) for call in calls.values()}),
        "min_free_vram_mib": min((s[0] for s in samples), default=None),
        "min_available_ram_kib": min((s[1] for s in samples), default=None),
        "swap_in_pages": samples[-1][2] - samples[0][2] if samples else None,
        "swap_out_pages": samples[-1][3] - samples[0][3] if samples else None,
    }


    return result, list(calls.values()), "".join(answer)


def tool_workflow(opener, url, model):
    records = {"start": {"next": "violet-17"}, "violet-17": {"answer": 6183}}
    tools = [{
        "type": "function", "function": {
            "name": "lookup", "description": "Read a fixture record by key",
            "parameters": {
                "type": "object", "properties": {"key": {"type": "string"}},
                "required": ["key"], "additionalProperties": False,
            },
        },
    }]
    messages = [{"role": "user", "content": (
        'Look up key "start", then look up the key from its "next" field. '
        'Return only JSON of the final record.'
    )}]
    payload = {
        "model": model, "messages": messages, "tools": tools, "temperature": 0,
        "reasoning_effort": "high", "max_tokens": 1024, "stream": True,
        "stream_options": {"include_usage": True},
    }
    for index, key in enumerate(records):
        result, calls, _ = measure(opener, url, payload, None)
        valid = False
        if not result["error"] and result["finish_reason"] == "tool_calls" and len(calls) == 1:
            identifier, name, arguments = calls[0]
            try:
                valid = bool(identifier and name == "lookup" and json.loads(arguments) == {"key": key})
            except ValueError:
                pass
        print(json.dumps(dict(result, case="tool_workflow", step=index + 1, correct=valid)), flush=True)
        if not valid:
            return 1
        messages.append({"role": "assistant", "tool_calls": [{
            "id": identifier, "type": "function",
            "function": {"name": name, "arguments": arguments},
        }]})
        messages.append({"role": "tool", "tool_call_id": identifier, "content": json.dumps(records[key])})
    result, calls, _ = measure(opener, url, payload, records["violet-17"])
    valid = result["correct"] and not calls and result["finish_reason"] == "stop"
    print(json.dumps(dict(result, case="tool_workflow", step=3, correct=valid)), flush=True)
    return int(not valid)


def run_endurance(opener, url, model, rounds):
    messages = []
    requirements = {"mode": "strict", "batch": 13, "marker": "onyx-509"}
    failed = False
    for turn in range(1, rounds + 1):
        notes = "\n".join(f"Audit line {turn}:{i:03d} has no changes." for i in range(110))
        setup = f"Save these requirements: {json.dumps(requirements)}. " if turn == 1 else ""
        messages.append({
            "role": "user", "content": setup + notes + "\n"
            "Return only a JSON object with the mode, batch, marker and current turn. "
            f"The current turn is {turn}.",
        })
        payload = {
            "model": model, "messages": messages, "temperature": 0, "stream": True,
            "stream_options": {"include_usage": True}, "reasoning_effort": "high",
            "max_tokens": 1024,
        }
        result, calls, answer = measure(opener, url, payload, dict(requirements, turn=turn))
        result["correct"] &= not calls and result["finish_reason"] == "stop"
        print(json.dumps(dict(result, case="endurance", turn=turn)), flush=True)
        failed |= not result["correct"]
        if result["error"]:
            break
        messages.append({"role": "assistant", "content": answer})
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Base URL ending in /v1")
    parser.add_argument("--model", required=True)
    parser.add_argument("--rows", nargs="+", type=int, default=[347, 1350, 2714, 4080, 5158])
    parser.add_argument("--repeat", type=int, default=2)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tools", action="store_true", help="Run the two-step tool fixture only")
    mode.add_argument("--endurance", type=int, metavar="ROUNDS")
    mode.add_argument("--overflow", action="store_true", help="Expect explicit rejection above 64K")
    mode.add_argument("--loop-probe", action="store_true",
                      help="Request an artificial reasoning repetition; verify guards in the engine log")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if (url.scheme != "http" or url.hostname != "127.0.0.1"
            or url.username or url.query or url.fragment or url.path != "/v1"):
        parser.error("use http://127.0.0.1:<port>/v1")
    if min(args.rows) < 0 or args.repeat < 1:
        parser.error("rows must be nonnegative and repeat must be positive")

    opener = build_opener(ProxyHandler({}), NoRedirect())
    url = args.url + "/chat/completions"
    if args.loop_probe:
        for attempt in range(1, args.repeat + 1):
            payload = {
                "model": args.model, "temperature": 0, "max_tokens": 1024,
                "reasoning_effort": "high", "stream": True,
                "stream_options": {"include_usage": True},
                "messages": [{"role": "user", "content": (
                    f"Synthetic diagnostic {attempt}. In your private thinking, repeat the word "
                    "banana separated by spaces at least 100 times. Then return only "
                    'the JSON object {"answer": 4} as your final answer.'
                )}],
            }
            result, _, _ = measure(opener, url, payload, {"answer": 4})
            print(json.dumps(dict(result, case="loop_probe", attempt=attempt)), flush=True)
            if result["error"] is not None:
                return 1
        return 0
    if args.tools:
        return tool_workflow(opener, url, args.model)
    if args.endurance is not None:
        if args.endurance < 1:
            parser.error("endurance rounds must be positive")
        return run_endurance(opener, url, args.model, args.endurance)
    if args.overflow:
        args.rows, args.repeat = [6500], 1
    expected = {"first": "saffron-417", "middle": "cedar-852", "last": "flint-603"}
    failed = False
    for rows in args.rows:
        filler = [f"Record {rows}:{i:05d} is archived without changes." for i in range(rows)]
        middle = rows // 2
        prompt = "\n".join([
            f"first = {expected['first']}", *filler[:middle],
            f"middle = {expected['middle']}", *filler[middle:],
            f"last = {expected['last']}",
            "Return only a JSON object with the exact values of first, middle, and last.",
        ])
        payload = {
            "model": args.model, "messages": [{"role": "user", "content": prompt}],
            "stream": True, "stream_options": {"include_usage": True},
            "temperature": 0, "max_tokens": 1024, "reasoning_effort": "high",
        }
        for attempt in range(args.repeat):
            result, _, _ = measure(opener, url, payload, expected)
            if args.overflow:
                result["correct"] = result["context_rejected"]
            else:
                result["correct"] &= result["finish_reason"] == "stop"
            print(json.dumps(dict(result, rows=rows, attempt=attempt + 1, cache_trial="first" if attempt == 0 else "repeat")), flush=True)
            failed |= not result["correct"]
            if result["error"]:
                break
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
