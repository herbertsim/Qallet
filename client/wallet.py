#!/usr/bin/env python3
"""Create a Qallet address and manage its assets."""

import argparse
import hashlib
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
import Qallet


SCHEME = "SLH-DSA-SHA2-128s"
SIGNATURE_BYTES = 7856
WALLET_CONTEXT = "Basalt/wallet/2"
NOT_A_KEY = "This is not a Basalt wallet key file. Expected the unencrypted PEM file written by basalt new."
HOMEBREW_OPENSSL = "/opt/homebrew/opt/openssl@3/bin/openssl"
# DER SubjectPublicKeyInfo header for id-slh-dsa-sha2-128s and a 32-byte key.
PUBLIC_KEY_HEADER = bytes.fromhex("3030300b0609608648016503040314032100")
VAULT_SEED = b"quantu-keep-v1"
DEMO_DOMAIN = bytes([0x42]) * 64
DEMO_PROGRAM = bytes([0x60]) * 16
SOLDERS_REQUIRED = "requires solders==0.29.0 (see client/requirements.txt)"


def openssl(*args, data=b"", pass_fds=()):
    executable = os.environ.get("PQS_OPENSSL") or (
        HOMEBREW_OPENSSL if os.path.isfile(HOMEBREW_OPENSSL) else "openssl"
    )
    result = subprocess.run(
        [executable, *args], input=data, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, pass_fds=pass_fds,
    )
    if result.returncode:
        raise ValueError(f"OpenSSL {args[0]} failed (requires {SCHEME})")
    return result.stdout


def public_key(pem):
    try:
        openssl("pkey", "-passin", "pass:", "-check", "-noout", data=pem)
    except ValueError:
        raise ValueError(NOT_A_KEY) from None
    der = openssl("pkey", "-passin", "pass:", "-pubout", "-outform", "DER", data=pem)
    if len(der) != len(PUBLIC_KEY_HEADER) + 32 or not der.startswith(PUBLIC_KEY_HEADER):
        raise ValueError(f"expected a {SCHEME} key")
    key = der[len(PUBLIC_KEY_HEADER):]
    if not any(key):
        raise ValueError("public key must be nonzero")
    return key


def read_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("key must be a regular file")
        owned_private(path, info)
        data = file.read(4097)
        if len(data) > 4096:
            raise ValueError(NOT_A_KEY)
        return data


def owned_private(path, info):
    if info.st_uid != os.getuid():
        raise ValueError(f"The key file {path} belongs to another user. Use a key file you own.")
    if info.st_mode & 0o077:
        raise ValueError(f"The key file {path} must be closed to other users. Fix it with: chmod 600 {path}")


def save_key(path, data):
    if not os.path.basename(path):
        raise ValueError("expected a key filename")
    if os.path.lexists(path):
        raise ValueError(f"A file already exists at {path}. Choose a new path.")
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(path) or ".") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
        # Publish the synced file exclusively, including when path is a symlink.
        os.link(file.name, path, follow_symlinks=False)


def create_key(path):
    if os.path.lexists(path):
        raise ValueError(f"A file already exists at {path}. Choose another path with --key.")
    pem = openssl("genpkey", "-algorithm", SCHEME)
    key = public_key(pem)
    check_signature(key, bytes(32), sign_digest(pem, bytes(32)))
    save_key(path, pem)
    return key


def solana_pubkey():
    try:
        from solders.pubkey import Pubkey
    except ImportError as error:
        raise ValueError(SOLDERS_REQUIRED) from error
    return Pubkey


def vault_address(key, domain=DEMO_DOMAIN, program=DEMO_PROGRAM):
    pubkey = solana_pubkey()
    address, _ = pubkey.find_program_address([VAULT_SEED, domain, key], pubkey.from_bytes(program))
    return address


def on_network(call, args):
    try:
        return call()
    except ValueError as error:
        text = str(error)
        network = getattr(args.profile, "name", None)
        named = (text.replace(" is not a token mint.", f" is not a token mint on {network}. Check the mint with ./basalt assets.")
                 .replace(" is not a Metaplex Core asset.", f" is not a Metaplex Core asset on {network}."))
        if network is None or named == text or text.startswith("Solana RPC"):
            raise
        raise ValueError(named) from error


def hex32(value):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise argparse.ArgumentTypeError(f"{shown(value)} is not 64 hex digits.")
    return bytes.fromhex(value)


def shown(value):
    safe = "".join(c if " " <= c <= "~" else "?" for c in value)
    return safe[:61] + "..." if len(safe) > 64 else safe


def base58(data):
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    number, text = int.from_bytes(data, "big"), ""
    while number:
        number, digit = divmod(number, 58)
        text = alphabet[digit] + text
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + text


def recipient_address(value):
    if re.fullmatch(r"[a-fA-F0-9]{64}", value):
        return bytes.fromhex(value)
    try:
        if len(value) <= 44:
            return bytes(solana_pubkey().from_string(value))
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"{shown(value)} is not a Solana address.")


def uint64(value):
    if not re.fullmatch(r"[0-9]+", value):
        raise argparse.ArgumentTypeError(f"{shown(value)} is not a whole number. Enter digits only, such as 1000.")
    digits = value.lstrip("0") or "0"
    if len(digits) > 20 or int(digits) >= 1 << 64:
        raise argparse.ArgumentTypeError(f"{shown(value)} is too large.")
    return int(digits)


def slot_number(value):
    number = uint64(value)
    if number > 1 << 63:
        raise argparse.ArgumentTypeError(f"{shown(value)} is too large.")
    return number


def payment(value):
    recipient, separator, amount = value.partition(":")
    if not separator:
        raise argparse.ArgumentTypeError(f"{shown(value)} is not a payment. Write it as RECIPIENT:LAMPORTS.")
    amount = uint64(amount)
    if not amount:
        raise argparse.ArgumentTypeError("Enter a whole number of lamports, such as 250000.")
    return recipient_address(recipient), amount


def positive_amount(value):
    amount = uint64(value)
    if not amount:
        raise argparse.ArgumentTypeError("Enter a whole number of lamports, such as 250000.")
    return amount


def display_amount(amount, decimals):
    if decimals == 0:
        return str(amount)
    digits = str(amount).rjust(decimals + 1, "0")
    return (digits[:-decimals] + "." + digits[-decimals:]).rstrip("0").rstrip(".")


