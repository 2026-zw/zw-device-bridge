"""Run configurable Zw Device Bridge scenarios over one USB serial connection."""

import argparse
import json
import math
import statistics
import time
import uuid
from pathlib import Path

import serial

import zwbridge as smoke


def idle(status):
    return status["state"] == "idle" and not status["channel_open"] and status["playback_idle"]


class Runner:
    def __init__(self, console, directory, mac, elf):
        self.console = console
        self.directory = directory
        self.mac = mac
        self.elf = elf
        self.interrupt_command = "cancel"

    def status(self):
        status = self.console.request("status")
        smoke.verify_target(status, self.mac, self.elf)
        return status

    def wait(self, predicate, timeout, message):
        deadline = time.monotonic() + timeout
        while True:
            status = self.status()
            if predicate(status):
                return status
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{message}, state={status['state']}, page={status.get('page')}")
            time.sleep(0.25)

    def screen(self, name, capture=None):
        capture = capture or self.console.request("screen", timeout=12)
        return smoke.read_screenshot(self.console, capture, self.directory / f"{name}.jpg")

    def interrupt(self, question, name):
        turn = uuid.uuid4().hex
        capture = None
        closed = False
        try:
            self.console.request("chat", request_id=turn, text=question, timeout=20)
            self.wait(lambda s: s.get("turn") == turn and s["state"] == "speaking" and
                      s.get("first_tts_output_ms") and s.get("reply"), 25, "no TTS to interrupt")
            capture = self.console.request("screen", timeout=12)
            before = self.status()
            if before.get("turn") != turn or before["state"] != "speaking" or before["tts_stop"]:
                raise RuntimeError("speech ended before cancellation")
            self.console.request(self.interrupt_command, turn=turn)
            closed = True
            after = self.wait(idle, 8, "device did not recover after cancellation")
            image = self.screen(name + "-speaking", capture)
            capture = None
            return {"before": before, "after": after, "speaking_screen": image}
        finally:
            if capture:
                self.console.request("screen_release", capture=capture["id"])
            if not closed:
                self.recover()

    def recover(self):
        status = self.status()
        if turn := status.get("turn"):
            self.console.request("cancel", turn=turn)
        return self.wait(idle, 8, "device not ready for the next case")

    def execute(self, steps, name, evidence):
        for step in steps:
            action = step["action"]
            item = {"action": action}
            evidence.append(item)
            if action == "wait":
                page = step.get("page")
                if step.get("unlock") and self.status().get("page") == "lock_screen":
                    self.console.request("key", key="onoff")
                item["status"] = self.wait(
                    lambda s: idle(s) and (page is None or s.get("page") == page),
                    step.get("timeout", 25), f"did not reach idle on {page or 'current page'}")
            elif action == "key":
                self.console.request("key", key=step["key"])
                item["key"] = step["key"]
                time.sleep(step.get("settle", 0.4))
            elif action == "screen":
                item["capture"] = self.screen(name + "-" + step["name"])
            elif action == "chat":
                chat = smoke.run_chat(self.console, step["question"])
                item["chat"] = chat
                if not chat["passed"] or not chat["last"].get("reply") or not chat.get("device_tts_output_ms"):
                    raise RuntimeError(f"chat failed at {chat.get('stage', 'TTS verification')}: {chat.get('error', '')}")
                timing = chat["device_tts_output_ms"]
                if not 0 < timing["first"] <= timing["last"]:
                    raise RuntimeError("invalid device TTS timing")
            elif action == "interrupt":
                item["interrupt"] = self.interrupt(step["question"], name)


def validate(plan):
    if not isinstance(plan.get("cases"), list) or not plan["cases"]:
        raise ValueError("scenario needs at least one case")
    supported = {"wait", "key", "screen", "chat", "interrupt"}
    names = set()
    for case in plan["cases"]:
        name = case["name"]
        if not name.isascii() or not name.replace("-", "").isalnum() or name in names:
            raise ValueError("case names must be unique ASCII alphanumeric names with optional hyphens")
        names.add(name)
        repeat = case.get("repeat", 1)
        if type(repeat) is not int or not 1 <= repeat <= 100 or not case["steps"]:
            raise ValueError(f"invalid repeat or missing steps in {name}")
        for step in case["steps"]:
            action = step.get("action")
            if action not in supported:
                raise ValueError(f"unknown action in {name}: {action}")
            if action == "screen" and not step["name"].replace("-", "").isalnum():
                raise ValueError(f"invalid screenshot name in {name}")
            if action in ("chat", "interrupt") and not 1 <= len(step["question"].strip().encode()) <= 256:
                raise ValueError(f"invalid question in {name}")


