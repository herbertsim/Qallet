"""Relay Basalt actions on the selected Solana test network."""

import base128
import hashlib
import http.client
import json
import os
import socket
import stat
import ssl
import struct
import sys
import threading
import time
from dataclasses import dataclass
from functools import partial
from typing import Any

from solders.hash import Hash, ParseHashError
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV1, TransactionConfig, to_bytes_versioned
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.system_program import (
    ID as SYSTEM, allocate_with_seed, assign_with_seed, create_account_with_seed, transfer,
)
from solders.transaction import VersionedTransaction

from keep import SIGNATURE_BYTES, VAULT_SEED, WALLET_CONTEXT, owned_private
from network import LOCAL, Profile, endpoint_parts, not_this_network, verify


COMMITMENT = {"commitment": "confirmed"}
RPC_TIMEOUT = 5.0
CONFIRM_TIMEOUT = 30.0
EXPIRY_SLOTS = 150
U64_LIMIT = 1 << 64
V1_LIMIT = 4096
RECEIPT_LEN = 93
HEAD_LEN = 2928
LAYER_LEN = 704
MAX_CU = 1_400_000
POLL_INTERVAL = 0.1
REMOTE_POLL_INTERVAL = 1.2
FEE_READS = 4
FEE_PAUSE = 0.4
REMOTE_FIRST_POLL = 0.8
REMOTE_RESEND_INTERVAL = 1.0
BUSY_WAIT = 10.0
BUSY_WAITS = 3


def _seconds(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if 0 <= value < float("inf") else None
RESEND_INTERVAL = 1.2


class RPCError(ValueError):
    def __init__(self, method, error, posts=1):
        super().__init__(f"Solana RPC {method}: {error}")
        self.posts = posts
        self.code = error.get("code") if isinstance(error, dict) else None
        self.data = error.get("data") if isinstance(error, dict) else None


class Refused(ValueError):
    def __init__(self, message, failure):
        super().__init__(message)
        self.failure = failure


def _connection(profile: Profile, timeout: float):
    if profile.endpoint is None:
        return http.client.HTTPConnection("127.0.0.1", _local_port(), timeout=timeout)
    secure, host, port, _ = endpoint_parts(profile.endpoint)
    if not secure:
        return http.client.HTTPConnection(host, port, timeout=timeout)
    tls = ssl.create_default_context()
    # The python.org macOS installer may omit its OpenSSL CA bundle.
    if sys.platform == "darwin" and not ssl.get_default_verify_paths().cafile and os.path.isfile("/etc/ssl/cert.pem"):
        tls.load_verify_locations("/etc/ssl/cert.pem")
    return http.client.HTTPSConnection(host, port, timeout=timeout, context=tls)


_CONNECTIONS = {}


def _cut(connection, held):
    sock = held[0] if held else connection.sock
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _exchange(profile: Profile, request: str, limit: int, deadline: float, sent: list) -> tuple[int, bytes, float | None]:
    """One POST on the kept connection, cut off at the deadline. A connection that fails is replaced once."""
    for last in (False, True):
        timeout = min(RPC_TIMEOUT, deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError("timed out")
        connection = _CONNECTIONS.get(profile)
        if connection is None:
            connection = _CONNECTIONS[profile] = _connection(profile, timeout)
        elif connection.sock is not None:
            connection.sock.settimeout(timeout)
        held = []
        cut = threading.Timer(deadline - time.monotonic(), _cut, (connection, held))
        cut.daemon = True
        try:
            cut.start()
            sent.append(None)
            path = endpoint_parts(profile.endpoint)[3] if profile.endpoint else "/"
            connection.request("POST", path, request, {"Content-Type": "application/json"})
            held.append(connection.sock)
            with connection.getresponse() as response:
                status, body = response.status, response.read(limit + 1)
                retry = _seconds(response.getheader("Retry-After"))
            if time.monotonic() >= deadline:
                raise TimeoutError("timed out")
            if len(body) > limit:
                raise http.client.HTTPException(f"response exceeds {limit} bytes")
            return status, body, retry
        except (OSError, http.client.HTTPException):
            connection.close()
            del _CONNECTIONS[profile]
            if last:
                raise
        finally:
            cut.cancel()


_KEPT = {}
KEPT_METHODS = ("getGenesisHash", "getMinimumBalanceForRentExemption")


def forget():
    """Drops the answers kept for this process, so the next call reads them again."""
    _KEPT.clear()
    _FLOORS.clear()


def _kept(profile, method, params, timeout):
    key = (profile, method, json.dumps(params))
    if key not in _KEPT:
        _KEPT[key] = _rpc_once(profile, method, params, timeout)
    return _KEPT[key]


def _rpc(profile: Profile, method: str, params: list[Any],
         timeout: float = RPC_TIMEOUT + BUSY_WAIT * BUSY_WAITS) -> Any:
    if profile.genesis and _kept(profile, "getGenesisHash", [], timeout) != profile.genesis:
        forget()
        raise ValueError(not_this_network(profile))
    if method in KEPT_METHODS:
        return _kept(profile, method, params, timeout)
    return _rpc_once(profile, method, params, timeout)


def reply_limit(method: str) -> int:
    """The largest reply accepted for a method: 16 MiB for an account, 8 MiB for listings, 64 KiB otherwise."""
    if method == "getAccountInfo":
        return 16 * 1024 * 1024
    return 8 * 1024 * 1024 if method in ("getTokenAccountsByOwner", "getMultipleAccounts") else 65536


def _rpc_once(profile: Profile, method: str, params: list[Any], timeout: float) -> Any:
    request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    limit = reply_limit(method)
    deadline = time.monotonic() + timeout
    sent = []
    for waits_left in range(BUSY_WAITS, -1, -1):
        try:
            status, body, retry = _exchange(profile, request, limit, deadline, sent)
            pause = BUSY_WAIT if retry is None else min(retry, BUSY_WAIT)
            if status == 200:
                reply = json.loads(body)
                if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
                        or type(reply.get("id")) is not int or reply["id"] != 1):
                    raise ValueError("invalid JSON-RPC response")
                if reply.get("error") is not None:
                    raise RPCError(method, reply["error"], len(sent))
                return reply["result"]
            if status != 429 or waits_left == 0 or time.monotonic() + pause > deadline:
                raise ValueError(f"HTTP {status}")
        except RPCError:
            raise
        except (OSError, http.client.HTTPException, ValueError, KeyError) as error:
            raise ValueError(f"Solana RPC {method}: {error}") from error
        time.sleep(pause)


PROGRAM_ACCOUNT = "a program account"


_FLOORS = {}
BEHIND_READS = 5
BEHIND_PAUSE = 0.4
BEHIND = "The endpoint has not caught up yet: run ./basalt assets in a moment."


def _endpoint(rpc):
    return getattr(rpc, "args", (LOCAL,))[0].endpoint


def read_account(rpc, address: Pubkey) -> tuple[str, bytes, int] | None:
    """Reads an account from a slot no earlier than the latest confirmation this process saw on the endpoint."""
    return read_account_at(rpc, address)[0]


def read_account_at(rpc, address: Pubkey):
    """Reads an account and the slot the answer describes."""
    floor = _FLOORS.get(_endpoint(rpc), 0)
    try:
        options = {**COMMITMENT, "encoding": "base64"}
        for left in range(BEHIND_READS, -1, -1):
            found = rpc("getAccountInfo", [str(address), options])
            slot = found.get("context", {}).get("slot")
            if not floor or (type(slot) is int and slot >= floor):
                break
            if not left:
                raise ValueError(BEHIND)
            time.sleep(BEHIND_PAUSE)
        slot = slot if type(slot) is int and 0 <= slot < U64_LIMIT else None
        account = found["value"]
        if account is None:
            return None, slot
        data = account["data"]
        if not isinstance(data, list) or len(data) != 2:
            raise ValueError("invalid account data")
        encoded, encoding = data
        owner, balance = account["owner"], account["lamports"]
        if account["executable"] is True:
            raise ValueError(PROGRAM_ACCOUNT)
        if (encoding != "base64" or not isinstance(encoded, str) or account["executable"] is not False
                or not isinstance(owner, str) or type(balance) is not int
                or not 0 <= balance < U64_LIMIT):
            raise ValueError("invalid account fields")
        return (owner, base64.b64decode(encoded, validate=True), balance), slot
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        if error.args == (BEHIND,):
            raise
        raise ValueError(f"could not read account {address}: {error}") from error


def read_fee_key(path) -> Keypair:
    refused = ValueError(f"Could not open the fee key at {path}. Check --fees or run ./basalt new.")
    try:
        file = os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "r", encoding="utf-8")
    except OSError:
        raise refused from None
    with file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise refused
        owned_private(path, info)
        try:
            data = file.read(4097)
            if len(data) > 4096:
                raise ValueError("payer JSON exceeds 4 KiB")
            return Keypair.from_json(data)
        except (OSError, ValueError):
            raise refused from None