def token_units(token):
    if token.get("unread"):
        return f"{token['amount']:,} base units, mint not readable"
    computed = display_amount(token["amount"], token["decimals"])
    return f"{computed} (unscaled)" if token["scaled"] else computed


def send_amount(value, decimals, raw):
    if not raw:
        if not re.fullmatch(r"[0-9]+(\.[0-9]+)?|\.[0-9]+", value):
            raise ValueError("Enter a positive amount, such as 0.25.")
        whole, _, fraction = value.partition(".")
        fraction = fraction.rstrip("0")
        if len(fraction) > decimals:
            raise ValueError(f"This asset supports at most {decimals} decimal places.")
        value = whole + fraction.ljust(decimals, "0") or "0"
    if not uint64(value):
        raise ValueError("Enter a positive amount, such as 0.25.")
    return int(value)


def withdraw_message(scope, sponsor, recipient, amount, nonce, expiry):
    return b"Basalt/withdraw/3" + scope + sponsor + recipient + struct.pack("<QQQ", amount, nonce, expiry)


def plan_message(scope, sponsor, nonce, expiry, head):
    return b"Basalt/plan/3" + scope + sponsor + struct.pack("<QQ", nonce, expiry) + head


def pay_message(scope, recipient, amount, nonce, expiry, next_link):
    return b"Basalt/pay/2" + scope + recipient + struct.pack("<QQQ", amount, nonce, expiry) + next_link


def execute_message(scope, sponsor, nonce, expiry, target, accounts, data):
    header = b"Basalt/execute/3" + scope + sponsor + struct.pack("<QQ", nonce, expiry)
    metas = b"".join(address + bytes([writable | (signer << 1)])
                     for address, writable, signer in accounts)
    return header + target + bytes([len(accounts)]) + metas + data


def payment_plan(scope, sponsor, nonce, expiry, payments):
    if nonce + 1 + len(payments) >= 1 << 64:
        raise ValueError("The wallet cannot make enough requests to finish this plan.")
    head = bytes(32)
    claims = []
    for index in reversed(range(len(payments))):
        recipient, amount = payments[index]
        if not amount:
            raise ValueError("Each payment must be at least 1 lamport.")
        if recipient in (scope[32:64], scope[64:96], bytes(32)):
            raise ValueError("That address cannot receive payments from this wallet.")
        number = nonce + 1 + index
        fields = struct.pack("<QQ", amount, number)
        claims.append({"recipient": str(solana_pubkey().from_bytes(recipient)), "amount": amount, "nonce": number,
                       "next": head.hex(), "claim_data": (b"\x03" + fields + head).hex()})
        head = hashlib.sha256(pay_message(scope, recipient, amount, number, expiry, head)).digest()
    fields = struct.pack("<QQ", nonce, expiry) + head
    return plan_message(scope, sponsor, nonce, expiry, head), {"head": head.hex(), "authorize_data": (b"\x02" + fields).hex(),
                    "payments": list(reversed(claims))}


def request_digest(key, message):
    for tag in (b"Basalt/withdraw/3", b"Basalt/plan/3", b"Basalt/execute/3"):
        if message.startswith(tag):
            break
    else:
        raise ValueError("Only a complete wallet request can be signed.")
    scope = message[len(tag):len(tag) + 128]
    fields = message[len(tag) + 160:]
    domain, program, vault, request_key = (scope[i:i + 32] for i in range(0, 128, 32))
    if (len(scope) != 128 or not any(domain) or not any(program) or request_key != key
            or vault != bytes(vault_address(key, domain, program))):
        raise ValueError("The request does not match this wallet key and network.")
    if message[len(tag) + 128:len(tag) + 160] in (bytes(32), vault, program):
        raise ValueError("The sponsor must be the fee address that will send the request.")
    if tag == b"Basalt/withdraw/3" and len(fields) == 56:
        amount, nonce, expiry = struct.unpack_from("<QQQ", fields, 32)
        if not amount or fields[:32] in (vault, program, bytes(32)):
            raise ValueError("Check the amount and recipient address.")
    elif tag == b"Basalt/plan/3" and len(fields) == 48:
        nonce, expiry = struct.unpack_from("<QQ", fields)
    elif tag == b"Basalt/execute/3" and len(fields) >= 49:
        nonce, expiry = struct.unpack_from("<QQ", fields)
        count = fields[48]
        if fields[16:48] == program or count > 61 or len(fields) < 49 + count * 33:
            raise ValueError("The asset request is incomplete or invalid.")
        flags = {}
        for offset in range(49, 49 + 33 * count, 33):
            address, flag = fields[offset:offset + 32], fields[offset + 32]
            if flag > 3 or flags.setdefault(address, flag) != flag:
                raise ValueError("The asset request gives conflicting permissions.")
    else:
        raise ValueError("Only a complete wallet request can be signed.")
    if not expiry or nonce == (1 << 64) - 1:
        raise ValueError("Choose a valid request number and expiry.")
    return hashlib.sha256(message).digest()


def sign_request(pem, key, message):
    digest = request_digest(key, message)
    signature = sign_digest(pem, digest)
    check_signature(key, digest, signature)
    return digest, signature


def sign_digest(pem, digest):
    """Signs a digest under the wallet context."""
    # The PEM travels on standard input; the digest is a regular file, whose size OpenSSL reads.
    with tempfile.TemporaryDirectory() as folder:
        name = os.path.join(folder, "digest")
        with open(name, "wb") as file:
            file.write(digest)
        signature = openssl(
            "pkeyutl", "-sign", "-rawin", "-inkey", "/dev/stdin", "-passin", "pass:",
            "-pkeyopt", f"context-string:{WALLET_CONTEXT}", "-in", name, data=pem,
        )
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError(f"expected a {SIGNATURE_BYTES}-byte signature")
    return signature


def check_signature(key, digest, signature):
    """Refuses a signature the wallet key's public half does not verify."""
    with tempfile.TemporaryDirectory() as folder:
        names = [os.path.join(folder, name) for name in ("key", "digest", "signature")]
        for name, data in zip(names, (PUBLIC_KEY_HEADER + key, digest, signature)):
            with open(name, "wb") as file:
                file.write(data)
        try:
            openssl(
                "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER", "-inkey", names[0],
                "-pkeyopt", f"context-string:{WALLET_CONTEXT}", "-in", names[1], "-sigfile", names[2],
            )
        except ValueError:
            raise ValueError("The wallet key did not produce a valid signature. Nothing was sent.") from None


