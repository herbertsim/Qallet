"""Validated SPL token and Metaplex Core transfer instructions."""

import base64
import re
import struct

from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey

TOKEN = Pubkey.from_string('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DB')
TOKEN_2022 = Pubkey.from_string('TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb')
ASSOCIATED_TOKEN = Pubkey.from_string('ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL')
MPL_CORE = Pubkey.from_string('CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d')
SYSTEM = Pubkey.default()


def associated_address(owner, mint, token_program):
    if token_program not in (TOKEN, TOKEN_2022):
        raise ValueError('This token uses a token program basalt does not support.')
    return Pubkey.find_program_address(
        [bytes(owner), bytes(token_program), bytes(mint)], ASSOCIATED_TOKEN)[0]


def create_ata(sponsor, owner, mint, token_program):
    return Instruction(ASSOCIATED_TOKEN, b'\x02', [
        AccountMeta(sponsor, True, True),
        AccountMeta(associated_address(owner, mint, token_program), False, True),
        AccountMeta(owner, False, False), AccountMeta(mint, False, False),
        AccountMeta(SYSTEM, False, False), AccountMeta(token_program, False, False),
    ])


# Cached spl-token-2022 6.0.0 extension/mod.rs: (base account type, payload bytes).
# TokenMetadata is variable-length; it does not add recipient extensions.
_EXTENSIONS = {
    1: (1, 108), 2: (2, 8), 3: (1, 32), 4: (1, 65), 5: (2, 295),
    6: (1, 1), 7: (2, 0), 8: (2, 1), 9: (1, 0), 10: (1, 52),
    11: (2, 1), 12: (1, 32), 13: (2, 0), 14: (1, 64), 15: (2, 1),
    16: (1, 129), 17: (2, 64), 18: (1, 64), 19: (1, None),
    20: (1, 64), 21: (1, 80), 22: (1, 64), 23: (1, 72), 24: (1, 132),
}


def _layout(raw, program, base, account_type):
    if len(raw) < base:
        raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
    if program == TOKEN:
        if len(raw) != base:
            raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
        return {}
    if len(raw) == base:
        return {}
    if len(raw) == 355 or len(raw) < 166 or any(raw[base:165]) or raw[165] != account_type:
        raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
    pos = 166
    extensions = {}
    while pos < len(raw):
        if not any(raw[pos:]):
            break
        if len(raw) - pos < 4:
            raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
        kind, size = struct.unpack_from('<HH', raw, pos)
        pos += 4
        if kind == 0 or kind in extensions or pos + size > len(raw):
            raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
        spec = _EXTENSIONS.get(kind)
        if spec is None or spec[0] != account_type:
            raise ValueError(f"This token's accounts cannot be read by basalt. Choose another token.")
        if (spec[1] is not None and size != spec[1]) or (kind == 19 and size < 80):
            raise ValueError(f"This token's accounts cannot be read by basalt. Choose another token.")
        if kind == 14 and any(raw[pos + 32:pos + size]):
            raise ValueError('This token needs an extra approval to transfer. Choose another token.')
        extensions[kind] = raw[pos:pos + size]
        pos += size
    return extensions


def _token_account(account, program, mint, owner, amount=0, frozen=False):
    if account is None or account[0] != str(program):
        raise ValueError('No token account holds this token at that address. Check the mint with ./basalt assets.')
    raw = account[1]
    extensions = _layout(raw, program, 165, 2)
    if raw[:32] != bytes(mint) or raw[32:64] != bytes(owner):
        raise ValueError('This token account does not belong to the wallet.')
    if any(int.from_bytes(raw[offset:offset + 4], 'little') not in (0, 1)
           for offset in (72, 109, 129)):
        raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
    if raw[108] == 2 and not frozen:
        raise ValueError('This token account is frozen, so its token cannot be sent.')
    if raw[108] not in (1, 2):
        raise ValueError('This token account is not open.')
    if int.from_bytes(raw[64:72], 'little') < amount:
        raise ValueError('The wallet does not hold enough of this token.')
    return extensions