def _payer(env="PQS_LOCAL_FEE_PAYER") -> Keypair:
    path = os.environ.get(env)
    if not path:
        raise ValueError(f"Set {env} to a local test fee key.")
    return read_fee_key(path)


def _latest_block(rpc):
    """The latest confirmed blockhash and the last block height at which it is valid."""
    latest = rpc("getLatestBlockhash", [COMMITMENT])
    try:
        height = latest["value"]["lastValidBlockHeight"]
        if type(height) is not int or not 0 <= height < U64_LIMIT:
            raise ValueError
        return Hash.from_string(latest["value"]["blockhash"]), height
    except (KeyError, TypeError, ValueError, ParseHashError) as error:
        raise ValueError("Could not read the latest block. Try again.") from error


def slot_and_height(rpc):
    """The confirmed slot and block height, read together."""
    info = rpc("getEpochInfo", [COMMITMENT])
    try:
        slot, height = info["absoluteSlot"], info["blockHeight"]
        if not all(type(value) is int and 0 <= value < U64_LIMIT for value in (slot, height)):
            raise ValueError
        return slot, height
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Could not read the network clock. Try again.") from error


def _blockhash(rpc, commitment="confirmed"):
    latest = rpc("getLatestBlockhash", [{"commitment": commitment}])
    try:
        return Hash.from_string(latest["value"]["blockhash"])
    except (KeyError, TypeError, ValueError, ParseHashError) as error:
        raise ValueError("Could not read the latest block. Try again.") from error


def _compile(payer, instructions, blockhash, limit=None, priority=0):
    config = TransactionConfig(compute_unit_limit=limit, priority_fee=priority or None,
                               loaded_accounts_data_size_limit=64 * 1024 * 1024)
    message = MessageV1.try_compile(payer, instructions, blockhash, config)
    if message.header.num_required_signatures != 1 or message.account_keys[0] != payer:
        raise ValueError("This send requires more than the fee key. Check the recipient and asset.")
    if len(bytes(VersionedTransaction.populate(message, [Signature.default()]))) > V1_LIMIT:
        raise ValueError("This request is too large to send.")
    return message


def _encode(data):
    return base64.b64encode(data).decode("ascii")


def base_fee(rpc, payer):
    message = _encode(to_bytes_versioned(_compile(payer, [], _blockhash(rpc))))
    for left in reversed(range(FEE_READS)):
        value = rpc("getFeeForMessage", [message, COMMITMENT])["value"]
        if value is not None or not left:
            break
        time.sleep(FEE_PAUSE)
    if type(value) is not int or not 0 < value < U64_LIMIT:
        raise ValueError("Could not read the network fee. Try again.")
    return value


def fee_balance(rpc, payer):
    value = rpc("getBalance", [str(payer), COMMITMENT])["value"]
    if type(value) is not int or not 0 <= value < U64_LIMIT:
        raise ValueError("Could not read the fee address balance. Try again.")
    return value


def _priority(limit, microlamports):
    return (limit * microlamports + 999_999) // 1_000_000