def _private_directory(path, create):
    if create:
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
    if not os.path.lexists(path):
        return
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError(f"{path} must be a private directory you own with mode 0700.")


NEW_WALLET = ("A wallet is already in ~/.basalt/wallets. Create another in the screen under Wallets, "
              "or choose a new file with --key FILE.")
SEVERAL_WALLETS = "Several wallets are in ~/.basalt/wallets. Choose one with --key FILE."


def wallet_list(folder):
    found = []
    for entry in os.scandir(folder) if os.path.isdir(folder) and not os.path.islink(folder) else ():
        name = entry.name[:-4] if entry.name.lower().endswith(".pem") else ""
        if entry.is_file(follow_symlinks=False) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,23}", name):
            number = name[7:] if name.startswith("wallet-") else ""
            found.append((int(number) if number.isdigit() else 1 << 64, name, entry.path))
    return [path for _, _, path in sorted(found)]


def default_key(command, folder):
    found = wallet_list(folder)
    if not found:
        return os.path.join(folder, "wallet-1.pem")
    if command in ("new", "keygen"):
        raise ValueError(NEW_WALLET)
    if len(found) > 1:
        raise ValueError(SEVERAL_WALLETS)
    return found[0]


def same_folder(a, b):
    """Whether two paths name the same folder: the same entry when both exist, else the same real path."""
    if os.path.exists(a) and os.path.exists(b):
        return os.path.samefile(a, b)
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def state_folder(key_path):
    folder = os.path.dirname(os.path.abspath(key_path))
    basalt = os.path.abspath(os.path.expanduser("~/.basalt"))
    return basalt if same_folder(folder, os.path.join(basalt, "wallets")) else folder


def key_paths(args, profile):
    directory = os.path.abspath(os.path.expanduser("~/.basalt"))
    wallets = os.path.join(directory, "wallets")
    for name in ("key", "fees"):
        if getattr(args, name, None) == "":
            raise ValueError(f"Give a file after --{name}.")
    chosen = getattr(args, "key", None) or os.environ.get("BASALT_KEY")
    named = args.command in ("claim", "reclaim") and args.wallet is not None
    if not named and not chosen:
        for folder in (directory, wallets):
            _private_directory(folder, False)
    key = None if named else os.path.expanduser(chosen or default_key(args.command, wallets))
    fees = os.path.expanduser(getattr(args, "fees", None) or os.environ.get("BASALT_FEES")
                              or os.environ.get(profile.payer_env) or f"{directory}/fees.json")
    uses_fees = args.command not in ("address", "keygen", "sign") and not (
        args.command == "plan" and args.request is not None
    )
    if uses_fees and key is not None and os.path.realpath(key) == os.path.realpath(fees):
        raise ValueError("Choose different paths for the wallet key and fee key.")
    paths = [path for path in (key, fees if uses_fees else None) if path is not None]
    parents = [os.path.dirname(os.path.abspath(path)) for path in paths]
    has = lambda folder: any(same_folder(parent, folder) for parent in parents)
    for folder in (directory, wallets) if has(wallets) else (directory,) if has(directory) else ():
        _private_directory(folder, args.command in ("new", "keygen"))
    return key, fees


EARLIER = 16


def command_text(args, verb, fees=None, key=True):
    import shlex

    profile = choose_profile(args)
    parts = ["./basalt"]
    if profile.name == "local":
        parts.append("--local")
    else:
        parts.extend(("--network", profile.name))
    parts.append(verb)
    if key and (getattr(args, "key", None) or os.environ.get("BASALT_KEY")):
        parts.extend(("--key", getattr(args, "key", None) or os.environ["BASALT_KEY"]))
    fees = fees or getattr(args, "fees", None) or os.environ.get("BASALT_FEES") or os.environ.get(profile.payer_env)
    if fees:
        parts.extend(("--fees", fees))
    return shlex.join(parts)


def rpc_note(args):
    """The sentence that follows a printed command when a custom endpoint is in use."""
    custom = not args.local and os.environ.get("BASALT_RPC")
    return " Use the same --rpc." if getattr(args, "rpc", None) is not None or custom else ""


def network_given(args):
    if getattr(args, "network", None) is not None:
        return args.network
    if getattr(args, "devnet", False):
        return "devnet"
    return os.environ.get("BASALT_NETWORK") or None


def choose_profile(args):
    """The network and endpoint: options, then BASALT_NETWORK and BASALT_RPC, then mainnet."""
    from network import DEVNET, LOCAL, MAINNET, with_endpoint

    devnet = getattr(args, "devnet", False)
    option = network_given(args) if getattr(args, "network", None) is not None or devnet else None
    if args.local and option is not None or devnet and getattr(args, "network", "devnet") != "devnet":
        raise ValueError("Choose one network with --local or --devnet.")
    if args.local:
        return LOCAL
    name = network_given(args)
    name = "mainnet" if name is None else name
    profiles = {"mainnet": MAINNET, "devnet": DEVNET}
    if name not in profiles:
        raise ValueError("Choose the network mainnet or devnet.")
    if getattr(args, "rpc", None) == "":
        raise ValueError("Choose an endpoint URL with --rpc.")
    rpc = getattr(args, "rpc", None) or os.environ.get("BASALT_RPC")
    return with_endpoint(profiles[name], rpc) if rpc else profiles[name]


def fit(text):
    lines = []
    for line in text.split("\n"):
        if len(line) <= 78:
            lines.append(line)
            continue
        sentences = re.split(r"(?<=\.) (?=[A-Z])", line)
        for sentence in sentences:
            while len(sentences) == 1 and len(sentence) > 78 and not any(len(w) >= 32 or "/" in w for w in sentence.split(" ")):
                cuts = [m.start() for m in re.finditer(r"[,:](?= )", sentence) if m.start() + 1 <= 78]
                if not cuts:
                    break
                lines.append(sentence[:cuts[-1] + 1])
                sentence = sentence[cuts[-1] + 2:]
            lines.append(sentence)
    return "\n".join(lines)


def print_fee_budget(budget):
    print(fit(f"Keep {budget['minimum']:,} lamports at the fee address for one send "
          f"({budget['fees']:,} in fees, {budget['receipt_rent']:,} returned after the send, "
          f"{budget['fee_reserve']:,} kept in the address). "
          f"Its {budget['fee_balance']:,} lamports cover {budget['sends']:,} such sends without a priority fee."))