def summarize(results):
    latencies = []
    heaps = []
    by_case = {}
    for run in results:
        counts = by_case.setdefault(run["case"], {"passed": 0, "failed": 0})
        counts["passed" if run["passed"] else "failed"] += 1
        for step in run["steps"]:
            if status := step.get("status"):
                if "internal_min" in status:
                    heaps.append(status["internal_min"])
            if chat := step.get("chat"):
                if status := chat.get("last"):
                    if "internal_min" in status:
                        heaps.append(status["internal_min"])
                if run["passed"] and chat.get("passed"):
                    latencies.append(chat["device_tts_output_ms"]["first"])
            if interrupt := step.get("interrupt"):
                if "internal_min" in interrupt["after"]:
                    heaps.append(interrupt["after"]["internal_min"])
    passed = sum(r["passed"] for r in results)
    times = sorted(latencies)
    return {
        "passed": passed,
        "failed": len(results) - passed,
        "by_case": by_case,
        "successful_chat_samples": len(times),
        "first_tts_ms": {
            "min": min(times),
            "median": statistics.median(times),
            "p95_nearest_rank": times[math.ceil(0.95 * len(times)) - 1],
            "max": max(times),
        } if times else None,
        "internal_heap_low_water_bytes": min(heaps) if heaps else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--port", required=True)
    parser.add_argument("--mac", required=True)
    parser.add_argument("--elf-sha", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prepare-key", help="Optional key for a known initial UI state")
    args = parser.parse_args()
    plan = json.loads(args.scenario.read_text(encoding="utf-8"))
    validate(plan)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "scenario.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {"port": args.port, "mac": args.mac, "elf_sha": args.elf_sha, "runs": []}
    port = serial.Serial(port=None, baudrate=115200, timeout=0.2, write_timeout=2)
    port.dtr = False
    port.rts = False
    port.port = args.port
    try:
        port.open()
        with (args.out / "serial.log").open("wb") as log:
            runner = Runner(smoke.Console(port, log), args.out, args.mac, args.elf_sha)
            runner.console.request("ping")
            report["initial_status"] = runner.status()
            try:
                commands = runner.console.request("capabilities")["commands"]
            except RuntimeError as error:
                if str(error) not in ("capabilities: unknown_command", "capabilities: unsupported"):
                    raise
            else:
                report["commands"] = commands
                if "interrupt" in commands:
                    runner.interrupt_command = "interrupt"
                required_by_action = {
                    "key": {"key"},
                    "screen": {"screen", "screen_chunk", "screen_release"},
                    "chat": {"chat", "close", "cancel"},
                    "interrupt": {"chat", "cancel", "screen", "screen_chunk", "screen_release"},
                }
                required = set()
                for case in plan["cases"]:
                    for step in case["steps"]:
                        required.update(required_by_action.get(step["action"], set()))
                        if step["action"] == "wait" and step.get("unlock"):
                            required.add("key")
                if args.prepare_key:
                    required.add("key")
                missing = required.difference(commands)
                if missing:
                    raise RuntimeError(f"scenario requires unavailable commands: {', '.join(sorted(missing))}")
            runner.recover()
            if args.prepare_key:
                runner.console.request("key", key=args.prepare_key)
                report["prepare_key"] = args.prepare_key
                time.sleep(0.6)
            for case in plan["cases"]:
                for index in range(1, case.get("repeat", 1) + 1):
                    name = f"{case['name']}-{index:02d}"
                    run = {"case": case["name"], "round": index, "steps": [], "passed": False,
                           "serial_start_byte": log.tell()}
                    report["runs"].append(run)
                    try:
                        runner.execute(case["steps"], name, run["steps"])
                        run["passed"] = True
                    except (OSError, RuntimeError, ValueError, KeyError) as error:
                        run["error"] = str(error)
                        try:
                            run["failure_status"] = runner.status()
                            run["failure_screen"] = runner.screen(name + "-failure")
                        except (OSError, RuntimeError, ValueError, KeyError) as capture_error:
                            run["capture_error"] = str(capture_error)
                        run["recovered_status"] = runner.recover()
                    finally:
                        run["serial_end_byte"] = log.tell()
                    print(f"{name}: {'PASS' if run['passed'] else 'FAIL'}", flush=True)
                    time.sleep(plan.get("cooldown_seconds", 3))
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        report["error"] = str(error)
    finally:
        if port.is_open:
            port.close()
        report["summary"] = summarize(report["runs"])
        expected = sum(case.get("repeat", 1) for case in plan["cases"])
        report["summary"]["planned"] = expected
        report["passed"] = "error" not in report and report["summary"]["passed"] == expected
        (args.out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report["summary"], ensure_ascii=True), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
