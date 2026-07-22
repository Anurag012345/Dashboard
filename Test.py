"""Standalone probe to find the proxy's real ceiling. No app dependencies.

Run on the Linux box on a spare port (one you can reach via /proxy/<port>/):

    python3 proxy_ceiling_probe.py 8099

Then, from a terminal that can reach the proxy URL:

    # Test A - ABSOLUTE ceiling: sleep N seconds, then reply all at once.
    for n in 10 20 30 45 60 90 120; do
      echo -n "sleep ${n}s -> "
      curl -s -o /dev/null -w '%{http_code} in %{time_total}s\n' \
        --max-time 300 "https://<host>/proxy/8099/sleep/$n"
    done

    # Test B - IDLE vs ABSOLUTE: drip one byte every 5s for N seconds.
    for n in 30 60 120 180; do
      echo -n "drip ${n}s -> "
      curl -s -o /dev/null -w '%{http_code} in %{time_total}s\n' \
        --max-time 300 "https://<host>/proxy/8099/drip/$n"
    done

READING THE RESULT
  * Test A gives the ceiling: the largest N that returns 200. The first N that
    returns 504 is your hard limit.
  * Then compare Test B at the SAME N:
      - drip survives past the Test A ceiling  => timeout is IDLE-based.
        Streaming/SSE fixes it; early bytes keep the connection alive.
      - drip dies at the same N as sleep       => timeout is ABSOLUTE.
        Streaming will NOT help. Use WebSocket or async-and-poll.
  * curl reporting 000 rather than 504 means curl itself gave up (--max-time)
    or the connection was severed without an HTTP response - note which.
"""

import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


class Probe(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parts = self.path.strip("/").split("/")
        mode = parts[0] if parts else ""
        try:
            seconds = int(parts[1])
        except (IndexError, ValueError):
            seconds = 5

        if mode == "sleep":
            # Absolute test: no bytes at all until the very end.
            time.sleep(seconds)
            body = f"slept {seconds}s\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if mode == "drip":
            # Idle test: a byte every 5s so the connection is never idle long.
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")  # defeat nginx buffering
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            elapsed = 0
            while elapsed < seconds:
                chunk = f"tick {elapsed}\n".encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
                time.sleep(5)
                elapsed += 5
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
            return

        body = b"usage: /sleep/<seconds> or /drip/<seconds>\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("[probe] " + fmt % args + "\n")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    print(f"probe listening on 0.0.0.0:{port}", flush=True)
    HTTPServer(("0.0.0.0", port), Probe).serve_forever()