def new(args, profile, key_path, fee_path):
    from solders.keypair import Keypair
    from localnet import connect, fee_budget, read_fee_key
    from network import verify_genesis

    if os.path.lexists(key_path):
        raise ValueError(f"A file already exists at {key_path}. Choose another path with --key.")
    reuse = os.path.lexists(fee_path)
    payer = read_fee_key(fee_path) if reuse else Keypair()
    rpc = connect(profile)
    verify_genesis(rpc, profile)
    budget = fee_budget(rpc, payer.pubkey())
    if not reuse:
        save_key(fee_path, payer.to_json().encode("ascii"))
    key = create_key(key_path)
    address = vault_address(key, profile.domain, profile.program)
    print(f"Wallet address {address}")
    print(f"Fee address {payer.pubkey()} pays for your sends.")
    print()
    print_fee_budget(budget)
    print()
    print(f"Back up your wallet key at {key_path} (needed to spend) and your fee key at {fee_path} "
          "(needed to return a deposit from an interrupted send).")
    print()
    if budget["sends"]:
        print("Fund the wallet address, then run")
    else:
        print("Fund the wallet and fee addresses, then run")
    print(command_text(args, "assets"))
    if rpc_note(args):
        print(rpc_note(args).strip())
    return {"wallet": str(address), "fee_address": str(payer.pubkey()), **budget}


PROGRAM_RECIPIENT = "This address is a program account: the network marks it executable. Only that program's authority could move SOL sent there. Choose another recipient."
SYSVAR = "Sysvar1111111111111111111111111111111111111"
LOADERS = ("BPFLoader1111111111111111111111111111111111", "BPFLoader2111111111111111111111111111111111",
           "BPFLoaderUpgradeab1e11111111111111111111111", "LoaderV411111111111111111111111111111111111",
           "NativeLoader1111111111111111111111111111111")


def recipient_account(rpc, recipient, sent="SOL"):
    """Reads a recipient account; refuses one the network marks executable, naming what is sent."""
    from localnet import PROGRAM_ACCOUNT, read_account

    try:
        return read_account(rpc, recipient)
    except ValueError as error:
        if str(error).endswith(PROGRAM_ACCOUNT):
            raise ValueError(PROGRAM_RECIPIENT.replace("SOL", sent)) from None
        raise


def token_owned(account):
    """Whether an account belongs to the Token program or Token-2022."""
    from assets import TOKEN, TOKEN_2022

    return account[0] in (str(TOKEN), str(TOKEN_2022))


def wallet_account(account, program):
    """Whether an account is a Basalt wallet account of the program."""
    return account[0] == str(program) and account[1].startswith(b"QKEEPV01") and len(account[1]) in (81, 121)


TOKEN_RECIPIENT = ("This address is a token account or a mint, not a wallet address. "
                   "Use the address of the wallet that owns it.")


def asset_recipient(rpc, program, recipient, blocked, core):
    """Refuses a token or Core asset recipient that cannot hold what is sent."""
    from assets import ASSOCIATED_TOKEN, MPL_CORE, TOKEN, TOKEN_2022
    from localnet import SYSTEM

    if recipient in (SYSTEM, TOKEN, TOKEN_2022, ASSOCIATED_TOKEN, MPL_CORE, *blocked):
        raise ValueError("Choose a different recipient address.")
    account = recipient_account(rpc, recipient, "the asset" if core else "tokens")
    if account is None:
        return
    if token_owned(account):
        raise ValueError(TOKEN_RECIPIENT)
    if (account[0] == str(SYSTEM) and not account[1]) or wallet_account(account, program):
        return
    raise ValueError(f"This address cannot receive {'this asset' if core else 'tokens'}. Choose another recipient.")


def payee_cost(rpc, vault, program, recipient, amount):
    from assets import MPL_CORE
    from localnet import SYSTEM, _minimum_balance

    if recipient in (vault, SYSTEM, program):
        raise ValueError("Choose a different recipient address.")
    account = recipient_account(rpc, recipient)
    if account is not None and token_owned(account):
        raise ValueError(TOKEN_RECIPIENT)
    if account is not None and (account[0] in (str(MPL_CORE), SYSVAR, *LOADERS)
                                or (account[0] == str(program) and not wallet_account(account, program))):
        raise ValueError("This address cannot receive SOL. Choose another recipient.")
    if account is None:
        minimum = _minimum_balance(rpc, 0)
        if amount < minimum:
            raise ValueError(f"Send at least {minimum:,} lamports to open this recipient address.")
        return minimum
    return 0


