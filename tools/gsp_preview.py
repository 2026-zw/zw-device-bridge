"""Compile the GSP controls example and verify a named input in the simulator."""
import argparse
import json
import subprocess
import sys
from pathlib import Path


class Simulator:
    def __init__(self, process):
        self.process = process
        self.next_id = 0
        self.events = []

    def call(self, method, **params):
        self.next_id += 1
        request = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}
        payload = json.dumps(request).encode("utf-8")
        self.process.stdin.write(f"Content-Length: {len(payload)}\r\n\r\n".encode() + payload)
        self.process.stdin.flush()
        while True:
            length = None
            while line := self.process.stdout.readline():
                if not line.strip():
                    break
                key, _, value = line.partition(b":")
                if key.lower() == b"content-length":
                    length = int(value)
            if length is None or not 0 < length <= 4 * 1024 * 1024:
                raise RuntimeError("invalid simulator frame")
            frame = json.loads(self.process.stdout.read(length))
            if frame.get("id") != self.next_id:
                self.events.append(frame)
                continue
            if "error" in frame:
                raise RuntimeError(f"{method}: {frame['error']}")
            return frame.get("result")


def screenshot(simulator, folder, name):
    path = folder / name
    result = simulator.call("screenshot", path=str(path), format="png")
    if not path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError(f"simulator did not write {path}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gspc", help="Use a local GSPC executable")
    parser.add_argument("--sim", help="Use a local simulator executable")
    parser.add_argument("--scene", type=Path, default=Path(__file__).resolve().parents[1] / "examples/gsp/controls.json")
    parser.add_argument("--font", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    gspc = [args.gspc] if args.gspc else [sys.executable, "-m", "gsp.execute", "--version", "0.13.0", "gspc"]
    sim = [args.sim] if args.sim else [sys.executable, "-m", "gsp.execute", "--version", "1.12.2", "sim"]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    scene = json.loads(args.scene.read_text(encoding="utf-8"))
    if not args.font.is_file():
        parser.error("--font must point to a readable outline font")
    scene["font"] = str(args.font.resolve())
    source = out / "scene.json"
    source.write_text(json.dumps(scene, ensure_ascii=False, indent=2), encoding="utf-8")
    bundle = out / "controls.gspb"
    header = out / "controls.h"
    subprocess.run([*gspc, "verify", "--platform-soc", "esp32s3", "--psram",
                    "--layout-check", "-o", str(out / "verify.json"), str(source)], check=True)
    subprocess.run([*gspc, "pack", str(source), "--platform-soc", "esp32s3", "--psram",
                    "--api-header", str(header), "-o", str(bundle)], check=True)
    api = out / "controls.api.json"
    with (out / "sim.stderr.log").open("wb") as log, subprocess.Popen(
            [*sim, "--bundle", str(bundle), "--headless", "--frames", "0",
             "--api-enable", "--api-json", str(api)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log) as process:
        simulator = Simulator(process)
        try:
            simulator.call("wait_property", name="display_switch", property="checked", value=False, max_frames=30)
            screenshot(simulator, out, "before.png")
            tap = simulator.call("tap_object", name="display_switch", require_verified=True)
            if not tap.get("target_verified"):
                raise RuntimeError("tap target was not verified")
            simulator.call("wait_property", name="display_switch", property="checked", value=True, max_frames=40)
            screenshot(simulator, out, "after.png")
            simulator.call("quit")
            if process.wait(timeout=5):
                raise RuntimeError("simulator quit with a failure")
        finally:
            if process.poll() is None:
                process.terminate()
    if (out / "before.png").read_bytes() == (out / "after.png").read_bytes():
        raise RuntimeError("switch did not change the captured frame")
    report = {"passed": True, "switch": "display_switch", "before": False, "after": True, "events": simulator.events}
    (out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