def mint_details(rpc, read_account, mint):
    account = read_account(rpc, mint)
    if account is None or account[0] not in (str(TOKEN), str(TOKEN_2022)):
        raise ValueError(f'{mint} is not a token mint.')
    program = Pubkey.from_string(account[0])
    raw = account[1]
    extensions = _layout(raw, program, 82, 1)
    if raw[45] != 1 or int.from_bytes(raw[:4], 'little') not in (0, 1) or int.from_bytes(raw[46:50], 'little') not in (0, 1):
        raise ValueError('This token mint is not open. Check the mint with ./basalt assets.')
    if ((16 in extensions) != (1 in extensions and 4 in extensions)
            or (24 in extensions and 4 not in extensions)):
        raise ValueError("This token's accounts cannot be read by basalt. Choose another token.")
    # ATA adds ImmutableOwner (7); required account extensions are deduplicated.
    # extension/mod.rs: get_required_init_account_extensions and
    # try_calculate_account_len; ATA processor.rs: get_account_len.
    required = {7} if program == TOKEN_2022 else set()
    if 1 in extensions:
        required.add(2)  # TransferFeeAmount
    if 9 in extensions:
        required.update((13, 7))  # NonTransferableAccount, ImmutableOwner
    if 14 in extensions:
        required.add(15)  # TransferHookAccount
    space = 166 + sum(4 + _EXTENSIONS[kind][1] for kind in required) if required else 165
    if space == 355:
        space += 2  # Avoid the multisig layout collision, as in Rust.
    return program, raw[44], space, extensions