def approve(args, description, cost):
    from localnet import check_fee_funds

    print(fit(description))
    print()
    print(f"Network fees {cost['fees']:,} lamports.")
    if cost.get("fee_address"):
        print(f"Paid from the fee address {cost['fee_address']}.")
    if cost.get("retry_fees"):
        print(f"Up to {cost['retry_fees']:,} more only if a step has to be sent again.")
    if cost["priority_max"]:
        print(fit(f"Up to {cost['priority_max']:,} additional lamports for faster processing. "
                  "Each step is priced after checking its work."))
    if cost.get("receipt_held"):
        print(fit(f"An earlier attempt of this request is closed first: its deposit of {cost['receipt_held']:,} "
                  f"lamports returns to the fee address, which then pays this send's deposit of "
                  f"{cost['receipt_refund']:,}. That deposit returns when finished."))
    elif cost["receipt_refund"]:
        print(fit(f"The temporary account holds {cost['receipt_refund']:,} lamports, "
                  f"with {cost['receipt_top_up']:,} from the fee address now. All return when finished."))
    if cost["vault_rent"]:
        print(fit(f"Opening the wallet keeps {cost['vault_rent']:,} lamports there, "
                  f"with {cost['vault_top_up']:,} from the fee address."))
    print()
    required = sum(cost[name] for name in ("fees", "priority_max", "fee_reserve", "receipt_top_up",
                                            "vault_top_up", "new_account_rent"))
    check_fee_funds(cost["fee_balance"], required)
    if not args.yes:
        if not sys.stdin.isatty():
            raise ValueError("Add --yes to run this command without a prompt.")
        if input("Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            raise ValueError("Cancelled.")


def describe_sol(amount):
    return f"{display_amount(amount, 9)} SOL ({amount:,} lamports)"


def describe_token(amount, decimals):
    return f"{display_amount(amount, decimals)} ({amount:,} base units)"


def check_spendable(rpc, wallet, amount, size=None):
    from localnet import _minimum_balance

    if not wallet.balance:
        raise ValueError("Fund the wallet address with SOL before sending.")
    spendable = max(0, wallet.balance - _minimum_balance(rpc, size or wallet.size or 81))
    if amount > spendable:
        raise ValueError(f"Only {spendable:,} lamports are spendable. Send less or fund the wallet address.")


def execute_builder(wallet, program, payer, call, setup=()):
    from localnet import _execute_instruction, last_fits

    metas = [(bytes(meta.pubkey), meta.is_writable, meta.is_signer) for meta in call.accounts]

    def build(receipt, expiry):
        action = _execute_instruction(program, wallet.address, receipt, payer, call, wallet.nonce, expiry)
        request = execute_message(wallet.scope(program), bytes(payer), wallet.nonce, expiry, bytes(call.program_id),
                                  metas, call.data)
        last_fits(program, payer, [*setup, action])
        return [*setup, action], request

    return build


def print_sol(rpc, wallet, fee_address):
    from localnet import fee_balance, sol_balance

    sol = sol_balance(rpc, wallet)
    print(fit(f"Wallet SOL {describe_sol(sol['total_lamports'])} total, "
              f"{describe_sol(sol['spendable_lamports'])} spendable."))
    if fee_address is None:
        return {"sol": sol}
    fees = fee_balance(rpc, fee_address)
    print(f"Fee address {fee_address} has {describe_sol(fees)}.")
    return {"sol": sol, "fee_lamports": fees}


def show_result(rpc, program, wallet, payer, profile, result, token_addresses=()):
    from localnet import _vault_state, read_account

    signature = result["signature"]
    print(f"Confirmed {signature}")
    earlier = result.get("failed_transactions")
    if earlier:
        print(f"{'Earlier attempts' if len(earlier) > 1 else 'An earlier attempt'} paid a fee: {' '.join(earlier)}")
    if profile.name == "mainnet":
        print(f"https://explorer.solana.com/tx/{signature}")
    elif profile.name == "devnet":
        print(f"https://explorer.solana.com/tx/{signature}?cluster=devnet")
    print()
    try:
        current = _vault_state(rpc, program, wallet.domain, wallet.key, wallet.address)
        result["balances"] = print_sol(rpc, current, payer)
        for label, address, decimals in token_addresses:
            account = read_account(rpc, address)
            amount = int.from_bytes(account[1][64:72], "little") if account else 0
            print(f"{label} now has {describe_token(amount, decimals)}.")
    except (ValueError, KeyError, TypeError):
        print("Balances could not be refreshed. Run ./basalt assets.")
    print()


def send(args, rpc, program, wallet, payer, sign):
    from solders.instruction import AccountMeta, Instruction
    from localnet import _minimum_balance, dry_run, read_account, relay

    pubkey = solana_pubkey().from_bytes
    extra_rent = 0
    token_addresses = ()
    fee_address = payer.pubkey()
    if args.recipient == "fees" and (args.token or args.asset):
        raise ValueError("Use fees as a recipient only for SOL.")
    recipient = fee_address if args.recipient == "fees" else pubkey(recipient_address(args.recipient))
    if args.collection is not None and args.asset is None:
        raise ValueError("Use --collection with --asset.")
    if args.asset is not None:
        from assets import prepare_core

        if args.amount is not None or args.raw:
            raise ValueError("For a Core asset, give its address with --asset and omit the amount.")
        asset = pubkey(args.asset)
        collection = pubkey(args.collection) if args.collection is not None else None
        call = on_network(lambda: prepare_core(rpc, read_account, wallet.address, fee_address, asset, recipient, collection),
                          args)
        asset_recipient(rpc, program, recipient, (wallet.address, program, asset, call.accounts[1].pubkey), True)
        dry_run(rpc, fee_address, [call])
        description = (f"Send one Core asset {asset} to {recipient}."
                       "\nThe fee address is the payer named to the Core program.")
        build = execute_builder(wallet, program, fee_address, call)
    elif args.amount is None:
        raise ValueError("Enter the amount to send.")
    elif args.token is not None:
        from assets import mint_details, prepare_token

        mint = pubkey(args.token)
        details = on_network(lambda: mint_details(rpc, read_account, mint), args)
        _, decimals, space, _ = details
        amount = send_amount(args.amount, decimals, args.raw)
        setup, call, token_fee, missing = prepare_token(rpc, read_account, wallet.address, fee_address, mint,
                                                        recipient, amount, details)
        asset_recipient(rpc, program, recipient, (wallet.address, program, mint), False)
        dry_run(rpc, fee_address, [setup, call])
        description = f"Send {describe_token(amount, decimals)} of token {mint} to {recipient}."
        if token_fee:
            description += (f"\nThe token charges {describe_token(token_fee, decimals)}. "
                            f"The recipient gets {describe_token(amount - token_fee, decimals)}.")
        if missing:
            account = read_account(rpc, setup.accounts[1].pubkey)
            rent = _minimum_balance(rpc, space)
            extra_rent = max(0, rent - (account[2] if account else 0))
            description += (f"\nThe recipient needs a token account. It keeps {rent:,} lamports, "
                            f"with {extra_rent:,} from the fee address.")
            if extra_rent < rent:
                description += (f"\nIf that address is emptied before the send lands, "
                                f"the fee address pays all {rent:,} lamports.")
        else:
            description += (f"\nIf the recipient closes that token account before the send lands, "
                            f"reopening it takes {_minimum_balance(rpc, space):,} lamports from the fee address.")
        build = execute_builder(wallet, program, fee_address, call, [setup])
        token_addresses = (("Wallet", call.accounts[0].pubkey, decimals),
                           ("Recipient", call.accounts[2].pubkey, decimals))
    else:
        amount = send_amount(args.amount, 9, args.raw)
        check_spendable(rpc, wallet, amount)
        rent = payee_cost(rpc, wallet.address, program, recipient, amount)
        description = f"Send {describe_sol(amount)} to {recipient}."
        if rent:
            description += f"\nThe recipient's new SOL address keeps {rent:,} lamports from this payment."

        def build(receipt, expiry):
            if receipt == recipient:
                raise ValueError("Choose a different recipient address.")
            accounts = [AccountMeta(wallet.address, False, True), AccountMeta(recipient, recipient == fee_address, True),
                        AccountMeta(receipt, False, False)]
            if recipient != fee_address:
                accounts.append(AccountMeta(fee_address, True, False))
            ix = Instruction(program, b"\x01" + struct.pack("<QQQ", amount, wallet.nonce, expiry), accounts)
            return [ix], withdraw_message(wallet.scope(program), bytes(fee_address), bytes(recipient), amount,
                                          wallet.nonce, expiry)

    if any(wallet.head):
        description += "\nThis also cancels the remaining payments of the current plan."
    result = relay(rpc, program, wallet, payer, build, sign, lambda cost: approve(args, description, cost),
                   lambda line: print(line, flush=True), price=args.priority_fee, new_account_rent=extra_rent)
    show_result(rpc, program, wallet, fee_address, args.profile, result, token_addresses)
    if args.asset is not None:
        print(f"Core asset {asset} was transferred to {recipient}.")
    return result


def install_plan(args, rpc, program, wallet, payer, sign):
    from solders.instruction import AccountMeta, Instruction
    from localnet import _minimum_balance, current_slot, relay

    payments = args.pay or []
    slot = current_slot(rpc)
    expires = args.expires if args.expires is not None else slot + 1500
    scope = wallet.scope(program)
    request, details = payment_plan(scope, bytes(payer.pubkey()), wallet.nonce, expires, payments)
    description = f"From wallet {wallet.address}.\nCancel the current payment plan."
    if payments:
        check_spendable(rpc, wallet, sum(amount for _, amount in payments), 121)
        opened = set()
        for recipient, amount in payments:
            if recipient not in opened:
                payee_cost(rpc, wallet.address, program, solana_pubkey().from_bytes(recipient), amount)
                opened.add(recipient)
        description = (f"From wallet {wallet.address}.\n"
                       "Install this payment plan. Its payments run in order, each when it is submitted.")
        description += (f"\nPayments can run through slot {expires}, "
                        f"{max(0, expires - slot):,} slots from now. Submit them earlier.")
        for item in details["payments"]:
            description += f"\nPay {describe_sol(item['amount'])} to {item['recipient']}."
        if any(wallet.head):
            description += "\nThis replaces the current plan: its remaining payments can no longer be claimed."
        if wallet.size < 121:
            extra = _minimum_balance(rpc, 121) - _minimum_balance(rpc, 81)
            description += f"\nKeep {extra:,} more lamports at the wallet address to store the plan."

    def build(receipt, expiry):
        ix = Instruction(program, bytes.fromhex(details["authorize_data"]), [
            AccountMeta(wallet.address, False, True), AccountMeta(receipt, False, False),
            AccountMeta(payer.pubkey(), True, False),
        ])
        return [ix], request

    def confirm(cost):
        approve(args, description, cost)
        if details["payments"]:
            print("Payments, valid once the plan is installed:", flush=True)
        for item in details["payments"]:
            print(json.dumps({name: item[name] for name in ("recipient", "amount", "nonce", "next")}), flush=True)

    result = relay(rpc, program, wallet, payer, build, sign, confirm,
                   lambda line: print(line, flush=True), price=args.priority_fee, expiry=expires)
    show_result(rpc, program, wallet, payer.pubkey(), args.profile, result)
    for item in details["payments"]:
        print(f"{command_text(args, 'claim', key=False)} {item['recipient']} {item['amount']} "
              f"--request {item['nonce']} --next {item['next']} --wallet {wallet.address}")
    if details["payments"] and rpc_note(args):
        print(rpc_note(args).strip())
    return {**result, **details}


def claim(args, rpc, program, wallet, payer):
    from solders.instruction import AccountMeta, Instruction
    from localnet import _check_expiry, _fee_quote, submit

    if not any(wallet.head):
        raise ValueError("There is no active payment plan. Run ./basalt plan to install one.")
    _check_expiry(rpc, wallet.expiry)
    recipient = solana_pubkey().from_bytes(args.recipient)
    request = pay_message(wallet.scope(program), args.recipient, args.amount, args.request, wallet.expiry, args.next)
    if wallet.nonce != args.request or hashlib.sha256(request).digest() != wallet.head:
        raise ValueError("That payment is not next in the plan. Check the commands printed by ./basalt plan.")
    check_spendable(rpc, wallet, args.amount)
    rent = payee_cost(rpc, wallet.address, program, recipient, args.amount)
    description = f"Pay {describe_sol(args.amount)} to {recipient}."
    if rent:
        description += f"\nThe recipient's new SOL address keeps {rent:,} lamports from this payment."
    description += f"\nThe payment comes from wallet {wallet.address}.\nThe fee key {payer.pubkey()} pays the fees."
    cost = _fee_quote(rpc, payer.pubkey(), 1, args.priority_fee)
    approve(args, description, {**cost, "receipt_refund": 0, "receipt_top_up": 0, "vault_rent": 0,
                               "vault_top_up": 0, "new_account_rent": 0})
    _check_expiry(rpc, wallet.expiry)
    ix = Instruction(program, b"\x03" + struct.pack("<QQ", args.amount, args.request) + args.next, [
        AccountMeta(wallet.address, False, True), AccountMeta(recipient, False, True),
    ])
    result = {"signature": submit(rpc, "payment", [ix], payer, args.priority_fee), "cost": cost}
    show_result(rpc, program, wallet, payer.pubkey(), args.profile, result)
    return result


def close_token(args, rpc, program, wallet, payer, sign):
    from assets import prepare_close
    from localnet import dry_run, read_account, relay, settled

    mint = solana_pubkey().from_bytes(args.token)
    call, address, rent, native = on_network(lambda: prepare_close(rpc, read_account, wallet.address, mint),
                                             args)
    dry_run(rpc, payer.pubkey(), [call])
    description = f"Close {'' if native else 'empty '}token account {address} of token {mint} and return {rent:,} lamports to {wallet.address}."
    if any(wallet.head):
        description += "\nThis also cancels the remaining payments of the current plan."
    build = execute_builder(wallet, program, payer.pubkey(), call)
    result = relay(rpc, program, wallet, payer, build, sign, lambda cost: approve(args, description, cost),
                   lambda line: print(line, flush=True), price=args.priority_fee)
    show_result(rpc, program, wallet, payer.pubkey(), args.profile, result)
    returned = settled(rpc, result["signature"], wallet.address)
    print(f"Returned {'about ' if returned is None else ''}{rent if returned is None else returned:,} lamports "
          f"to {wallet.address}.")
    return {**result, "closed_account": str(address), "returned_lamports": rent if returned is None else returned,
            "settled": returned is not None}


def offline(args, pem, key, profile):
    domain = args.domain or profile.domain
    program = args.program or profile.program
    if profile.endpoint is not None and (domain, program) != (profile.domain, profile.program):
        raise ValueError(f"The chosen wallet program does not match {profile.name}. Use --local for a test deployment.")
    from network import DEVNET, MAINNET

    for public in (MAINNET, DEVNET):
        if profile.name == "local" and (domain, program) == (public.domain, public.program):
            raise ValueError(f"This wallet program is the one of {public.name}. Use --network {public.name}.")
    address = bytes(vault_address(key, domain, program))
    if args.vault is not None and args.vault != address:
        raise ValueError("The wallet address does not match this key and network.")
    if not args.expires:
        raise ValueError("Set --expires to the request's expiry slot.")
    if args.sponsor is None:
        raise ValueError("Set --sponsor to the fee address that will send the request.")
    if args.sponsor in (bytes(32), address, program):
        raise ValueError("The sponsor is the fee address that will send the request. Check --sponsor.")
    scope = domain + program + address + key
    extra = {}
    fields = {"sponsor": base58(args.sponsor)}
    if args.command == "plan":
        request, extra = payment_plan(scope, args.sponsor, args.request, args.expires, args.pay or [])
    else:
        request = withdraw_message(scope, args.sponsor, args.recipient, args.amount, args.request, args.expires)
        fields.update(recipient=base58(args.recipient), amount=args.amount)
    fields.update(request=args.request, last_slot=args.expires, wallet=base58(address), program=base58(program),
                  domain=domain.hex())
    digest, signature = sign_request(pem, key, request)
    print(json.dumps({"public_key": key.hex(), "digest": digest.hex(), "signature": signature.hex(), **fields,
                      **extra}))


def command_parser():
    def shared(parser, top=False):
        for name in ("local", "devnet", "verbose"):
            parser.add_argument(f"--{name}", action="store_true", default=argparse.SUPPRESS,
                                help="same as --network devnet" if top and name == "devnet" else None)
        parser.add_argument("--key", metavar="PATH", default=argparse.SUPPRESS)
        parser.add_argument("--fees", metavar="PATH", default=argparse.SUPPRESS)
        parser.add_argument("--network", metavar="NAME", default=argparse.SUPPRESS,
                            help="mainnet (the default) or devnet" if top else None)
        parser.add_argument("--rpc", metavar="URL", default=argparse.SUPPRESS)

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    shared(parser, top=True)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help, *, sends=False):
        sub = commands.add_parser(name, help=help, allow_abbrev=False)
        shared(sub)
        if sends:
            sub.add_argument("--yes", action="store_true", help="confirm without a prompt")
            sub.add_argument("--priority-fee", type=uint64, default=0, metavar="MICROLAMPORTS",
                             help="extra price per unit of work")
        return sub

    command("new", "create your wallet")
    command("address", "show where to receive funds")
    command("assets", "show balances").add_argument("--all", action="store_true")
    command("keygen", "create a wallet key for offline use")
    send_cmd = command("send", "send SOL, a token or a Core asset", sends=True)
    send_cmd.add_argument("recipient", metavar="RECIPIENT")
    send_cmd.add_argument("amount", nargs="?", metavar="AMOUNT")
    kind = send_cmd.add_mutually_exclusive_group()
    kind.add_argument("--token", type=recipient_address, metavar="MINT")
    kind.add_argument("--asset", type=recipient_address, metavar="ASSET")
    send_cmd.add_argument("--collection", type=recipient_address, metavar="ADDRESS")
    send_cmd.add_argument("--raw", action="store_true", help="use lamports or token base units")

    recovery = command("reclaim", "return the deposit from an interrupted send", sends=True)
    recovery.add_argument("wallet", nargs="?", type=recipient_address, metavar="WALLET")
    recovery.add_argument("request", nargs="?", type=uint64, metavar="REQUEST")
    close = command("close-token", "return the deposit from an empty token account", sends=True)
    close.add_argument("token", type=recipient_address, metavar="MINT")

    sign_cmd = command("sign", "sign a specific SOL payment offline")
    plan = command("plan", "install or cancel an ordered payment plan", sends=True)
    plan.description = ("Without --request, installs or cancels the plan from this wallet on the network. "
                        "With --request, --expires and --sponsor, signs the plan offline and prints it "
                        "for that fee address to send.")
    for sub in (sign_cmd, plan):
        sub.add_argument("--request", "--nonce", type=uint64, required=sub is sign_cmd, metavar="NUMBER")
        sub.add_argument("--expires", "--expiry-slot", type=slot_number, required=sub is sign_cmd, metavar="SLOT")
        sub.add_argument("--sponsor", type=recipient_address, required=sub is sign_cmd, metavar="ADDRESS",
                         help="the fee address that signs the transaction carrying the request")
        for field in ("domain", "program", "vault"):
            sub.add_argument(f"--{field}", type=hex32, help=argparse.SUPPRESS)
    sign_cmd.add_argument("--recipient", required=True, type=recipient_address)
    sign_cmd.add_argument("--amount", required=True, type=positive_amount, metavar="LAMPORTS")
    choice = plan.add_mutually_exclusive_group(required=True)
    choice.add_argument("--pay", action="append", type=payment, metavar="RECIPIENT:LAMPORTS")
    choice.add_argument("--cancel", action="store_true")
    payment_cmd = command("claim", "send the next payment in an installed plan", sends=True)
    payment_cmd.add_argument("recipient", type=recipient_address)
    payment_cmd.add_argument("amount", type=positive_amount, metavar="LAMPORTS")
    payment_cmd.add_argument("--request", required=True, type=uint64, metavar="NUMBER")
    payment_cmd.add_argument("--next", required=True, type=hex32, metavar="CODE")
    payment_cmd.add_argument("--wallet", type=recipient_address, metavar="ADDRESS")
    return parser


