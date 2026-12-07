#!/usr/bin/env python3
"""Record the reference Python client end to end against a stub RPC; writes cli/fixtures/<name>.json.

Usage: record.py [NAME ...]   (default: every scenario)
Scenarios in BASALT_ONLY cover behaviour the Python client lacks; they are recorded with the client given in
BASALT_CLIENT (a debug build of the basalt executable) and checked by hand before they are kept.
"""

import base128
import hashlib
import json
import os
import struct
import subprocess
import sys

from stub import GENESIS, PYCLIENT, ROOT, Stub, decode_transaction, prepare, run_client

sys.path.insert(0, os.path.join(ROOT, "client"))

from solders.keypair import Keypair  # noqa: E402
from solders.pubkey import Pubkey  # noqa: E402

import network  # noqa: E402
import wallet  # noqa: E402
from localnet import receipt_address  # noqa: E402

STATE = os.environ.get("CLIFIX_STATE", os.path.join(ROOT, "..", "state", "CLIFIX"))
FIXTURES = os.path.join(ROOT, "cli", "fixtures")
OPENSSL = "/opt/homebrew/opt/openssl@3/bin/openssl"
SLOT = 400_000
BLOCKHASH = "9fXbjm2vPXbVc1P5W8f2YbXSo2eQmbDDZ3FJpThJ8rSD"
FEE = 5000
LOADER = "BPFLoaderUpgradeab1e11111111111111111111111"
SYSTEM = "11111111111111111111111111111111"
TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
MPL_CORE = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d"
PROGRAM = Pubkey.from_bytes(wallet.DEMO_PROGRAM)
DOMAIN = wallet.DEMO_DOMAIN
KEY_ARGS = ["--key", "key.pem", "--fees", "fees.json"]


def rent(space):
    return (space + 128) * 6960


def addr(byte):
    return Pubkey.from_bytes(bytes([byte]) * 32)


def test_pem(name):
    path = os.path.join(STATE, "keys", name)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pem = subprocess.run([OPENSSL, "genpkey", "-algorithm", wallet.SCHEME], check=True,
                             capture_output=True).stdout
        with open(path, "wb") as file:
            file.write(pem)
    with open(path) as file:
        return file.read()


PEM = test_pem("wallet.pem")
NEW_PEM = test_pem("new.pem")
KEY = wallet.public_key(PEM.encode())
VAULT, BUMP = Pubkey.find_program_address([wallet.VAULT_SEED, DOMAIN, KEY], PROGRAM)
PAYER = Keypair.from_seed(bytes([9]) * 32)
FEE_ADDRESS = PAYER.pubkey()
RECIPIENT = addr(7)
OTHER = addr(8)
MINT = addr(20)
MINT22 = addr(21)
NFT = addr(22)
ASSET = addr(23)