def prepare_token(rpc, read_account, vault, sponsor, mint, recipient, amount, details):
    if type(amount) is not int or not 0 < amount < 2**64:
        raise ValueError('Enter a positive amount, such as 0.25.')
    program, decimals, _, mint_extensions = details
    if 10 in mint_extensions:
        raise ValueError('This token has a changing display amount. Choose a token with fixed units.')
    source = associated_address(vault, mint, program)
    destination = associated_address(recipient, mint, program)
    if source == destination:
        raise ValueError('Choose a different recipient address.')
    source_account = read_account(rpc, source)
    if source_account is None:
        _held_elsewhere(rpc, vault, mint, read_account)
    source_extensions = _token_account(source_account, program, mint, vault, amount)
    if 13 in source_extensions:
        raise ValueError('This token cannot be transferred.')
    if any(source_extensions.get(11, b'')):
        raise ValueError('This token account blocks transfers by the wallet program, so its token cannot be sent.')
    existing = read_account(rpc, destination)
    missing = existing is None or (existing[0] == str(SYSTEM) and existing[1] == b'')
    if missing and mint_extensions.get(6, b'\x01') != b'\x01':
        raise ValueError('This token opens locked accounts. Ask the recipient for an active account.')
    if not missing:
        destination_extensions = _token_account(existing, program, mint, recipient)
        if any(destination_extensions.get(8, b'')):
            raise ValueError('This recipient needs a memo with each transfer. Ask the recipient for another account.')
        if 5 in destination_extensions and not destination_extensions[5][262]:
            raise ValueError('This recipient accepts only confidential transfers of this token. Ask the recipient for another account.')
        if 13 in destination_extensions:
            raise ValueError('This recipient cannot accept a regular transfer of this token.')
    fee = 0
    data = struct.pack('<BQB', 12, amount, decimals)
    if 1 in mint_extensions:
        epoch = rpc('getEpochInfo', [{'commitment': 'confirmed'}])['epoch']
        if type(epoch) is not int or not 0 <= epoch < 2**64:
            raise ValueError('Could not read the token fee schedule. Try again.')
        fee_config = mint_extensions[1]
        newer_epoch, = struct.unpack_from('<Q', fee_config, 90)
        _, maximum, basis_points = struct.unpack_from('<QQH', fee_config, 90 if epoch >= newer_epoch else 72)
        if basis_points > 10_000:
            raise ValueError('This token has an invalid fee schedule.')
        fee = min(maximum, (amount * basis_points + 9999) // 10_000)
    if program == TOKEN_2022:
        data = struct.pack('<BBQBQ', 26, 1, amount, decimals, fee)
    transfer = Instruction(program, data, [
        AccountMeta(source, False, True), AccountMeta(mint, False, False),
        AccountMeta(destination, False, True), AccountMeta(vault, True, False),
    ])
    return create_ata(sponsor, recipient, mint, program), transfer, fee, missing


def _held_elsewhere(rpc, vault, mint, read_account):
    try:
        listing = rpc('getTokenAccountsByOwner', [str(vault), {'mint': str(mint)}, SLICE])
    except ValueError:
        account = read_account(rpc, mint)
        if account is None or account[0] not in (str(TOKEN), str(TOKEN_2022)):
            raise ValueError(f'{mint} is not a token mint.') from None
        raise
    for entry in _entries(listing):
        token = _parse_entry(entry, TOKEN, vault) or _parse_entry(entry, TOKEN_2022, vault)
        if token is None:
            raise ValueError('Could not read the network response. Check the network and try again.')
        program = Pubkey.from_string(token['token_program'])
        if token['mint'] == str(mint) and token['address'] != str(associated_address(vault, mint, program)):
            raise ValueError(f"This token is held in a token account that this command does not send from: {token['address']}.")
    raise ValueError('No token account holds this token at that address. Check the mint with ./basalt assets.')


def prepare_close(rpc, read_account, vault, mint):
    refusal = None
    for program in (TOKEN, TOKEN_2022):
        address = associated_address(vault, mint, program)
        account = read_account(rpc, address)
        if account is not None and account[0] == str(program):
            try:
                return _close_account(account, address, program, mint, vault)
            except ValueError as error:
                refusal = refusal or error
    if refusal:
        raise refusal
    _held_elsewhere(rpc, vault, mint, read_account)


def _close_account(account, address, program, mint, vault):
    extensions = _token_account(account, program, mint, vault, frozen=True)
    raw = account[1]
    native = int.from_bytes(raw[109:113], 'little') != 0
    if not native and int.from_bytes(raw[64:72], 'little') != 0:
        raise ValueError('This token account still holds tokens. Send them before closing it.')
    if int.from_bytes(raw[129:133], 'little') and raw[133:165] != bytes(vault):
        raise ValueError('Another address controls closing this token account, so the wallet cannot close it.')
    if any(extensions.get(2, b'')) or any(extensions.get(17, b'')):
        raise ValueError('This token account holds withheld token fees. Harvest them before closing it.')
    if 5 in extensions and any(extensions[5][33:225]):
        raise ValueError('This token account holds confidential balances. Empty them before closing it.')
    lamports = account[2]
    if type(lamports) is not int or not 0 <= lamports < 2**64:
        raise ValueError('Could not read the network response. Check the network and try again.')
    # Repeated vault metas use identical privileges for Basalt execute's ABI.
    return Instruction(program, b'\x09', [
        AccountMeta(address, False, True), AccountMeta(vault, True, True),
        AccountMeta(vault, True, True),
    ]), address, lamports, native


def prepare_core(rpc, read_account, vault, sponsor, asset, recipient, collection):
    account = read_account(rpc, asset)
    if account is None or account[0] != str(MPL_CORE):
        raise ValueError(f'{asset} is not a Metaplex Core asset.')
    raw = account[1]
    if len(raw) < 34 or raw[0] != 1 or raw[1:33] != bytes(vault):
        raise ValueError('This Core asset is not held by the wallet.')
    authority = raw[33]
    if authority not in (0, 1, 2):
        raise ValueError('This Core asset cannot be read by basalt.')
    pos = 34 + (32 if authority else 0)
    if len(raw) < pos:
        raise ValueError('This Core asset cannot be read by basalt.')
    expected = Pubkey.from_bytes(raw[34:66]) if authority == 2 else None
    if collection is None:
        collection = expected
    elif collection != expected:
        raise ValueError('This asset is not in that collection. Leave --collection out.')
    # Validate the variable-length base fields before accepting the asset type.
    for _ in range(2):
        if len(raw) < pos + 4:
            raise ValueError('This Core asset cannot be read by basalt.')
        size = int.from_bytes(raw[pos:pos + 4], 'little')
        pos += 4
        if len(raw) < pos + size:
            raise ValueError('This Core asset cannot be read by basalt.')
        try:
            raw[pos:pos + size].decode('utf-8')
        except UnicodeDecodeError as exc:
            raise ValueError('This Core asset cannot be read by basalt.') from exc
        pos += size
    if len(raw) <= pos or raw[pos] not in (0, 1) or len(raw) < pos + 1 + 8 * raw[pos]:
        raise ValueError('This Core asset cannot be read by basalt.')
    if collection is not None:
        group = read_account(rpc, collection)
        if group is None or group[0] != str(MPL_CORE) or not group[1] or group[1][0] != 5:
            raise ValueError('The collection of this Core asset cannot be read. Check --collection.')
    if recipient in (vault, sponsor, asset, SYSTEM, MPL_CORE) or sponsor in (vault, asset):
        raise ValueError('Choose a recipient other than the wallet and the fee address.')
    return Instruction(MPL_CORE, b'\x0e\x00', [
        AccountMeta(asset, False, True), AccountMeta(collection or MPL_CORE, False, False),
        AccountMeta(sponsor, True, True), AccountMeta(vault, True, False),
        AccountMeta(recipient, False, False), AccountMeta(SYSTEM, False, False),
        AccountMeta(MPL_CORE, False, False),
    ])


LISTING_LIMIT = 20_000
SLICE = {'encoding': 'base64', 'dataSlice': {'offset': 0, 'length': 72}, 'commitment': 'confirmed'}


def over_limit_text(count):
    return (f"This wallet has more token accounts than Basalt can list ({count}+). "
            "Send by mint address: ./basalt send RECIPIENT AMOUNT --token MINT.")


def _entries(response):
    if not isinstance(response, dict) or not isinstance(response.get('value'), list):
        raise ValueError('Could not read the network response. Check the network and try again.')
    return response['value']


def _parse_entry(entry, program, vault):
    try:
        address = str(Pubkey.from_string(entry['pubkey']))
        account = entry['account']
        encoded, encoding = account['data']
        raw = base64.b64decode(encoded, validate=True)
        if (encoding != 'base64' or account['owner'] != str(program) or account['executable'] is not False
                or len(raw) != 72 or raw[32:64] != bytes(vault)):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return dict(address=address, token_program=str(program), mint=str(Pubkey.from_bytes(raw[:32])),
                associated=False, amount=int.from_bytes(raw[64:72], 'little'), decimals=0, scaled=False)


def list_tokens(rpc, vault):
    """Gives (tokens with a balance, empty accounts, count past the limit or None), ordered by mint."""
    found = []
    seen = set()
    count = 0
    for program in (TOKEN, TOKEN_2022):
        entries = _entries(rpc('getTokenAccountsByOwner', [str(vault), {'programId': str(program)}, SLICE]))
        count += len(entries)
        if len(entries) > LISTING_LIMIT:
            return [], [], count
        for entry in entries:
            token = _parse_entry(entry, program, vault)
            if token is None or token['address'] in seen:
                raise ValueError('Could not read the network response. Check the network and try again.')
            seen.add(token['address'])
            token['associated'] = token['address'] == str(associated_address(vault, Pubkey.from_string(token['mint']), program))
            found.append(token)
    found.sort(key=lambda token: (bytes(Pubkey.from_string(token['mint'])), bytes(Pubkey.from_string(token['address']))))
    return [t for t in found if t['amount']], [t for t in found if not t['amount']], None


def _mint_kinds(raw):
    kinds, pos = [], 166
    while len(raw) > 82 and pos + 4 <= len(raw):
        kind, size = struct.unpack_from('<HH', raw, pos)
        pos += 4 + size
        if kind == 0 or pos > len(raw):
            break
        kinds.append(kind)
    return kinds


MINT_SLICE = 4096


def describe(rpc, tokens, listing=False):
    """Reads the mints of these tokens, at most 100 per call, and fills decimals and scaling.

    A read-only listing marks a token whose mint is missing or unreadable with `unread` instead of refusing."""
    mints = sorted({token['mint'] for token in tokens}, key=lambda mint: bytes(Pubkey.from_string(mint)))
    facts = {}
    for at in range(0, len(mints), 100):
        group = mints[at:at + 100]
        reply = rpc('getMultipleAccounts', [group, {'encoding': 'base64', 'commitment': 'confirmed',
                                                    'dataSlice': {'offset': 0, 'length': MINT_SLICE}}])
        values = reply.get('value') if isinstance(reply, dict) else None
        if not isinstance(values, list) or len(values) != len(group):
            raise ValueError('Could not read the network response. Check the network and try again.')
        for mint, value in zip(group, values):
            if listing and value is None:
                continue
            try:
                encoded, encoding = value['data']
                if encoding != 'base64' or value['executable'] is not False:
                    raise ValueError
                owner = Pubkey.from_string(value['owner'])
                raw = base64.b64decode(encoded, validate=True)
            except (KeyError, TypeError, ValueError) as exc:
                if listing:
                    continue
                raise ValueError('A token in this wallet has a mint basalt cannot read.') from exc
            if listing and (len(raw) < 82 or raw[45] != 1):
                continue
            if len(raw) < 82 or raw[45] != 1:
                raise ValueError('This token mint is not open. Check the mint with ./basalt assets.')
            kinds = _mint_kinds(raw)
            facts[mint] = (str(owner), raw[44], 10 in kinds or 25 in kinds)
    for token in tokens:
        if token['mint'] not in facts:
            token['unread'] = True
            continue
        owner, token['decimals'], token['scaled'] = facts[token['mint']]
        if owner != token['token_program'] and listing:
            token['unread'] = True
        elif owner != token['token_program']:
            raise ValueError('A token in this wallet has a mint basalt cannot read.')