def _simulate(rpc, message, options, label, receipt=None):
    unsigned = VersionedTransaction.populate(message, [Signature.default()])
    if receipt is not None:
        address, expected = receipt
        options = {**options, "accounts": {"addresses": [str(address)], "encoding": "base64"}}
    reply = rpc("simulateTransaction", [_encode(bytes(unsigned)), {**options, "encoding": "base64"}])
    value = reply["value"]
    if value["err"] is not None:
        raise Refused(f"The network refused {label}. Check balances and run the command again.", value["err"])
    if receipt is not None:
        account, = value["accounts"]
        if account is not None and not (isinstance(account, dict) and isinstance(account.get("data"), list)
                                        and account["data"] and isinstance(account["data"][0], str)):
            raise ValueError("Could not read the network response.")
        if account is None or base64.b64decode(account["data"][0], validate=True)[:65] != expected:
            raise Refused("The pending send changed. Check its first step before retrying.", _RECEIPT_RACE)
    used = value["unitsConsumed"]
    if type(used) is not int or not 0 < used <= MAX_CU:
        raise ValueError(f"Could not estimate the cost of {label}. Try again.")
    return min(MAX_CU, used + max(500, (used + 19) // 20))


_RECEIPT_RACE = {"InstructionError": [0, "InvalidAccountData"]}


def dry_run(rpc, payer, instructions):
    """Simulate the token or asset call at top level on the current state, before anything is signed; the send itself runs the call through the program."""
    config = TransactionConfig(compute_unit_limit=MAX_CU, loaded_accounts_data_size_limit=64 * 1024 * 1024)
    message = MessageV1.try_compile(payer, instructions, Hash.default(), config)
    unsigned = VersionedTransaction.populate(message, [Signature.default()] * message.header.num_required_signatures)
    reply = rpc("simulateTransaction", [_encode(bytes(unsigned)), {
        "sigVerify": False, "replaceRecentBlockhash": True, "commitment": "confirmed", "encoding": "base64"}])
    if reply["value"]["err"] is not None:
        raise Refused("This transfer is refused by the token or asset program. Nothing was sent.",
                      reply["value"]["err"])


def _broadcast(rpc, tx, label, options):
    signature = str(tx.signatures[0])
    try:
        options = {**options, "preflightCommitment": options["commitment"], "encoding": "base64", "maxRetries": 0}
        del options["commitment"]
        wire = _encode(bytes(tx))
        if rpc("sendTransaction", [wire, options]) != signature:
            raise ValueError("RPC returned an unexpected signature")
    except RPCError as error:
        repeated = error.posts > 1
        refused = error.code == -32002 and isinstance(error.data, dict) and "err" in error.data
        behind = error.code == -32016 and "minContextSlot" in options
        if not (refused or behind):
            raise _unknown(label, [signature]) from error
        # An earlier copy of this request may have been delivered: its outcome decides.
        try:
            seen = rpc("getSignatureStatuses", [[signature]])["value"][0] is not None
        except (ValueError, LookupError, TypeError, KeyboardInterrupt):
            raise _unknown(label, [signature]) from error
        if not seen:
            if not repeated:
                if refused:
                    raise Refused(f"The network refused {label} before submission. Try again.",
                                  error.data["err"]) from error
                raise Refused(f"The network was behind during {label}. Try again.", _RECEIPT_RACE) from error
            raise _unknown(label, [signature]) from error
    except (ValueError, KeyError, TypeError, KeyboardInterrupt) as error:
        raise _unknown(label, [signature]) from error
    _SENT[signature] = wire
    _LAST_SENT[0] = time.monotonic()
    return signature


_SENT = {}
_LAST_SENT = [None]


def _resend(rpc, signatures, deadline):
    """Submit again, in order, the transactions the network has not seen. The same bytes cannot run twice."""
    for signature in signatures:
        remaining = deadline - time.monotonic()
        if signature in _SENT and remaining > RESEND_INTERVAL:
            try:
                rpc("sendTransaction", [_SENT[signature], {"skipPreflight": True, "preflightCommitment": "confirmed",
                                                           "encoding": "base64", "maxRetries": 0}],
                    remaining - RESEND_INTERVAL)
                _LAST_SENT[0] = time.monotonic()
            except ValueError:
                pass


def _unknown(label, signatures):
    return ValueError(f"Outcome unknown for {label}. Check {' and '.join(signatures)} before retrying.")


def _send_step(rpc, label, instructions, payer, price, *, commitment="confirmed", min_slot=None, receipt=None,
               blockhash=None, limit=None):
    blockhash = blockhash or _blockhash(rpc, commitment)
    options = {"commitment": commitment}
    if min_slot is not None:
        options["minContextSlot"] = min_slot
    if limit is not None:
        options["skipPreflight"] = True
    else:
        probe = _compile(payer.pubkey(), instructions, blockhash, MAX_CU)
        try:
            limit = _simulate(rpc, probe, options, label, receipt)
        except RPCError as error:
            if error.code == -32016 and min_slot is not None:
                raise Refused(f"The network was behind during {label}. Try again.", _RECEIPT_RACE) from error
            raise
    message = _compile(payer.pubkey(), instructions, blockhash, limit, _priority(limit, price))
    return _broadcast(rpc, VersionedTransaction(message, [payer]), label, options)


def _wait(rpc, signatures, *, processed=False):
    deadline = time.monotonic() + CONFIRM_TIMEOUT
    endpoint = getattr(rpc, "args", (LOCAL,))[0].endpoint
    local = endpoint is None or endpoint_parts(endpoint)[1] in ("127.0.0.1", "localhost")
    interval, every = (POLL_INTERVAL, RESEND_INTERVAL) if local else (REMOTE_POLL_INTERVAL, REMOTE_RESEND_INTERVAL)
    if not local and _LAST_SENT[0] is not None:
        time.sleep(max(0, min(_LAST_SENT[0] + REMOTE_FIRST_POLL, deadline) - time.monotonic()))
    resend = time.monotonic() + every
    turn = 0
    ready = ("processed", "confirmed", "finalized") if processed else ("confirmed", "finalized")
    try:
        while (remaining := deadline - time.monotonic()) > 0:
            values = rpc("getSignatureStatuses", [signatures], remaining)["value"]
            if not isinstance(values, list) or len(values) != len(signatures):
                raise ValueError("invalid RPC signature status list")
            for value in values:
                if value is not None and (value["confirmationStatus"] not in ("processed", "confirmed", "finalized")
                                          or type(value["slot"]) is not int or value["slot"] < 0
                                          or "err" not in value):
                    raise ValueError("invalid RPC signature status")
            if all(value is not None and value["confirmationStatus"] in ready for value in values):
                slots = [value["slot"] for value in values if value["confirmationStatus"] != "processed"]
                if slots:
                    _FLOORS[endpoint] = max(_FLOORS.get(endpoint, 0), *slots)
                return values
            if time.monotonic() >= resend:
                unseen = [signature for signature, value in zip(signatures, values) if value is None]
                if not local and unseen:
                    unseen = [unseen[turn % len(unseen)]]
                    turn += 1
                _resend(rpc, unseen, deadline)
                resend = time.monotonic() + every
            time.sleep(min(interval, max(0, deadline - time.monotonic())))
        raise ValueError("confirmation timed out")
    except (ValueError, KeyError, TypeError, KeyboardInterrupt) as error:
        raise _unknown("submission", signatures) from error


def _confirmed(rpc, signature, label):
    status, = _wait(rpc, [signature])
    if status["err"] is not None:
        raise Refused(f"{label.capitalize()} failed. Check {signature} before retrying.", status["err"])


def submit(rpc, label, instructions, payer, price=0):
    signature = _send_step(rpc, label, instructions, payer, price)
    _confirmed(rpc, signature, label)
    return signature


def _local_port() -> int:
    try:
        port = int(os.environ.get("PQS_LOCAL_PORT", "8899"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("PQS_LOCAL_PORT must be a TCP port from 1 to 65535") from None
    return port


def receipt_address(payer: Keypair, vault: Pubkey, nonce: int, program: Pubkey) -> tuple[str, Pubkey]:
    seed = hashlib.sha256(payer.secret() + bytes(vault) + struct.pack("<Q", nonce)).hexdigest()[:16]
    return seed, Pubkey.create_with_seed(payer.pubkey(), seed, program)


def _close(program, sponsor, receipt, seed: bytes):
    """Close an account the sponsor derived with these seed bytes (0 to 32) and return its lamports to the sponsor."""
    if len(seed) > 32:
        raise ValueError("A close seed holds at most 32 bytes.")
    return Instruction(program, b"\x07" + seed, [
        AccountMeta(sponsor, True, True), AccountMeta(receipt, False, True),
    ])


def connect(profile, transport=None):
    return transport or partial(_rpc, profile)


def _open(profile, transport=None):
    rpc = connect(profile, transport)
    verify(rpc, profile)
    return rpc, Pubkey.from_bytes(profile.program)


def _receipt_state(rpc, address, program):
    account = read_account(rpc, address)
    if account is None:
        return False, 0
    owner, data, balance = account
    if owner == str(SYSTEM) and not data and balance:
        return False, balance
    if owner != str(program) or len(data) != RECEIPT_LEN or data[0] > 8 or not balance:
        raise ValueError("The temporary account is occupied. Check earlier sends before retrying.")
    return True, balance


def reclaim(rpc, program, payer, vault, nonce, approve, price=0):
    """Return the rent from an interrupted send."""
    seed, address = receipt_address(payer, vault, nonce, program)
    account = read_account(rpc, address)
    if account is None or account[0] != str(program) or not account[2] or account[1].startswith(b"QKEEPV01"):
        return {"receipt": str(address), "refunded_lamports": 0}
    rent = account[2]
    quote = _fee_quote(rpc, payer.pubkey(), 1, price)
    approve({**quote, "receipt_refund": rent, "receipt_top_up": 0, "vault_rent": 0,
             "vault_top_up": 0, "new_account_rent": 0})
    close = _close(program, payer.pubkey(), address, seed.encode("ascii"))
    signature = submit(rpc, "reclaim rent", [close], payer, price)
    try:
        _drop_pending(_pending_path(vault), nonce)
    except (ValueError, OSError):
        pass
    refunded = settled(rpc, signature, payer.pubkey(), True)
    return {"receipt": str(address), "refunded_lamports": rent if refunded is None else refunded,
            "settled": refunded is not None, "signature": signature}


def settled(rpc, signature, account, fee_payer=False):
    """The lamports the confirmed transaction moved to an account, or None if it is not served."""
    try:
        tx = rpc("getTransaction", [signature, {**COMMITMENT, "encoding": "json", "maxSupportedTransactionVersion": 1}])
        meta, before, after = tx["meta"], tx["meta"]["preBalances"], tx["meta"]["postBalances"]
        listed = tx["transaction"]["message"]["accountKeys"]
        keys = [str(Pubkey.from_string(key)) for key in listed]
        if (tx["transaction"]["signatures"][:1] != [signature] or meta["err"] is not None
                or type(listed) is not list or len(set(keys)) != len(keys) or type(before) is not list or type(after) is not list
                or not len(before) == len(after) >= len(keys)
                or not all(type(value) is int and 0 <= value < U64_LIMIT for value in (*before, *after, meta["fee"]))):
            raise ValueError("not a well-formed record of the requested transaction")
        index = keys.index(str(account))
        change = after[index] - before[index] + (meta["fee"] if fee_payer and index == 0 else 0)
        if not 0 <= change < U64_LIMIT:
            raise ValueError("invalid balance change")
        return change
    except (ValueError, LookupError, TypeError):
        return None


@dataclass(frozen=True)
class Vault:
    address: Pubkey
    domain: bytes
    key: bytes
    balance: int
    nonce: int
    size: int
    head: bytes = bytes(32)
    expiry: int = 0

    def scope(self, program):
        return self.domain + bytes(program) + bytes(self.address) + self.key


def _vault_state(rpc, program, domain, key, vault):
    if len(key) != 32 or not any(key):
        raise ValueError("expected a nonzero 32-byte PQ public key")
    expected, bump = Pubkey.find_program_address([VAULT_SEED, domain, key], program)
    if vault != expected:
        raise ValueError("vault address does not match the deployment domain and PQ public key")
    return _vault_from(read_account(rpc, vault), program, domain, key, vault)


def _vault_from(account, program, domain, key, vault):
    bump = Pubkey.find_program_address([VAULT_SEED, domain, key], program)[1]
    if account is None:
        return Vault(vault, domain, key, 0, 0, 0)
    owner, state, balance = account
    if owner == str(SYSTEM) and not state:
        return Vault(vault, domain, key, balance, 0, 0)
    if (owner != str(program) or len(state) not in (81, 121)
            or not state.startswith(b"QKEEPV01" + domain + key) or state[80] != bump):
        raise ValueError("The wallet account does not match this key and network. Check --key and the network.")
    nonce, = struct.unpack_from("<Q", state, 72)
    if len(state) == 121:
        return Vault(vault, domain, key, balance, nonce, len(state), state[81:113],
                     struct.unpack_from("<Q", state, 113)[0])
    return Vault(vault, domain, key, balance, nonce, len(state))


def stored_vault(rpc, program, address):
    account = read_account(rpc, address)
    if account is None or account[0] != str(program) or not account[1].startswith(b"QKEEPV01") or len(account[1]) < 81:
        raise ValueError("No Basalt wallet is stored at that address on this network. Check --wallet.")
    return _vault_state(rpc, program, account[1][8:40], account[1][40:72], address)


def _minimum_balance(rpc, space):
    value = rpc("getMinimumBalanceForRentExemption", [space, COMMITMENT])
    if type(value) is not int or not 0 <= value < U64_LIMIT:
        raise ValueError("invalid RPC rent-exempt minimum")
    return value


def _fee_quote(rpc, payer, count, price):
    base = base_fee(rpc, payer) * count
    maximum = _priority(MAX_CU, price) * count
    if base + maximum >= U64_LIMIT:
        raise ValueError("The priority fee is too large.")
    return {"fees": base, "priority_max": maximum, "fee_address": str(payer),
            "fee_balance": fee_balance(rpc, payer), "fee_reserve": _minimum_balance(rpc, 0)}


def fee_budget(rpc, payer):
    quote = _fee_quote(rpc, payer, 3, 0)
    fees, reserve, balance = (quote[name] for name in ("fees", "fee_reserve", "fee_balance"))
    rent = _minimum_balance(rpc, RECEIPT_LEN)
    return {**quote, "receipt_rent": rent, "minimum": fees + rent + reserve,
            "sends": max(0, (balance - rent - reserve) // fees)}


def _receipt_setup(program, payer, address, seed, existing, top_up):
    if not existing:
        return [create_account_with_seed(dict(from_pubkey=payer, to_pubkey=address, base=payer,
                                             seed=seed, lamports=top_up, space=RECEIPT_LEN, owner=program))]
    instructions = []
    if top_up:
        instructions.append(transfer(dict(from_pubkey=payer, to_pubkey=address, lamports=top_up)))
    fields = dict(address=address, base=payer, seed=seed, owner=program)
    return [*instructions, allocate_with_seed(dict(**fields, space=RECEIPT_LEN)), assign_with_seed(fields)]


def current_slot(rpc):
    slot = rpc("getSlot", [COMMITMENT])
    if type(slot) is not int or not 0 <= slot < U64_LIMIT - EXPIRY_SLOTS:
        raise ValueError("Could not read the network clock. Try again.")
    return slot


def _check_expiry(rpc, expiry):
    if expiry <= current_slot(rpc):
        raise ValueError(f"This request can no longer land before its last slot {expiry}. Run the command again.")


def check_fee_funds(balance, minimum):
    if balance < minimum:
        raise ValueError(f"Add {minimum - balance:,} lamports to the fee address, then run the command again.")


PIPELINE = True


def _steps_one_two(rpc, first, second, payer, price, progress, receipt, expiry, retry_cost, paid, fee):
    progress("1/3 Starting the send")
    _leaving(0)
    one = _send_step(rpc, "step 1", first, payer, price)
    state, = _wait(rpc, [one], processed=PIPELINE)
    if state["err"] is not None:
        _confirmed(rpc, one, "step 1")
    progress("2/3 Checking the send")
    _check_expiry(rpc, expiry)
    fast = PIPELINE and state["confirmationStatus"] == "processed"
    two = None
    try:
        two = _send_step(rpc, "step 2", second, payer, price, receipt=receipt,
                         commitment="processed" if fast else "confirmed",
                         min_slot=state["slot"] if fast else None)
        state_one, state_two = _wait(rpc, [one, two])
        if state_one["err"] is not None:
            raise Refused(f"Step 1 failed. Check {one} before retrying.", state_one["err"])
        if state_two["err"] is not None:
            raise Refused(f"Step 2 failed. Check {two} before retrying.", state_two["err"])
    except Refused as error:
        if not fast or error.failure != _RECEIPT_RACE:
            raise
        if two:
            paid.append(two)
        _confirmed(rpc, one, "step 1")
        _check_expiry(rpc, expiry)
        check_fee_funds(fee_balance(rpc, payer.pubkey()), retry_cost)
        if two:
            progress(f"Sending step 2 again, {'up to ' if price else ''}{fee:,} lamports more in fees")
        two = _send_step(rpc, "step 2", second, payer, price, receipt=receipt)
        _confirmed(rpc, two, "step 2")
    return one, two


BURST = True
RECLAIM = "./basalt reclaim"
RECLAIM_NOTE = ""
BURST_LIMITS = (450_000, 700_000)


def _burst(rpc, first, second, third, payer, progress, receipt, expiry, reserve, fee, paid, mark):
    """Send the three steps back to back; they usually run in order, and a step that ran too early is sent again."""
    progress("Sending")
    blockhash = mark()
    _leaving(0)
    one = _send_step(rpc, "step 1", first, payer, 0, blockhash=blockhash)
    two = _send_step(rpc, "step 2", second, payer, 0, blockhash=blockhash, limit=BURST_LIMITS[0])
    _leaving(1)
    three = _send_step(rpc, "step 3", third, payer, 0, blockhash=blockhash, limit=BURST_LIMITS[1])
    failed = [state["err"] for state in _wait(rpc, [one, two, three])]
    if failed[2] is None:
        return [one, two, three]
    paid.extend(signature for signature, error in zip((two, three), failed[1:]) if error is not None)
    if failed[0] is not None:
        raise Refused(f"Step 1 failed. Check {one} before retrying.", failed[0])
    _check_expiry(rpc, expiry)
    check_fee_funds(fee_balance(rpc, payer.pubkey()), reserve + len(paid) * fee)
    progress(f"Sending step {'3' if len(paid) == 1 else '2 and 3'} again, "
             f"{len(paid) * fee:,} lamports more in fees")
    blockhash = mark()
    if failed[1] is not None:
        two = _send_step(rpc, "step 2", second, payer, 0, receipt=receipt, blockhash=blockhash)
        _confirmed(rpc, two, "step 2")
        _check_expiry(rpc, expiry)
    three = _send_step(rpc, "step 3", third, payer, 0, blockhash=blockhash)
    _confirmed(rpc, three, "step 3")
    return [one, two, three]


PENDING_DIR = None
PENDING_NETWORK = ""
PENDING_FIELDS = ("wallet", "network", "request", "last_slot", "last_block_height")
PENDING_LIMIT = 1 << 63
UNSOUND = "The endpoint answered a slot that cannot be right. Try again or choose another endpoint."
WATCH_SECONDS = 90.0
WATCH_INTERVAL = 2.0
WATCH_FAILS = 10
SLOTS_AHEAD = 100_000_000
HEIGHTS_AHEAD = 1_000
ASSETS = "./basalt assets"


NOTHING_SENT = "Stopped. Nothing was sent."
_STOP = {"text": None, "stages": None, "paid": []}


def _on_stop(text):
    _STOP["text"] = text


def _leaving(stage):
    """From now on, a stop gives the text of this stage: 0 for the first step, 1 for the last."""
    if _STOP["stages"]:
        _STOP["text"] = _STOP["stages"][stage]


def stop_text():
    """The text a stop during a send gives now, or None outside a send."""
    if _STOP["text"] is None:
        return None
    paid = _STOP["paid"]
    return _STOP["text"] + (f" Earlier attempts paid a fee: {' '.join(paid)}." if paid else "")


def _reclaim_command(wallet):
    return f"{RECLAIM} {wallet.address} {wallet.nonce}{RECLAIM_NOTE}"


def _did_not_leave(wallet):
    return f"Stopped. The send did not leave. Take back its deposit with: {_reclaim_command(wallet)}"


def _may_go_through(wallet, slot):
    return (f"Stopped. The send may still go through until slot {slot}: check the balances before sending again. "
            f"If it did not go through, take back its deposit with: {_reclaim_command(wallet)}")


def _used(nonce):
    return Refused(f"Request {nonce} of this wallet was used by an earlier attempt or another transaction. "
                   "Check the balances before sending again.", None)


def _went_through(nonce):
    return Refused(f"The earlier send of this wallet went through (request {nonce}). "
                   "Check the balances before sending again.", None)


def _pending_path(wallet):
    return os.path.join(PENDING_DIR, f"pending-{wallet}") if PENDING_DIR is not None else None


def _not_pending(path):
    return ValueError(f"{path} is not a pending send file, so it is left as it is. "
                      "If no send of this wallet is in flight, remove it and run the command again.")


def read_pending(path):
    """The fields of the pending send file at path, or None when there is none."""
    not_kind = _not_pending(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        raise not_kind from None
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            raise not_kind
        if info.st_uid != os.getuid():
            raise ValueError(f"The pending send file {path} belongs to another user. Remove it.")
        if info.st_mode & 0o022:
            raise ValueError(f"The pending send file {path} must be yours and closed to changes by other users. "
                             f"Fix it with: chmod 600 {path}")
        text = file.read(4097)
    fields = {}
    for line in text.decode("utf-8", "replace").splitlines():
        name, equal, value = line.partition("=")
        if not equal or name not in PENDING_FIELDS or name in fields:
            raise not_kind
        fields[name] = value
    numbers = ("request", "last_slot", "last_block_height")
    if set(fields) != set(PENDING_FIELDS) or not all(
            fields[name].isascii() and fields[name].isdigit() and int(fields[name]) <= PENDING_LIMIT
            for name in numbers):
        raise not_kind
    return {**fields, **{name: int(fields[name]) for name in numbers}}


def _pending_writable(path):
    folder = os.path.dirname(path)
    probe = os.path.join(folder, f".pending-probe.{os.getpid()}")
    try:
        os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    except OSError:
        raise ValueError(f"Could not write in the key folder {folder}: a send keeps its pending file there. "
                         "Make the folder writable and run the command again.") from None
    try:
        os.unlink(probe)
    except OSError:
        pass


def _write_pending(path, wallet, request, last_slot, last_block_height):
    read_pending(path)
    if any(number > PENDING_LIMIT for number in (request, last_slot, last_block_height)):
        raise ValueError(UNSOUND)
    text = "".join(f"{name}={value}\n" for name, value in zip(
        PENDING_FIELDS, (wallet, PENDING_NETWORK, request, last_slot, last_block_height)))
    temporary = os.path.join(os.path.dirname(path), f".pending-{wallet}.{os.getpid()}.{time.time_ns()}")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(text.encode())
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        except OSError:
            os.unlink(temporary)
            raise
        folder = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    except OSError as error:
        raise ValueError(f"Could not write {path}: {error}") from None


def _drop_pending(path, request, last_slot=None):
    """Removes the pending send file when it holds this request and, if given, this last slot."""
    fields = None if path is None else read_pending(path)
    if fields is not None and fields["request"] == request and last_slot in (None, fields["last_slot"]):
        os.unlink(path)


def _observe(rpc, program, wallet):
    """The confirmed slot, the block height and the wallet's request number, from a wallet read not older than that slot."""
    slot, height = slot_and_height(rpc)
    return slot, height, _caught_up(rpc, program, wallet, slot)


def _behind(now, built):
    """True when a wallet read is older than the wallet this send was built on: a lower request number, or no account where there was one."""
    return now.nonce < built.nonce or (built.size != 0 and now.size == 0)


def _caught_up(rpc, program, wallet, slot=None):
    """The wallet's request number from a read not behind the wallet this send was built on, and not older than `slot` when given."""
    for left in range(BEHIND_READS, -1, -1):
        account, at = read_account_at(rpc, wallet.address)
        if slot is None or (at is not None and at >= slot):
            now = _vault_from(account, program, wallet.domain, wallet.key, wallet.address)
            if not _behind(now, wallet):
                return now.nonce
        if not left:
            raise ValueError(BEHIND)
        time.sleep(BEHIND_PAUSE)


def _wait_pending(rpc, program, wallet, progress):
    """Waits while an earlier send of this wallet can still land: until its last slot or the last block height of its blockhash passes, or until its request is used."""
    path = _pending_path(wallet.address)
    fields = None if path is None else read_pending(path)
    if fields is None or (fields["wallet"], fields["network"]) != (str(wallet.address), PENDING_NETWORK):
        return
    request, last, last_height = fields["request"], fields["last_slot"], fields["last_block_height"]
    deadline = time.monotonic() + 2 * WATCH_SECONDS
    fails, told = 0, False
    while True:
        try:
            slot, height, nonce = _observe(rpc, program, wallet)
        except (ValueError, LookupError, TypeError, OSError):
            fails += 1
        else:
            if last > slot + SLOTS_AHEAD or last_height > height + HEIGHTS_AHEAD:
                raise _not_pending(path)
            if nonce < request:
                raise ValueError(BEHIND)
            if nonce > request or slot > last or height > last_height:
                _drop_pending(path, request, last)
                if nonce > request:
                    raise _went_through(request)
                return
            fails = 0
            if not told:
                progress(f"An earlier send of request {request} of this wallet can still land "
                         f"until block height {last_height}. Waiting.")
                told = True
        if fails >= WATCH_FAILS or time.monotonic() >= deadline:
            raise ValueError(f"The endpoint does not answer, so nothing was signed and the pending send of request "
                             f"{request} is kept: run the command again in a moment, or use another endpoint with --rpc.")
        time.sleep(WATCH_INTERVAL)


def _used_here(rpc, program, payer, wallet):
    """The text for a request number that moved, with the reclaim command while its temporary account remains."""
    used = _used(wallet.nonce)
    address = receipt_address(payer, wallet.address, wallet.nonce, program)[1]
    try:
        if _receipt_state(rpc, address, program)[0]:
            used.args = (f"{used.args[0]} To take back its deposit: {RECLAIM} {wallet.address} {wallet.nonce}"
                         f"{RECLAIM_NOTE}",)
    except (ValueError, LookupError, TypeError, OSError):
        pass
    return used


def _watch(rpc, program, wallet, expires, height):
    """After an unknown outcome: "used" once the request number moves, "slot" once its last slot has passed,
    "height" once the last block height of its blockhash has passed."""
    deadline = time.monotonic() + WATCH_SECONDS
    fails = 0
    while True:
        try:
            slot, now, nonce = _observe(rpc, program, wallet)
            if nonce != wallet.nonce:
                return "used"
            if slot > expires:
                return "slot"
            if now > height:
                return "height"
            fails = 0
        except (ValueError, LookupError, TypeError, OSError):
            fails += 1
        if time.monotonic() >= deadline or fails >= WATCH_FAILS:
            return None
        time.sleep(WATCH_INTERVAL)


def relay(rpc, program, wallet, payer, build, sign, approve, progress, *, price=0,
          expiry=None, new_account_rent=0):
    if wallet.nonce == U64_LIMIT - 1:
        raise ValueError("This wallet cannot make any more requests.")
    paid = []
    _STOP.update(text=NOTHING_SENT, stages=None, paid=paid)
    try:
        return _relay(rpc, program, wallet, payer, build, sign, approve, progress, price, expiry, new_account_rent,
                      paid)
    except KeyboardInterrupt:
        raise ValueError(stop_text()) from None
    finally:
        _STOP.update(text=None, stages=None, paid=[])


def _relay(rpc, program, wallet, payer, build, sign, approve, progress, price, expiry, new_account_rent, paid):
    _wait_pending(rpc, program, wallet, progress)
    pending = _pending_path(wallet.address)
    for retry in (False, True):
        state = {"expires": expiry, "deposit": False, "signed": False, "owned": False, "height": None,
                 "sent": [], "done": None}
        try:
            return _relay_once(rpc, program, wallet, payer, build, sign, approve, progress, price, expiry,
                               new_account_rent, paid, pending, state)
        except (ValueError, LookupError, TypeError, OSError, EOFError) as error:
            if not state["deposit"]:
                raise
            if not retry and _refused_step_one(error) and not state["owned"]:
                try:
                    if (_vault_state(rpc, program, wallet.domain, wallet.key, wallet.address).nonce == wallet.nonce
                            and _receipt_state(rpc, receipt_address(payer, wallet.address, wallet.nonce,
                                                                    program)[1], program)[0]):
                        progress("An earlier attempt of this request holds its temporary account")
                        continue
                except (ValueError, LookupError, TypeError, OSError):
                    pass
            outcome = _relay_failure(rpc, program, wallet, payer, progress, paid, pending, state, error)
            if isinstance(outcome, dict):
                return outcome
            raise outcome from error


def _refused_step_one(error):
    return isinstance(error, Refused) and str(error).startswith(("The network refused step 1", "Step 1 failed"))


def _sent_signatures(sent, text):
    """The signatures an attempt sent, then those an unknown outcome names."""
    named = text.partition("Check ")[2].partition(" before retrying")[0] if " before retrying" in text else ""
    signatures = list(sent)
    for signature in named.split(" and "):
        if signature and signature not in signatures:
            signatures.append(signature)
    return signatures


def _landed(rpc, signature):
    """True when the network's history holds the transaction confirmed without error."""
    try:
        status = rpc("getSignatureStatuses", [[signature], {"searchTransactionHistory": True}])["value"][0]
        return status["err"] is None and status["confirmationStatus"] in ("confirmed", "finalized")
    except (ValueError, LookupError, TypeError, OSError):
        return False


def _sent_result(closed, steps, paid, address, nonce, expires, cost):
    return {"signature": steps[2], "transactions": [*([closed] if closed else []), *steps],
            "failed_transactions": paid, "receipt": str(address), "nonce": nonce + 1,
            "expiry_slot": expires, "cost": cost}


def _relay_failure(rpc, program, wallet, payer, progress, paid, pending, state, error):
    expires = state["expires"]
    recover = (f"This request cannot complete after slot {expires}." if expires is not None
               else "No expiry slot was chosen for this request yet.")
    reclaim_line = f" To take back its deposit: {RECLAIM} {wallet.address} {wallet.nonce}{RECLAIM_NOTE}"
    recover += reclaim_line
    if paid:
        recover += f" Earlier attempts paid a fee: {' '.join(paid)}."
    stopped = ValueError(f"Stopped. Check the last send before trying again. {recover}")
    text = str(error.args[0]) if isinstance(error, ValueError) and error.args else ""
    if isinstance(error, EOFError):
        return stopped
    unknown = not isinstance(error, ValueError) or not text or text.startswith(("Outcome unknown", "Solana RPC"))
    outcome, kept = None, False
    if state["signed"]:
        if unknown:
            progress(f"No answer yet. Watching until slot {expires}.")
            try:
                outcome = _watch(rpc, program, wallet, expires,
                                 U64_LIMIT if state["height"] is None else state["height"])
            except KeyboardInterrupt:
                return ValueError(stop_text())
        else:
            try:
                outcome = "used" if _caught_up(rpc, program, wallet) != wallet.nonce else None
            except (ValueError, LookupError, TypeError, OSError) as fault:
                kept = fault.args == (BEHIND,)
    if (outcome or not unknown or not state["signed"]) and expires is not None and not kept:
        try:
            _drop_pending(pending, wallet.nonce, expires)
        except (ValueError, OSError):
            pass
    sent = _sent_signatures(state["sent"], text)
    if outcome == "used" and unknown and len(sent) == 3:
        if state["done"] is not None and _landed(rpc, sent[2]):
            closed, address, cost = state["done"]
            return _sent_result(closed, sent, paid, address, wallet.nonce, expires, cost)
        return Refused(f"Request {wallet.nonce} of this wallet was used while this send was in flight: it most likely "
                       f"completed. Check balances with {ASSETS} before sending again. "
                       f"Transactions: {' '.join(sent)}.", None)
    if outcome == "used":
        return _used_here(rpc, program, payer, wallet)
    if outcome in ("slot", "height"):
        text = (f"Not sent: slot {expires} has passed and request {wallet.nonce} of this wallet was not used, "
                "so this request can no longer act." if outcome == "slot" else
                f"Not sent: request {wallet.nonce} of this wallet was not used and the transactions of this send "
                "can no longer land.")
        recover = recover[recover.index("To take back"):]
    elif not text or text.startswith("Solana RPC") or not isinstance(error, ValueError):
        text = "Could not read the network response."
    failure = Refused(f"{text} {recover}", getattr(error, "failure", None)) if isinstance(error, Refused) else (
        ValueError(f"{text} {recover}"))
    return failure


def _relay_once(rpc, program, wallet, payer, build, sign, approve, progress, price, expiry, new_account_rent,
                paid, pending, state):
    signer = payer.pubkey()
    seed, address = receipt_address(payer, wallet.address, wallet.nonce, program)
    owned, existing = _receipt_state(rpc, address, program)
    state["deposit"] = state["owned"] = owned
    rent = _minimum_balance(rpc, RECEIPT_LEN)
    top_up = max(0, rent - existing)
    vault_rent = 0 if wallet.size else _minimum_balance(rpc, 81)
    vault_top_up = max(0, vault_rent - wallet.balance)
    payer_meta = AccountMeta(signer, True, True)
    first = []
    if not wallet.size:
        first.append(Instruction(program, b"\x00" + wallet.domain + wallet.key, [
            payer_meta, AccountMeta(wallet.address, False, True), AccountMeta(SYSTEM, False, False),
        ]))
    first.extend(_receipt_setup(program, signer, address, seed, 0 if owned else existing,
                                rent if owned else top_up))
    count = 4 if owned else 3
    quote = _fee_quote(rpc, signer, count, price)
    burst = BURST and not price and not owned
    cost = {**quote, "receipt_refund": rent if owned else max(rent, existing), "receipt_top_up": top_up,
            "receipt_held": existing if owned else 0,
            "vault_rent": vault_rent, "vault_top_up": vault_top_up, "new_account_rent": new_account_rent,
            "retry_fees": 2 * (quote["fees"] // 3) if burst
            else (quote["fees"] + quote["priority_max"]) // count if PIPELINE else 0}
    context = WALLET_CONTEXT.encode("ascii")
    seed_bytes = seed.encode("ascii")
    close = _close(program, signer, address, seed_bytes)
    accounts = [payer_meta, AccountMeta(address, False, True)]

    def packets(proof, digest, final):
        split = HEAD_LEN + 5 * LAYER_LEN
        start = b"\x05" + seed_bytes + wallet.key + proof[:HEAD_LEN] + bytes([len(context)]) + context + digest
        begin = Instruction(program, start, accounts)
        step2 = Instruction(program, b"\x06" + seed_bytes + proof[HEAD_LEN:split], accounts)
        step3 = Instruction(program, b"\x06" + seed_bytes + proof[split:], accounts)
        return [*first, begin], [step2], [step3, *final, close]

    final, _ = build(address, expiry or 1)
    for instructions in packets(bytes(SIGNATURE_BYTES), bytes(32), final):
        _compile(signer, instructions, Hash.default(), MAX_CU, _priority(MAX_CU, price))

    def last_slot():
        slot = current_slot(rpc)
        last = expiry if expiry is not None else slot + EXPIRY_SLOTS
        if last <= slot:
            raise ValueError(f"This request can no longer land before its last slot {last}. "
                             "Choose a later expiry and run the command again.")
        return last

    if expiry is not None:
        last_slot()
    approve(cost)
    closed = failure = None
    if owned:
        _on_stop(_did_not_leave(wallet))
        progress("Closing the earlier attempt of this request")
        try:
            closed = submit(rpc, "closing the earlier attempt", [close], payer, price)
        except (ValueError, LookupError, TypeError, OSError) as error:
            failure = error
    if _caught_up(rpc, program, wallet) != wallet.nonce:
        state["deposit"] = False
        used = _used_here(rpc, program, payer, wallet)
        if failure is not None:
            used.args = (f"{failure.args[0] if failure.args else failure} {used.args[0]}", *used.args[1:])
        raise used
    if failure is not None:
        raise failure
    if owned:
        _on_stop(NOTHING_SENT)
    state["deposit"] = False
    expires = state["expires"] = last_slot()
    final, request = build(address, expires)
    if pending is not None:
        _pending_writable(pending)
    digest, proof = sign(request)
    first, second, third = packets(proof, digest, final)
    binding = hashlib.sha256(b"\x00" + bytes([len(context)]) + context + digest).digest()
    expected_receipt = (address, b"\x06" + wallet.key + binding)
    retry_cost = quote["fee_reserve"] + 2 * (quote["fees"] + quote["priority_max"]) // count + new_account_rent
    state["deposit"] = True
    _STOP["stages"] = (_did_not_leave(wallet), _may_go_through(wallet, expires))
    state["done"] = (closed, address, cost)
    state["signed"] = True

    def mark():
        blockhash, height = _latest_block(rpc)
        if pending is not None:
            _write_pending(pending, wallet.address, wallet.nonce, expires, height)
        state["height"] = height
        return blockhash

    if burst:
        one, two, signature = _burst(rpc, first, second, third, payer, progress, expected_receipt, expires,
                                     quote["fee_reserve"] + new_account_rent, quote["fees"] // 3, paid, mark)
    else:
        one, two = _steps_one_two(rpc, first, second, payer, price, progress, expected_receipt, expires,
                                  retry_cost, paid, (quote["fees"] + quote["priority_max"]) // count)
        state["sent"] = [one, two]
        _check_expiry(rpc, expires)
        progress("3/3 Completing the send")
        blockhash = mark()
        _leaving(1)
        signature = _send_step(rpc, "step 3", third, payer, price, blockhash=blockhash)
        _confirmed(rpc, signature, "step 3")
    try:
        _drop_pending(pending, wallet.nonce, expires)
    except (ValueError, OSError):
        pass
    return _sent_result(closed, [one, two, signature], paid, address, wallet.nonce, expires, cost)


def _execute_instruction(program, vault, receipt, sponsor, call, nonce, expiry):
    accounts = [AccountMeta(vault, False, True), AccountMeta(receipt, False, False),
                AccountMeta(call.program_id, False, False), AccountMeta(sponsor, True, False)]
    if len(call.accounts) > 61 or len({meta.pubkey for meta in accounts}) != 4 or call.program_id == program:
        raise ValueError("This asset's transfer request has invalid accounts.")
    indices = {meta.pubkey: index for index, meta in enumerate(accounts)}
    flags = {}
    metas = bytearray()
    for meta in call.accounts:
        address = meta.pubkey
        if meta.is_signer and address not in (vault, sponsor):
            raise ValueError("This asset requires an additional signature.")
        flag = (meta.is_writable << 6) | (meta.is_signer << 7)
        if flags.setdefault(address, flag) != flag:
            raise ValueError("The same account appears twice with different signer or writable flags. "
                             "Give both entries the same flags.")
        if address not in indices:
            indices[address] = len(accounts)
            accounts.append(meta)
        metas.append(indices[address] | flag)
    accounts[3] = AccountMeta(sponsor, True, bool(flags.get(sponsor, 0) & 0x40))
    data = b"\x04" + struct.pack("<QQB", nonce, expiry, len(metas)) + metas + call.data
    action = Instruction(program, data, accounts)
    last_fits(program, sponsor, [action])
    return action


def last_fits(program, sponsor, last):
    """Refuses when the last transaction, with these instructions between its proof step and its receipt close, carries more than 64 keys."""
    keys = {sponsor, program}
    for instruction in last:
        keys |= {instruction.program_id, *(meta.pubkey for meta in instruction.accounts)}
    if len(keys) > 64:
        raise ValueError(f"This call needs {len(keys)} accounts in one transaction; the limit is 64. "
                         "Use fewer distinct accounts.")


def sol_balance(rpc, wallet):
    minimum = _minimum_balance(rpc, wallet.size or 81)
    return {"total_lamports": wallet.balance, "spendable_lamports": max(0, wallet.balance - minimum)}