def ata(owner, mint, program):
    return Pubkey.find_program_address([bytes(owner), bytes(Pubkey.from_string(program)), bytes(mint)],
                                       Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"))[0]


def vault_data(nonce, head=None, expiry=0):
    data = b"QKEEPV01" + DOMAIN + KEY + struct.pack("<Q", nonce) + bytes([BUMP])
    return data + head + struct.pack("<Q", expiry) if head else data


def mint_data(decimals, supply, extensions=b""):
    data = struct.pack("<I", 1) + bytes(32) + struct.pack("<QBB", supply, decimals, 1) + bytes(36)
    return data + bytes(83) + b"\x01" + extensions if extensions else data


def transfer_fee(basis_points, maximum):
    newer = struct.pack("<QQH", 0, maximum, basis_points)
    return struct.pack("<HH", 1, 108) + bytes(72) + newer + newer


def token_data(mint, owner, amount, state=1):
    return bytes(mint) + bytes(owner) + struct.pack("<Q", amount) + bytes(36) + bytes([state]) + bytes(56)


def hook(program):
    return struct.pack("<HH", 14, 64) + bytes(32) + bytes(program)


def core_asset(owner):
    return (b"\x01" + bytes(owner) + b"\x00" + struct.pack("<I", 4) + b"Rock"
            + struct.pack("<I", 15) + b"https://x.test/" + b"\x00")


class World:
    """Account state answered by the stub while recording."""

    def __init__(self, accounts=(), tokens=(), fee_lamports=50_000_000, busy=None, refuse_simulation=False,
                 genesis=GENESIS, program=None, after_send=(), vault_nonces=()):
        self.genesis, self.program = genesis, program
        self.vault_nonces = list(vault_nonces)
        self.after_send = list(after_send)
        self.slot = SLOT
        self.accounts = {str(a): (owner, data, lamports) for a, owner, data, lamports in accounts}
        self.accounts.setdefault(str(FEE_ADDRESS), (SYSTEM, b"", fee_lamports))
        self.tokens = [{key: value for key, value in token.items() if key != "mint"} for token in tokens]
        for token in tokens:
            mint, program, data = token["mint"]
            self.accounts.setdefault(str(mint), (program, data, rent(len(data))))
        self.busy = dict(busy or {})
        self.begun = bytes(65)
        self.refuse = refuse_simulation

    def context(self, value):
        return {"context": {"apiVersion": "2.3.0", "slot": self.slot}, "value": value}

    def __call__(self, method, params):
        if self.busy.get(method):
            self.busy[method] -= 1
            return 429, None
        return 200, {"result": getattr(self, method)(*params)}

    def getGenesisHash(self):
        return self.genesis

    def getSlot(self, options):
        return SLOT

    def getEpochInfo(self, options):
        return {"absoluteSlot": SLOT, "blockHeight": SLOT, "epoch": 5, "slotIndex": 0, "slotsInEpoch": 432_000}

    def getLatestBlockhash(self, options):
        return self.context({"blockhash": BLOCKHASH, "lastValidBlockHeight": SLOT + 150})

    def getFeeForMessage(self, message, options):
        return self.context(FEE)

    def getMinimumBalanceForRentExemption(self, space, options):
        return rent(space)

    def getBalance(self, address, options):
        return self.context(self.accounts.get(address, (None, b"", 0))[2])

    def getAccountInfo(self, address, options):
        if self.program is not None and address in self.program:
            return self.context({"data": [base64.b64encode(self.program[address]).decode(), "base64"],
                                 "executable": self.program[address][:1] == b"\x02", "lamports": 1141440, "owner": LOADER,
                                 "rentEpoch": 18446744073709551615, "space": len(self.program[address])})
        if address == str(PROGRAM):
            return self.context({"data": ["", "base64"], "executable": True, "lamports": 1141440,
                                 "owner": LOADER, "rentEpoch": 18446744073709551615, "space": 36})
        if address not in self.accounts:
            return self.context(None)
        owner, data, lamports = self.accounts[address]
        if address == str(VAULT) and self.vault_nonces:
            nonce = self.vault_nonces.pop(0)
            if nonce is not None:
                data = data[:72] + struct.pack("<Q", nonce) + data[80:]
        return self.context({"data": [base64.b64encode(data).decode(), "base64"], "executable": False,
                             "lamports": lamports, "owner": owner, "rentEpoch": 18446744073709551615,
                             "space": len(data)})

    def getTokenAccountsByOwner(self, owner, wanted, options):
        def matches(token):
            if "mint" in wanted:
                return base64.b64decode(token["account"]["data"][0])[:32] == bytes(Pubkey.from_string(wanted["mint"]))
            return token["account"]["owner"] == wanted["programId"]
        return self.context([token for token in self.tokens if matches(token)])

    def getMultipleAccounts(self, addresses, options):
        return self.context([self.getAccountInfo(address, options)["value"] for address in addresses])

    def simulateTransaction(self, wire, options):
        err = {"InstructionError": [0, {"Custom": 17}]} if self.refuse else None
        accounts = None
        if "accounts" in options:
            accounts = [{"data": [base64.b64encode(self.begun + bytes(28)).decode(), "base64"], "owner": str(PROGRAM),
                         "lamports": rent(93), "executable": False}]
        return self.context({"err": err, "logs": [], "accounts": accounts, "unitsConsumed": 23_456,
                             "returnData": None, "innerInstructions": None, "replacementBlockhash": None})

    def sendTransaction(self, wire, options):
        for instruction in decode_transaction(wire)["instructions"]:
            data = base64.b64decode(instruction["data"])
            if instruction["program"] == str(PROGRAM) and data[:1] == b"\x05":
                key, rest = data[17:49], data[49 + 2928:]
                context, digest = rest[1:1 + rest[0]], rest[1 + rest[0]:]
                self.begun = b"\x06" + key + hashlib.sha256(b"\x00" + rest[:1] + context + digest).digest()
        for address, owner, data, lamports in self.after_send:
            self.accounts[str(address)] = (owner, data, lamports)
        self.after_send = []
        self.slot = SLOT + 1
        return decode_transaction(wire)["signature"]

    def getSignatureStatuses(self, signatures, *options):
        return self.context([{"slot": SLOT + 1, "confirmations": None, "err": None, "status": {"Ok": None},
                              "confirmationStatus": "confirmed"} for _ in signatures])

    def getTransaction(self, signature, options):
        return None


def listed(address, mint, program, amount, decimals, extensions=b"", owner=None):
    """A token account as the sliced listing gives it, with its mint for the world to hold."""
    data = bytes(mint) + bytes(owner or VAULT) + struct.pack("<Q", amount)
    return {"pubkey": str(address), "account": {
        "owner": program, "executable": False, "lamports": rent(165), "rentEpoch": 18446744073709551615, "space": 165,
        "data": [base64.b64encode(data).decode(), "base64"]}, "mint": (mint, program, mint_data(decimals, 10**9, extensions))}


def opened(balance=2_000_000_000, nonce=3, head=None, expiry=0):
    return (VAULT, str(PROGRAM), vault_data(nonce, head, expiry), balance)


def unopened(balance=1_000_000_000):
    return (VAULT, SYSTEM, b"", balance)


def recipient(balance=1_000_000):
    return (RECIPIENT, SYSTEM, b"", balance)


def plan_state():
    scope = DOMAIN + bytes(PROGRAM) + bytes(VAULT) + KEY
    _, details = wallet.payment_plan(scope, bytes(FEE_ADDRESS), 3, SLOT + 1500, [(bytes(RECIPIENT), 1_000_000), (bytes(OTHER), 2_000_000)])
    first = details["payments"][0]
    head = hashlib.sha256(wallet.pay_message(scope, bytes(RECIPIENT), 1_000_000, first["nonce"], SLOT + 1500,
                                             bytes.fromhex(first["next"]))).digest()
    return head, first


HEAD, FIRST = plan_state()
RECEIPT = receipt_address(PAYER, VAULT, 5, PROGRAM)[1]
SPL_SOURCE = ata(VAULT, MINT, TOKEN)
SEND = ["--local", "send", *KEY_ARGS, "--yes"]
MAINNET_PROGRAM = Pubkey.from_bytes(network.MAINNET_PROGRAM)
MAINNET_VAULT = Pubkey.find_program_address([wallet.VAULT_SEED, bytes(Pubkey.from_string(network.MAINNET_GENESIS)), KEY],
                                            MAINNET_PROGRAM)[0]


def deployed(program):
    data = Pubkey.find_program_address([bytes(program)], Pubkey.from_string(LOADER))[0]
    with open(os.path.join(ROOT, "cli", "net", "tests", "accepted_program.so"), "rb") as file:
        return {str(program): b"\x02\0\0\0" + bytes(data), str(data): b"\x03\0\0\0" + bytes(41) + file.read() + bytes(512)}


DEPLOYED = deployed(MAINNET_PROGRAM)
DEVNET_DEPLOYED = deployed(Pubkey.from_bytes(network.PROGRAM))
MAINNET_SEND = ["--rpc", "{RPC}", "send", str(RECIPIENT), "0.1", *KEY_ARGS, "--yes"]



def held(count, first=40, amount=1_000_000):
    """Associated token accounts holding `count` tokens of distinct mints."""
    return [listed(ata(VAULT, addr(first + at), TOKEN), addr(first + at), TOKEN, amount + at if amount else 0, 6) for at in range(count)]


SCENARIOS = {
    "mainnet_program_absent": (MAINNET_SEND, World(genesis=network.MAINNET_GENESIS, program={}), True),
    "mainnet_send_sol_first": (MAINNET_SEND, World([(MAINNET_VAULT, SYSTEM, b"", 1_000_000_000)],
                                                   genesis=network.MAINNET_GENESIS, program=DEPLOYED), True),
    "mainnet_assets_default": (["--rpc", "{RPC}", "assets", *KEY_ARGS], World(genesis=network.MAINNET_GENESIS), True),
    "endpoint_wrong_genesis": (["--network", "devnet", "--rpc", "{RPC}", "assets", *KEY_ARGS], World(), True),
    "endpoint_http_refused": (["--rpc", "http://rpc.example.com/v1/k", "assets", *KEY_ARGS], World(), True),
    "devnet_flag_assets": (["--devnet", "--rpc", "{RPC}", "assets", *KEY_ARGS],
                           World(genesis=network.DEVNET_GENESIS, program=DEVNET_DEPLOYED), True),
    "devnet_network_assets": (["--network", "devnet", "--rpc", "{RPC}", "assets", *KEY_ARGS],
                              World(genesis=network.DEVNET_GENESIS, program=DEVNET_DEPLOYED), True),
    "network_unknown_refused": (["--network", "testnet", "assets", *KEY_ARGS], World(), True),
    "new": (["--local", "new", *KEY_ARGS], World(), False),
    "address": (["--local", "address", *KEY_ARGS], World(), True),
    "assets_empty": (["--local", "assets", *KEY_ARGS], World(), True),
    "assets_filled": (["--local", "assets", *KEY_ARGS], World([opened()], [
        listed(SPL_SOURCE, MINT, TOKEN, 1_500_000, 6),
        listed(addr(30), MINT22, TOKEN_2022, 42, 0),
    ]), True),
    "assets_tokens_0": (["--local", "assets", *KEY_ARGS], World([opened()]), True),
    "assets_tokens_3": (["--local", "assets", *KEY_ARGS], World([opened()], held(3)[::-1]), True),
    "assets_tokens_25": (["--local", "assets", *KEY_ARGS], World([opened()], held(25)), True),
    "assets_empty_accounts_4": (["--local", "assets", *KEY_ARGS], World([opened()], held(1) + held(4, 80, 0)), True),
    "assets_all_empty_4": (["--local", "assets", "--all", *KEY_ARGS], World([opened()], held(1) + held(4, 80, 0)), True),
    "send_sol_first": ([*SEND[:2], str(RECIPIENT), "0.1", *SEND[2:]], World([unopened()]), True),
    "send_sol_later": ([*SEND[:2], str(RECIPIENT), "0.25", *SEND[2:]], World([opened(), recipient()]), True),
    "send_sol_below_minimum": ([*SEND[:2], str(RECIPIENT), "1.999", *SEND[2:]], World([opened(), recipient()]), True),
    "send_spl_existing": ([*SEND[:2], str(RECIPIENT), "0.5", "--token", str(MINT), *SEND[2:]], World([
        opened(), (MINT, TOKEN, mint_data(6, 10**9), rent(82)),
        (SPL_SOURCE, TOKEN, token_data(MINT, VAULT, 1_500_000), rent(165)),
        (ata(RECIPIENT, MINT, TOKEN), TOKEN, token_data(MINT, RECIPIENT, 0), rent(165)),
    ]), True),
    "send_token2022_new_account": ([*SEND[:2], str(RECIPIENT), "7", "--token", str(MINT22), *SEND[2:]], World([
        opened(), (MINT22, TOKEN_2022, mint_data(2, 10**6), rent(82)),
        (ata(VAULT, MINT22, TOKEN_2022), TOKEN_2022, token_data(MINT22, VAULT, 5_000), rent(165)),
    ]), True),
    "send_nft_hook_without_program": ([*SEND[:2], str(RECIPIENT), "1", "--token", str(NFT), *SEND[2:]], World([
        opened(), (NFT, TOKEN_2022, mint_data(0, 1, hook(bytes(32))), rent(234)),
        (ata(VAULT, NFT, TOKEN_2022), TOKEN_2022, token_data(NFT, VAULT, 1), rent(165)),
    ]), True),
    "send_hook_active_refused": ([*SEND[:2], str(RECIPIENT), "1", "--token", str(NFT), *SEND[2:]], World([
        opened(), (NFT, TOKEN_2022, mint_data(0, 1, hook(addr(40))), rent(234)),
        (ata(VAULT, NFT, TOKEN_2022), TOKEN_2022, token_data(NFT, VAULT, 1), rent(165)),
    ]), True),
    "send_frozen_refused": ([*SEND[:2], str(RECIPIENT), "0.5", "--token", str(MINT), *SEND[2:]], World([
        opened(), (MINT, TOKEN, mint_data(6, 10**9), rent(82)),
        (SPL_SOURCE, TOKEN, token_data(MINT, VAULT, 1_500_000, 2), rent(165)),
    ]), True),
    "send_core_asset": ([*SEND[:2], str(RECIPIENT), "--asset", str(ASSET), *SEND[2:]], World([
        opened(), (ASSET, MPL_CORE, core_asset(VAULT), rent(60)),
    ]), True),
    "reclaim": (["--local", "reclaim", *KEY_ARGS, "--yes"], World([
        opened(nonce=5), (RECEIPT, str(PROGRAM), b"\x01" + bytes(92), rent(93)),
    ]), True),
    "close_token": (["--local", "close-token", str(MINT), *KEY_ARGS, "--yes"], World([
        opened(), (MINT, TOKEN, mint_data(6, 10**9), rent(82)),
        (SPL_SOURCE, TOKEN, token_data(MINT, VAULT, 0), rent(165)),
    ]), True),
    "plan_install": (["--local", "plan", *KEY_ARGS, "--yes", "--pay", f"{RECIPIENT}:1000000",
                      "--pay", f"{OTHER}:2000000"], World([opened(), recipient()]), True),
    "plan_cancel": (["--local", "plan", *KEY_ARGS, "--yes", "--cancel"],
                    World([opened(nonce=FIRST["nonce"], head=HEAD, expiry=SLOT + 1500)]), True),
    "claim": (["--local", "claim", str(RECIPIENT), "1000000", "--request", str(FIRST["nonce"]), "--next", FIRST["next"],
               "--wallet", str(VAULT), "--fees", "fees.json", "--yes"],
              World([opened(nonce=FIRST["nonce"], head=HEAD, expiry=SLOT + 1500), recipient()]), True),
    "sign_offline": (["--local", "sign", "--key", "key.pem", "--request", "7", "--expires", "500000",
                      "--sponsor", str(FEE_ADDRESS), "--recipient", str(RECIPIENT), "--amount", "5000"], World(), True),
    "send_sol_http_429": ([*SEND[:2], str(RECIPIENT), "0.25", *SEND[2:]],
                          World([opened(), recipient()], busy={"getLatestBlockhash": 2}), True),
    "send_sol_later_verbose": ([*SEND[:2], str(RECIPIENT), "0.25", *SEND[2:], "--verbose"],
                               World([opened(), recipient()]), True),
    "send_sol_below_minimum_verbose": ([*SEND[:2], str(RECIPIENT), "1.999", *SEND[2:], "--verbose"],
                                       World([opened(), recipient()]), True),
    "send_token2022_fee": ([*SEND[:2], str(RECIPIENT), "7", "--token", str(MINT22), *SEND[2:]], World([
        opened(), (MINT22, TOKEN_2022, mint_data(2, 10**6, transfer_fee(250, 10**6)), rent(278)),
        (ata(VAULT, MINT22, TOKEN_2022), TOKEN_2022, token_data(MINT22, VAULT, 5_000), rent(165)),
    ]), True),
    "plan_sum_too_large": (["--local", "plan", *KEY_ARGS, "--yes", "--pay", f"{RECIPIENT}:{2**63}",
                            "--pay", f"{OTHER}:{2**63}"], World([opened(), recipient()]), True),
    "reclaim_none": (["--local", "reclaim", *KEY_ARGS, "--yes"], World([opened(nonce=5)]), True),
    "reclaim_earlier": (["--local", "reclaim", *KEY_ARGS, "--yes"], World([
        opened(nonce=6), (RECEIPT, str(PROGRAM), b"\x01" + bytes(92), rent(93)),
    ]), True),
    "reclaim_no_fee_key": (["--local", "reclaim", "--key", "key.pem", "--fees", "missing.json", "--yes"],
                           World([opened(nonce=5)]), True),
    "send_fees": ([*SEND[:2], "fees", "0.01", *SEND[2:]], World([opened()]), True),
    "send_after_interrupted": ([*SEND[:2], str(RECIPIENT), "0.25", *SEND[2:]], World([
        opened(nonce=5), recipient(), (RECEIPT, str(PROGRAM), b"\x03" + bytes(range(92)), rent(93)),
    ]), True),
    "send_after_interrupted_used": ([*SEND[:2], str(RECIPIENT), "0.25", *SEND[2:]], World([
        opened(nonce=5), recipient(), (RECEIPT, str(PROGRAM), b"\x03" + bytes(range(92)), rent(93)),
    ], after_send=[opened(nonce=6)]), True),
}

BASALT_ONLY = {
    "guided_start_no_key": (["--local"], World(), {}),
    "guided_start_with_key": (["--local"], World([
        opened(nonce=5), (RECEIPT, str(PROGRAM), b"\x03" + bytes(92), rent(93)),
    ]), {".basalt/fees.json": PAYER.to_json(), ".basalt/wallets/wallet-1.pem": PEM}),
    "send_guided_spl": (["--local", "send", "0.5", str(MINT), str(RECIPIENT), *KEY_ARGS, "--yes"],
                        SCENARIOS["send_spl_existing"][1], {"key.pem": PEM, "fees.json": PAYER.to_json()}),
    "fee_key_created": ([*SEND[:2], str(RECIPIENT), "0.25", *SEND[2:]], World([opened(), recipient()]),
                        {"key.pem": PEM}),
    "assets_no_fee_key": (["--local", "assets", *KEY_ARGS], World([opened()]), {"key.pem": PEM}),
    "guided_start_no_fee_key": (["--local"], World([opened()]), {".basalt/wallets/wallet-1.pem": PEM}),
}

BASALT_ONLY["session_first_start"] = (["--local"], World(), {".basalt/fees.json": PAYER.to_json()}, "\n\nq\n")
BASALT_ONLY["session_send_sol"] = (["--local", *KEY_ARGS], World([opened(), recipient()]),
                                   {"key.pem": PEM, "fees.json": PAYER.to_json()}, f"1\n1\n0.25\n{RECIPIENT}\ny\n\nq\n")
BASALT_ONLY["session_send_token"] = (["--local", *KEY_ARGS], World([(a, *v) for a, v in SCENARIOS["send_token2022_fee"][1].accounts.items()], [
    listed(ata(VAULT, MINT22, TOKEN_2022), MINT22, TOKEN_2022, 5_000, 2)]),
    {"key.pem": PEM, "fees.json": PAYER.to_json()}, f"1\n2\n7\n{RECIPIENT}\ny\n\nq\n")
BASALT_ONLY["session_core_asset"] = (["--local", *KEY_ARGS], SCENARIOS["send_core_asset"][1],
                                     {"key.pem": PEM, "fees.json": PAYER.to_json()}, f"1\n{ASSET}\n{RECIPIENT}\ny\n\nq\n")
BASALT_ONLY["session_fee_top_up"] = (["--local", *KEY_ARGS], World([opened()]),
                                     {"key.pem": PEM, "fees.json": PAYER.to_json()}, "4\n1\n0.01\ny\n\nq\n")

BASALT_ONLY["session_plan_install"] = (["--local", *KEY_ARGS], SCENARIOS["plan_install"][1],
                                       {"key.pem": PEM, "fees.json": PAYER.to_json()},
                                       f"4\n2\n1\n{RECIPIENT}\n0.001\n{OTHER}\n0.002\n\ny\n\nq\n")
BASALT_ONLY["session_claim"] = (["--local", *KEY_ARGS], SCENARIOS["claim"][1],
                                {"key.pem": PEM, "fees.json": PAYER.to_json()},
                                f"4\n2\n2\nbasalt --local claim {RECIPIENT} 1000000 --request {FIRST['nonce']} "
                                f"--next {FIRST['next']} --wallet {VAULT}\ny\n\nq\n")
VAULT_NONCES = (None, None, None, 5, 5)
PENDING_5 = f"wallet={VAULT}\nnetwork=local\nrequest=5\nlast_slot={SLOT + 150}\nlast_block_height={SLOT + 150}\n"
BASALT_ONLY["session_send_went_through"] = (["--local", *KEY_ARGS], World([opened(nonce=6), recipient()],
                                            vault_nonces=VAULT_NONCES),
                                            {"key.pem": PEM, "fees.json": PAYER.to_json(), f"pending-{VAULT}": PENDING_5},
                                            f"1\n1\n0.25\n{RECIPIENT}\n\nq\n")
BASALT_ONLY["session_send_blank"] = (["--local", *KEY_ARGS], World([opened(), recipient()]),
                                     {"key.pem": PEM, "fees.json": PAYER.to_json()},
                                     f"1\n\n1\n1\n\n\n1\n1\n0.25\n\n\n\nq\n")
BASALT_ONLY["session_back_steps"] = (["--local", *KEY_ARGS], World([opened()]),
                                     {"key.pem": PEM, "fees.json": PAYER.to_json()},
                                     "4\n2\n1\n\n\n5\n\n\n1\n1\n\n\nq\n")
BASALT_ONLY["session_tokens_25"] = (["--local", *KEY_ARGS], World([opened()], held(25)),
                                    {"key.pem": PEM, "fees.json": PAYER.to_json()}, "n\np\nq\n")

BACKUP = {"backup/key.pem": PEM, "backup/fees.json": PAYER.to_json()}
BASALT_ONLY["session_import"] = (["--local"], World([opened()]), BACKUP, "2\n'~/backup'\n\nq\n")
BASALT_ONLY["session_import_both"] = (["--local"], World([opened()]),
                                      {".basalt/fees.json": PAYER.to_json(), ".basalt/wallets/wallet-1.pem": PEM}, "4\n4\n\nq\n")
BASALT_ONLY["session_wallets"] = (["--local"], World([opened()]),
                                  {".basalt/fees.json": PAYER.to_json(), ".basalt/wallets/wallet-1.pem": PEM}, "5\nn\n\n5\n1\nq\n")
BASALT_ONLY["import_folder"] = (["--local", "import", "backup"], World(), BACKUP)

BORROWED = {"fee_key_created": "send_sol_later", "send_guided_spl": "send_spl_existing",
            "session_send_sol": "send_sol_later", "session_send_token": "send_token2022_fee",
            "session_core_asset": "send_core_asset", "session_fee_top_up": "send_fees",
            "session_plan_install": "plan_install", "session_claim": "claim"}


def record(name):
    if name in BASALT_ONLY:
        argv, world, files, *stdin = BASALT_ONLY[name]
        client = os.environ["BASALT_CLIENT"].split()
    else:
        argv, world, has_key = SCENARIOS[name]
        stdin = []
        files = {"fees.json": PAYER.to_json()}
        if has_key:
            files["key.pem"] = PEM
        client = PYCLIENT
    fixture = {"name": name, "argv": argv, "files": files, "genpkey": NEW_PEM if name in ("new", "session_first_start", "session_wallets") else None,
               "feekey": PAYER.to_json() if name == "fee_key_created" else None, "signatures": [], **({"stdin": stdin[0]} if stdin else {})}
    if name in BASALT_ONLY:
        fixture["reference"] = "basalt"
    work = os.path.join(STATE, "run", "work")
    env = prepare(work, fixture)
    log = os.path.join(STATE, "run", "signatures.log")
    if os.path.exists(log):
        os.remove(log)
    if name in BORROWED:
        with open(os.path.join(FIXTURES, f"{BORROWED[name]}.json")) as file:
            fixture["signatures"] = json.load(file)["signatures"]
        env["BASALT_TEST_SIGNATURES"] = os.path.join(STATE, "run", "signatures.txt")
        with open(env["BASALT_TEST_SIGNATURES"], "w") as file:
            file.write("\n".join(fixture["signatures"]) + "\n")
    stub = Stub(world)
    try:
        stdout, stderr, code = run_client(client, argv, {**env, "BASALT_TEST_SIGNATURE_LOG": log}, stub.port, work, fixture.get("stdin"))
    finally:
        stub.close()
    if os.path.exists(log) and client is PYCLIENT:
        with open(log) as file:
            fixture["signatures"] = file.read().split()
    fixture["exchanges"] = stub.exchanges
    fixture["transactions"] = [{"exchange": index, "base64": item["params"][0], **decode_transaction(item["params"][0])}
                               for index, item in enumerate(stub.exchanges) if item["method"] == "sendTransaction"]
    fixture.update(stdout=stdout.replace(work, "{HOME}"), stderr=stderr.replace(work, "{HOME}"), exit_code=code)
    with open(os.path.join(FIXTURES, f"{name}.json"), "w") as file:
        json.dump(fixture, file, indent=1)
        file.write("\n")
    return code, len(stub.exchanges), len(fixture["transactions"])


if __name__ == "__main__":
    for name in sys.argv[1:] or SCENARIOS:
        print(name, *record(name))
