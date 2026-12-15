"""Talk to a board running Zw Device Bridge over one serial connection."""
import argparse
import hashlib
import json
import re
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

import serial


PREFIX = b"@ZW:"


def verify_target(status, mac, elf_sha):
    if mac and status.get("mac", "").casefold() != mac.casefold():
        raise RuntimeError("Wi-Fi station MAC mismatch")
    if elf_sha and status.get("elf_sha", "").casefold() != elf_sha.casefold():
        raise RuntimeError("running firmware ELF fingerprint mismatch")


class Console:
    def __init__(self, port, log=None):
        self.port = port
        self.log = log
        self.partial = bytearray()

    def request(self, command, *, request_id=None, timeout=5, **args):
        request_id = request_id or uuid.uuid4().hex
        frame = {"id": request_id, "cmd": command, **args}
        encoded = PREFIX + json.dumps(frame, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 1024:
            raise ValueError("serialized command exceeds the firmware's line limit")
        line = encoded + b"\n"
        self.port.write(line)
        deadline = time.monotonic() + timeout
        read_retry_at = time.monotonic() + timeout / 2 if command in (
            "status", "capabilities", "memory", "audio_status", "screen_chunk"
        ) else None
        while time.monotonic() < deadline:
            if read_retry_at is not None and time.monotonic() >= read_retry_at:
                # Diagnostics can interleave with a reply on USB. Repeating a
                # read is safe even if the first request was already processed.
                self.port.write(line)
                read_retry_at = None
            raw = self.port.read_until(size=8192)
            if self.log and raw:
                self.log.write(raw)
                self.log.flush()
            self.partial.extend(raw)
            if not self.partial.endswith(b"\n"):
                if len(self.partial) > 8192:
                    self.partial.clear()
                continue
            _, found, payload = self.partial.rpartition(PREFIX)
            self.partial.clear()
            if not found:
                continue
            try:
                reply = json.loads(payload)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(reply, dict) and reply.get("id") == request_id:
                if reply.get("ok") is not True:
                    if reply.get("error") == "pending":
                        # The device rejected this request before dispatching it.
                        # A timed-out request may have run, so it is never resent.
                        time.sleep(0.025)
                        if time.monotonic() < deadline:
                            self.port.write(line)
                        continue
                    raise RuntimeError(f"{command}: {reply.get('error', 'unknown_error')}")
                return reply
        raise TimeoutError(f"{command}: no matching reply")


def run_chat(console, text):
    if not text.strip() or len(text.encode("utf-8")) > 256 or "\0" in text:
        raise ValueError("question must contain 1–256 UTF-8 bytes and no NUL")
    turn = uuid.uuid4().hex
    started = time.monotonic()
    elapsed_ms = {}
    last = {}
    session_id = None
    stage = "connect_or_send"
    result = {"turn": turn, "passed": False, "elapsed_ms": elapsed_ms}
    try:
        console.request("chat", request_id=turn, timeout=20, text=text)
        elapsed_ms["dispatched"] = round((time.monotonic() - started) * 1000)
        until = started + 60
        while time.monotonic() < until:
            last = console.request("status")
            if last.get("turn") != turn or not last.get("channel_open") or not last.get("session_id"):
                raise RuntimeError("turn or session closed before completion")
            if session_id is None:
                session_id = last["session_id"]
            elif last["session_id"] != session_id:
                raise RuntimeError("voice session changed during the turn")

            output = last.get("downlink") and last.get("audio_output_frames", 0) > 0
            drained = last.get("playback_idle") and last.get("tts_stop")
            checks = {
                "reply_text": last.get("reply_text"),
                "downlink": last.get("downlink"),
                "audio_output": output,
                "tts_stop": last.get("tts_stop"),
                "playback_drained": drained,
            }
            for label, seen in checks.items():
                if seen:
                    elapsed_ms.setdefault(label, round((time.monotonic() - started) * 1000))
            stage = next((label for label, seen in checks.items() if not seen), "cleanup")
            if stage == "cleanup":
                try:
                    console.request("close", turn=turn)
                except RuntimeError as error:
                    if str(error) != "close: playback_busy":
                        raise
                    # The device rejected this close before changing the turn.
                    # Recheck the same turn once playback has drained again.
                    result["close_busy_retries"] = result.get("close_busy_retries", 0) + 1
                    elapsed_ms.pop("playback_drained", None)
                    time.sleep(0.4)
                    continue
                final = console.request("status")
                result["final"] = final
                if final.get("state") != "idle" or final.get("channel_open") or final.get("turn"):
                    raise RuntimeError("device did not return to idle")
                result["passed"] = True
                break
            time.sleep(0.4)
        else:
            raise TimeoutError("turn exceeded 60 seconds")
    except (RuntimeError, OSError) as error:
        result.update(stage=stage, error=str(error))
        try:
            console.request("cancel", timeout=3, turn=turn)
        except (RuntimeError, OSError) as cleanup_error:
            result["cancel_error"] = str(cleanup_error)
    result["last"] = last
    if "first_tts_output_ms" in last:
        result["device_tts_output_ms"] = {
            "first": last["first_tts_output_ms"],
            "last": last["last_tts_output_ms"],
        }
    return result


def read_screenshot(console, capture, path):
    capture_id = capture["id"]
    try:
        size = capture["size"]
        chunk_size = capture["chunk_size"]
        if not 0 < size <= 96 * 1024 or not 0 < chunk_size <= 384:
            raise RuntimeError("invalid screenshot length")
        image = bytearray()
        for offset in range(0, size, chunk_size):
            chunk = console.request("screen_chunk", capture=capture_id, offset=offset)
            data = bytes.fromhex(chunk["data"])
            if chunk["offset"] != offset or len(data) != min(chunk_size, size - offset):
                raise RuntimeError("mismatched screenshot chunk")
            image.extend(data)
        if not image.startswith(b"\xff\xd8") or not image.endswith(b"\xff\xd9"):
            raise RuntimeError("incomplete JPEG screenshot")
        path.write_bytes(image)
        return {**capture, "file": str(path), "sha256": hashlib.sha256(image).hexdigest()}
    finally:
        console.request("screen_release", capture=capture_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--mac", help="Expected Wi-Fi station MAC for status or chat")
    parser.add_argument("--elf-sha", help="Expected ELF SHA-256 prefix as returned by the firmware status")
    parser.add_argument("action", choices=(
        "ping", "status", "capabilities", "memory", "audio_status", "chat", "screen", "key", "reboot"
    ))
    parser.add_argument("--text", default="请用一句话介绍你自己。")
    parser.add_argument("--out", type=Path, help="Destination JPEG for screen")
    parser.add_argument("--key", help="Physical page key for key")
    parser.add_argument("--confirm", action="store_true", help="Confirm the software restart")
    args = parser.parse_args()
    if args.action in ("chat", "key", "reboot") and not args.mac:
        parser.error("--mac is required for writes")
    if args.action == "reboot" and not args.confirm:
        parser.error("--confirm is required for reboot")
    if args.elf_sha and not re.fullmatch(r"[0-9a-fA-F]{8,16}", args.elf_sha):
        parser.error("--elf-sha requires 8–16 hex digits matching the firmware status length")
    if args.action == "ping" and (args.mac or args.elf_sha):
        parser.error("ping does not return status for target identity checks")
    if args.action == "screen" and not args.out:
        parser.error("--out is required for screen")
    if args.action == "key" and not args.key:
        parser.error("--key is required for key")
    try:
        with ExitStack() as stack:
            log = stack.enter_context(args.log.open("ab")) if args.log else None
            port = serial.Serial(port=None, baudrate=115200, timeout=0.2, write_timeout=2)
            port.dtr = False
            port.rts = False
            port.port = args.port
            port.open()
            stack.callback(port.close)
            console = Console(port, log)
            if args.action in ("chat", "screen", "key", "memory", "capabilities", "audio_status", "reboot"):
                status = console.request("status")
                verify_target(status, args.mac, args.elf_sha)
                if args.action == "chat":
                    result = run_chat(console, args.text)
                    result["initial"] = status
                elif args.action == "screen":
                    result = read_screenshot(console, console.request("screen", timeout=12), args.out)
                elif args.action == "key":
                    result = console.request("key", key=args.key)
                elif args.action == "reboot":
                    result = console.request("reboot", confirm=True)
                else:
                    result = console.request(args.action)
            else:
                result = console.request(args.action)
                verify_target(result, args.mac, args.elf_sha)
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0 if result.get("passed", result.get("ok")) else 1
    except (KeyError, ValueError, RuntimeError, OSError) as error:
        print(json.dumps({"passed": False, "error": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
