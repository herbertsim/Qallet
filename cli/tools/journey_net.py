#!/usr/bin/env python3
"""Public-network support for journey.sh and session_journey.py: request relay, check endpoint, budget, rate tables.

Usage:
  journey_net.py relay NETWORK LOG LABEL_FILE PORT_FILE   records every request of the executable (runs until stopped)
  journey_net.py rpc METHOD JSON_PARAMS                     one call to the check endpoint, prints the result as JSON
  journey_net.py config DIR NETWORK                                writes DIR/check.yml (mode 600) for solana and spl-token
  journey_net.py budget NETWORK FUNDER_ADDRESS              prints the SOL budget of both journeys
  journey_net.py report LOG                                 prints the request tables per step and for the run
The check endpoint is the URL in the file named by JOURNEY_CHECK_RPC_FILE; it is never printed.
"""
import collections
import http.client
import http.server
import json
import os
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PUBLIC = {"devnet": "https://api.devnet.solana.com", "mainnet": "https://api.mainnet-beta.solana.com"}
GENESIS = {"devnet": "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG",
           "mainnet": "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"}
LIMIT_TOTAL, LIMIT_METHOD, WINDOW = 100, 40, 16.0
TLS = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)


def check_url():
    """The private check endpoint."""
    with open(os.environ["JOURNEY_CHECK_RPC_FILE"]) as source:
        return source.read().strip()