def run(args, profile, key_path, fee_path):
    from localnet import _open, _vault_state, connect, fee_budget, read_account, read_fee_key, receipt_address, reclaim, stored_vault
    import localnet
    localnet.RECLAIM = command_text(args, "reclaim", fee_path)
    localnet.RECLAIM_NOTE = "." + rpc_note(args) if rpc_note(args) else ""
    if key_path is not None:
        localnet.PENDING_DIR = state_folder(key_path)
        localnet.PENDING_NETWORK = profile.name
    from assets import describe, list_tokens, over_limit_text

    network_label = {"local": "Local network for test SOL.", "devnet": "Devnet for test SOL."}.get(profile.name, "Mainnet.")
    if args.command == "plan" and args.request is None:
        if args.sponsor is not None:
            raise ValueError("Use --sponsor with --request to sign a plan offline.")
        if any(getattr(args, field) is not None for field in ("domain", "program", "vault")):
            raise ValueError("Use the selected network to install a plan.")
    if args.command in ("send", "reclaim", "close-token", "plan", "claim") and not (
            args.command == "plan" and args.request is not None):
        from network import program_check
        program_check(connect(profile), profile)
    if args.command in ("new", "address"):
        print(network_label + "\n", file=sys.stderr)
    if args.command == "new":
        return new(args, profile, key_path, fee_path)
    if args.command == "keygen":
        print(json.dumps({"public_key": create_key(key_path).hex()}))
        return
    explicit_reclaim = args.command == "reclaim" and args.wallet is not None
    explicit_claim = args.command == "claim" and args.wallet is not None
    address = key = pem = None
    if not (explicit_reclaim or explicit_claim):
        pem = read_key(key_path)
        key = public_key(pem)
        address = vault_address(key, profile.domain, profile.program)
    if args.command == "address":
        labelled = sys.stdout if sys.stdout.isatty() else sys.stderr
        if labelled is sys.stderr:
            print(address, flush=True)
        print(f"Wallet address, where you receive: {address}", file=labelled, flush=True)
        if os.path.exists(fee_path):
            print(file=labelled)
            print(f"Fee address, pays for your sends: {read_fee_key(fee_path).pubkey()}", file=labelled)
        return
    if args.command == "sign" or (args.command == "plan" and args.request is not None):
        return offline(args, pem, key, profile)
    rpc, program = _open(profile)
    payer = None if args.command == "assets" and not os.path.lexists(fee_path) else read_fee_key(fee_path)
    print(network_label + "\n", flush=True)
    if explicit_claim:
        wallet = stored_vault(rpc, program, solana_pubkey().from_bytes(args.wallet))
    else:
        wallet = None if explicit_reclaim else _vault_state(rpc, program, profile.domain, key, address)
    if args.command == "assets":
        balances = print_sol(rpc, wallet, payer and payer.pubkey())
        tokens, empty, over = list_tokens(rpc, wallet.address)
        if args.all or getattr(args, "verbose", False):
            tokens = sorted(tokens + empty, key=lambda t: (bytes(solana_pubkey().from_string(t['mint'])),
                                                          bytes(solana_pubkey().from_string(t['address']))))
        describe(rpc, tokens, listing=True)
        print()
        if over is not None:
            print(fit(over_limit_text(over)))
        for token in tokens:
            if not (args.all or token["amount"]):
                continue
            units = token_units(token) if token.get("unread") else (
                f"{token_units(token)} ({token['amount']:,} base units)")
            print(f"Token {token['mint']} has {units} "
                  f"in {token['address']}" + ("." if token["associated"] else
                                              ", a token account that send and close-token do not use."))
        if empty and not args.all:
            print(f"{len(empty)} empty token accounts. basalt assets --all lists them.")
        if over is not None or tokens or empty:
            print()
        if payer:
            print_fee_budget(fee_budget(rpc, payer.pubkey()))
        else:
            print(fit(f"No fee key at {fee_path}. If you had one, restore your copy before sending: "
                      "a deposit from an interrupted send can only be returned with the fee key that paid it."))
        listed = [{**{name: token[name] for name in ("address", "token_program", "mint", "associated", "amount",
                                                      "decimals")},
                   "ui_amount": display_amount(token["amount"], token["decimals"])} for token in tokens]
        return {"wallet": str(wallet.address), "tokens": listed, **balances}
    if args.command == "reclaim":
        if explicit_reclaim != (args.request is not None):
            raise ValueError("Give both the wallet address and request number, or omit both.")
        target = solana_pubkey().from_bytes(args.wallet) if explicit_reclaim else wallet.address
        last = args.request if explicit_reclaim else wallet.nonce
        first = last if explicit_reclaim else max(last - EARLIER, 0)

        def reclaim_at(number):
            return reclaim(rpc, program, payer, target, number,
                           lambda cost: approve(args, "Return the deposit from the interrupted send.", cost),
                           args.priority_fee)
        result = reclaim_at(last)
        for earlier in range(last - 1, first - 1, -1) if not result["refunded_lamports"] else ():
            account = read_account(rpc, receipt_address(payer, target, earlier, program)[1])
            if account and account[0] == str(program) and account[2]:
                result = reclaim_at(earlier)
                break
        if result["refunded_lamports"]:
            print(f"Confirmed {result['signature']}")
            print()
            print(f"Returned {'' if result['settled'] else 'about '}{result['refunded_lamports']:,} lamports "
                  f"to {payer.pubkey()}.")
        else:
            requests = f"request {last}" if first == last else f"requests {first}–{last}"
            print(fit(f"No deposit is waiting for {requests} of wallet {target} under fee key {payer.pubkey()}."))
        return result

    def sign(request):
        return sign_request(pem, key, request)

    if args.command == "send":
        return send(args, rpc, program, wallet, payer, sign)
    if args.command == "plan":
        return install_plan(args, rpc, program, wallet, payer, sign)
    if args.command == "claim":
        return claim(args, rpc, program, wallet, payer)
    return close_token(args, rpc, program, wallet, payer, sign)


def main(argv=None):
    parser = command_parser()
    args = parser.parse_args(argv)
    args.local = getattr(args, "local", False)
    verbose = getattr(args, "verbose", False)
    try:
        args.profile = choose_profile(args)
        key_path, fee_path = key_paths(args, args.profile)
        result = run(args, args.profile, key_path, fee_path)
        if verbose and result is not None:
            print(json.dumps(result))
    except (OSError, ValueError, argparse.ArgumentTypeError, LookupError, TypeError,
            ImportError, EOFError, KeyboardInterrupt) as error:
        text = str(error)
        if isinstance(error, FileNotFoundError):
            text = f"Could not open {error.filename}. Check the path or run ./basalt new."
        elif isinstance(error, (LookupError, TypeError)) or text.startswith("Solana RPC"):
            text = "Could not read the network response. Check the network and try again."
        elif isinstance(error, ImportError):
            text = SOLDERS_REQUIRED
        elif isinstance(error, (EOFError, KeyboardInterrupt)):
            text = "Stopped. Check the last send before trying again."
        print(f"Error. {text}", file=sys.stderr)
        if verbose:
            detail = getattr(error, "failure", error.__cause__ or error)
            print(f"Details {detail!r}", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