def call(method, params, url=None):
    """One JSON-RPC call to the check endpoint, retried on 429 and transient network errors."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(6):
        try:
            request = urllib.request.Request(url or check_url(), body, {"content-type": "application/json"})
            reply = json.load(urllib.request.urlopen(request, timeout=30, context=TLS))
            break
        except (urllib.error.URLError, OSError):
            if attempt == 5:
                raise
            time.sleep(1 + attempt)
    if "error" in reply:
        raise RuntimeError(f"{method}: {reply['error']}")
    return reply["result"]


def rent(size, url=None):
    """The rent-exempt minimum of an account of `size` bytes, read from the endpoint."""
    return call("getMinimumBalanceForRentExemption", [size], url)


class Relay(http.server.ThreadingHTTPServer):
    """Forwards each request unchanged to the public endpoint and records it.

    hold_sends_after: sendTransactions of transactions past this number (their retries pass) are held until `released`.
    holding: every request is held until `released`, then its connection is dropped."""

    daemon_threads = True

    def __init__(self, network, log):
        self.upstream, self.log, self.label = PUBLIC[network], log, "-"
        self.lock, self.passed, self.hold_sends_after, self.holding = threading.Lock(), [], None, False
        self.released = threading.Event()
        super().__init__(("127.0.0.1", 0), RelayHandler)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    def record(self, row):
        with self.lock, open(self.log, "a") as out:
            out.write(json.dumps(row) + "\n")


class RelayHandler(http.server.BaseHTTPRequestHandler):
    """One request of the executable."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def forward(self, body):
        """One request on this client connection's own kept upstream connection, as the executable keeps one."""
        host = urllib.parse.urlsplit(self.server.upstream).hostname
        for attempt in (0, 1):
            if getattr(self, "upstream", None) is None:
                self.upstream = http.client.HTTPSConnection(host, timeout=60, context=TLS)
                self.server.record({"t": time.time(), "step": "-", "method": "(new upstream connection)",
                                    "status": 0, "ms": 0, "bytes": 0})
            try:
                self.upstream.request("POST", "/", body, {"content-type": "application/json",
                                                          "user-agent": "basalt-journey-relay"})
                answer = self.upstream.getresponse()
                return answer.status, answer.headers, answer.read()
            except (http.client.HTTPException, OSError):
                self.upstream.close()
                self.upstream = None
                if attempt:
                    raise

    def do_POST(self):
        server, start = self.server, time.time()
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        try:
            parsed = json.loads(body)
            methods = [r.get("method") for r in parsed] if isinstance(parsed, list) else [parsed.get("method")]
        except ValueError:
            methods = ["?"]
        label = server.label
        if callable(label):
            label = label()
        row = {"t": start, "step": label, "method": ",".join(map(str, methods))}
        if server.holding:
            server.released.wait()
            server.record(dict(row, status="held", ms=round((time.time() - start) * 1000), bytes=0))
            self.close_connection = True
            return
        if "sendTransaction" in methods and server.hold_sends_after is not None:
            transaction = parsed.get("params", [None])[0] if isinstance(parsed, dict) else None
            with server.lock:
                if transaction not in server.passed:
                    server.passed.append(transaction)
                held = len(server.passed) > server.hold_sends_after
            if held:
                server.released.wait()
                server.record(dict(row, status="held", ms=round((time.time() - start) * 1000), bytes=0))
                self.close_connection = True
                return
        try:
            status, headers, reply = self.forward(body)
        except (http.client.HTTPException, OSError) as error:
            server.record(dict(row, status="neterr", ms=round((time.time() - start) * 1000), bytes=0,
                               error=str(error)[:120]))
            self.close_connection = True
            return
        limits = {k.lower(): v for k, v in headers.items()
                  if "ratelimit" in k.lower() or k.lower() in ("retry-after", "x-rpc-node")}
        if status == 200 and methods == ["sendTransaction"]:
            try:
                row["sig"] = json.loads(reply).get("result")
            except ValueError:
                pass
        server.record(dict(row, status=status, ms=round((time.time() - start) * 1000), bytes=len(reply),
                           headers=limits))
        self.send_response(status)
        self.send_header("content-type", headers.get("content-type", "application/json"))
        for name in ("retry-after", "x-ratelimit-method-limit", "x-ratelimit-method-remaining",
                     "x-ratelimit-tier", "x-ratelimit-rps-limit", "x-ratelimit-rps-remaining"):
            if headers.get(name):
                self.send_header(name, headers[name])
        self.send_header("content-length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def serve(network, log, label_file, port_file):
    """The relay as a process for journey.sh; the step label is read from `label_file` on each request."""
    def label():
        try:
            with open(label_file) as source:
                return source.read().strip() or "-"
        except OSError:
            return "-"
    relay = Relay(network, log)
    relay.label = label
    with open(port_file + ".tmp", "w") as out:
        out.write(str(relay.server_port))
    os.replace(port_file + ".tmp", port_file)
    relay.thread.join()


def write_config(directory):
    """A solana CLI config naming the check endpoint, readable by its owner only."""
    path = os.path.join(directory, "check.yml")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(f"---\njson_rpc_url: \"{check_url()}\"\nwebsocket_url: \"\"\nkeypair_path: {os.path.abspath(os.environ['JOURNEY_FUNDER'])}\n"
                  "address_labels:\n  \"11111111111111111111111111111111\": System Program\ncommitment: confirmed\n")
    os.chmod(path, 0o600)
    print(path)


def genesis(network, config):
    """Refuses unless the check endpoint, read by the solana CLI through `config` and directly, is `network`."""
    import subprocess
    cli = subprocess.run(["solana", "--config", config, "genesis-hash"], capture_output=True, text=True).stdout.strip()
    direct = call("getGenesisHash", [])
    if not cli == direct == GENESIS[network]:
        sys.exit(f"the check endpoint is not {network} (solana CLI {cli or '-'}, direct {direct})")


# Account sizes in bytes: the wallet account, a receipt, a classic mint, Token-2022 mints (close authority;
# close authority and transfer fee), token accounts (classic, Token-2022, Token-2022 with transfer fee).
SIZES = {"wallet": 121, "receipt": 93, "mint": 82, "mint22": 202, "mint22fee": 314,
         "account": 165, "account22": 170, "account22fee": 178}
# The SOL each journey moves, in lamports, for the wallet: sends to fresh recipients, plan payments, stopped send.
WALLET_SENDS = {"journey.sh": 2 * 1_000_000 + 1_000_000 + 1_500_000 + 1_000_000,
                "session_journey.py": 1_000_000 + 1_000_000}
FEE_MARGIN = 500_000
TXS = {"journey.sh": (40, 34), "session_journey.py": (40, 40)}


def plan(network, url=None):
    """The budget of both journeys from rent read on the endpoint."""
    r = {k: rent(v, url) for k, v in SIZES.items()}
    r0, per_byte = rent(0, url), rent(1, url) - rent(0, url)
    fee_min = 3 * 5000 + r["receipt"] + r0
    rows = {}
    for name, tokens in (("journey.sh", ("", "22", "22fee")), ("session_journey.py", ("", "22", "22fee", ""))):
        atas = sum(r["account" + t] for t in tokens)
        mints = sum(r["mint" + t] for t in tokens)
        wallet = r["wallet"] + WALLET_SENDS[name]
        fee_key = fee_min + atas + FEE_MARGIN
        basalt_txs, funder_txs = TXS[name]
        leaves = wallet + fee_key + mints + atas + funder_txs * 5000
        stays = r["wallet"] + sum(r["mint"] for t in tokens if t == "")
        fees = basalt_txs * 5000 + funder_txs * 5000
        rows[name] = dict(wallet=wallet, fee_key=fee_key, mints=mints, atas=atas, leaves=leaves, stays=stays,
                          fees=fees, back=leaves - stays - fees, classic=sum(1 for t in tokens if t == ""))
    return per_byte, r, rows


def sol(lamports):
    return f"{lamports / 1e9:.9f}".rstrip("0").rstrip(".")


def budget(network, funder, only=None):
    """Prints the budget; returns the lamports that leave the funder."""
    per_byte, r, rows = plan(network)
    funder_balance = call("getBalance", [funder, {"commitment": "confirmed"}])["value"]
    print(f"budget on {network}: rent {per_byte:,} lamports per byte (read from the endpoint), funder {funder} "
          f"holds {sol(funder_balance)} SOL")
    print(f"{'journey':<20} {'wallet':>12} {'fee key':>12} {'mints':>12} {'token acc':>12} {'leaves':>12} "
          f"{'back':>12} {'stays':>12} {'fees':>10}")
    total = collections.Counter()
    for name, row in rows.items():
        if only and name != only:
            continue
        total.update(row)
        print(f"{name:<20} {row['wallet']:>12,} {row['fee_key']:>12,} {row['mints']:>12,} {row['atas']:>12,} "
              f"{row['leaves']:>12,} {row['back']:>12,} {row['stays']:>12,} {row['fees']:>10,}")
    print(f"{'total':<20} {'':>12} {'':>12} {'':>12} {'':>12} {total['leaves']:>12,} {total['back']:>12,} "
          f"{total['stays']:>12,} {total['fees']:>10,}")
    print(f"leaves the funder {sol(total['leaves'])} SOL, back {sol(total['back'])} SOL, not back "
          f"{sol(total['stays'] + total['fees'])} SOL (stays onchain {sol(total['stays'])}, fees at most "
          f"{sol(total['fees'])})")
    print(f"stays onchain for good: each wallet account ({r['wallet']:,}, {SIZES['wallet']} bytes, kept by the "
          f"program), each classic SPL mint ({r['mint']:,}, {SIZES['mint']} bytes: the classic token program cannot "
          "close a mint). Token-2022 mints are created closable and closed; every token account is closed; "
          "recipients, the fee key and the wallet's spendable SOL return to the funder.")
    if network == "mainnet":
        fits = total["leaves"] <= 50_000_000 and total["stays"] + total["fees"] <= 10_000_000
        print(f"mainnet limits 0.05 leaving and 0.01 not back: {'fits' if fits else 'DOES NOT FIT'}")
    if funder_balance < total["leaves"]:
        print(f"the funder holds less than what leaves it ({sol(funder_balance)} < {sol(total['leaves'])} SOL)")
    return total["leaves"], funder_balance


def windows(times):
    """The largest number of events in any WINDOW-second window."""
    times, best, low = sorted(times), 0, 0
    for high, t in enumerate(times):
        while t - times[low] >= WINDOW:
            low += 1
        best = max(best, high - low + 1)
    return best


def table(rows, title):
    """The request table of one group of rows."""
    methods = collections.Counter(r["method"] for r in rows)
    per_method = {m: windows([r["t"] for r in rows if r["method"] == m]) for m in methods}
    top = max(per_method.items(), key=lambda kv: kv[1]) if per_method else ("-", 0)
    refused = [r for r in rows if r["status"] == 429]
    slowest = max(rows, key=lambda r: r["ms"]) if rows else None
    span = rows[-1]["t"] + rows[-1]["ms"] / 1000 - rows[0]["t"] if rows else 0
    return dict(title=title, n=len(rows), methods=methods, peak=windows([r["t"] for r in rows]), top=top,
                refused=refused, slowest=slowest, span=span, bytes=sum(r["bytes"] for r in rows))


def load(log):
    rows = []
    if os.path.exists(log):
        with open(log) as source:
            rows = [json.loads(line) for line in source if line.strip()]
    return sorted(rows, key=lambda r: r["t"])


def connections(log):
    """Upstream connections the relay opened."""
    return sum(1 for r in load(log) if r["method"] == "(new upstream connection)")


def sent(log, step):
    """The signatures the endpoint accepted during a step."""
    if not os.path.exists(log):
        return []
    with open(log) as rows:
        rows = [json.loads(line) for line in rows if line.strip()]
    return sorted({r["sig"] for r in rows if r.get("step") == step and r.get("sig")})


def report(log):
    """Per step and whole-run tables, 429 answers and the limits the endpoint reported."""
    opened = connections(log)
    rows = [r for r in load(log) if r["method"] != "(new upstream connection)"]
    print(f"upstream connections opened: {opened}")
    steps = list(dict.fromkeys(r["step"] for r in rows))
    print(f"requests of the executable through the relay ({len(rows)}), limits {LIMIT_TOTAL} per {WINDOW:.0f} s in "
          f"total and {LIMIT_METHOD} per {WINDOW:.0f} s for one method")
    print(f"{'step':<28} {'req':>4} {'peak10s':>7} {'1-method peak10s':>28} {'429':>4} {'slowest ms':>26} "
          f"{'s':>6} {'KB':>6}")
    groups = [table([r for r in rows if r["step"] == s], s) for s in steps] + [table(rows, "whole run")]
    for g in groups:
        slow = f"{g['slowest']['ms']} {g['slowest']['method']}"[:26] if g["slowest"] else "-"
        top = f"{g['top'][1]} {g['top'][0]}"[:28]
        print(f"{g['title']:<28} {g['n']:>4} {g['peak']:>7} {top:>28} {len(g['refused']):>4} {slow:>26} "
              f"{g['span']:>6.1f} {g['bytes'] / 1024:>6.0f}")
    print("\nby method (whole run)")
    for method, count in groups[-1]["methods"].most_common():
        print(f"  {method:<36} {count:>5}  peak/10s {windows([r['t'] for r in rows if r['method'] == method]):>3}")
    refused = groups[-1]["refused"]
    print(f"\n429 answers: {len(refused)}")
    for r in refused:
        after = [x for x in rows if x["t"] > r["t"] and x["method"] == r["method"] and x["step"] == r["step"]]
        nxt = after[0] if after else None
        wait = f"retried after {nxt['t'] - r['t']:.1f} s, answer {nxt['status']}" if nxt else "not retried"
        print(f"  {time.strftime('%H:%M:%S', time.localtime(r['t']))} {r['step']} {r['method']} "
              f"retry-after={r.get('headers', {}).get('retry-after', '-')} {wait}")
    other = [r for r in rows if r["status"] not in (200, 429)]
    print(f"other non-200 answers: {len(other)} " + ", ".join(f"{r['step']}:{r['method']}:{r['status']}"
                                                         for r in other[:12]))
    seen = collections.OrderedDict()
    for r in rows:
        for k, v in r.get("headers", {}).items():
            if k != "retry-after":
                seen.setdefault(k, set()).add(v)
    print("rate-limit headers reported by the endpoint: " +
          ("; ".join(f"{k}={'/'.join(sorted(v)[:4])}{'…' if len(v) > 4 else ''}" for k, v in seen.items())
           or "none"))


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == "relay":
        serve(*args)
    elif mode == "rpc":
        print(json.dumps(call(args[0], json.loads(args[1]))))
    elif mode == "config":
        os.environ.setdefault("JOURNEY_FUNDER", "/dev/null")
        write_config(args[0])
        genesis(args[1], os.path.join(args[0], "check.yml"))
    elif mode == "budget":
        budget(args[0], args[1], args[2] if len(args) > 2 else None)
    elif mode == "sent":
        print("\n".join(sent(*args)))
    elif mode == "report":
        report(args[0])
    else:
        sys.exit(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
