# Authorization contract

Qallet is one Solana program. It holds the vaults and verifies
SLH-DSA-SHA2-128s signatures. A 7,856-byte signature crosses in the data of
three transactions and no account stores it: the program keeps a 93-byte
receipt of the verification in progress. A vault obeys one key: the 32-byte SLH-DSA public
key its address is derived from. Each request names a sponsor, an address
whose signature the transaction that acts on the request must carry. The
sponsor cannot move funds by itself.

## Accounts

| Account | Address | Data |
| --- | --- | --- |
| Vault | PDA of `quantu-keep-v1`, the 32-byte deployment domain and the 32-byte public key | 81 bytes: `QKEEPV01`, domain, key, nonce (u64), bump. 121 bytes once a payment plan was installed: plus head (32) and expiry (u64). |
| Receipt | `SHA-256(sponsor ∥ seed ∥ program id)`, the address `CreateAccountWithSeed` gives the sponsor for a 16-byte seed | 93 bytes: stage, key (32), binding (32), node (16), tree index (u64), leaf index (u32) |

Integers are unsigned 64-bit little-endian unless a layout gives another
width; the bump, the stage, the count of `execute`, each call entry and the
context length are one byte. On mainnet and devnet the client uses the genesis hash of the cluster
as the deployment domain. Local tests use a fixed test domain and program id. Each
cluster gets its own program id and its own domain, and a request is valid
only under the pair it was signed for. The program accepts any nonzero domain: a
vault under another domain has another address and obeys the same key.

SOL, tokens and NFTs are received without any Qallet instruction. An ordinary
System transfer funds the vault address before or after initialization. Token
accounts and Metaplex Core assets name the vault address as their owner. The
runtime refuses a transaction whose final balances leave a newly funded empty
address below the rent minimum of an empty account: the first deposit to an
empty vault address, and what a transaction pays an empty recipient, are at
least that minimum.

A vault and a receipt cannot stand in for each other. Their lengths differ, a
vault is re-derived from its stored bump on every use, and a receipt is written
only through the sponsor that signs the instruction.

## Instructions

The first data byte selects the instruction. Account counts are exact, except
for the two forms of `withdraw` and the further accounts of `execute`, and an
account appears once in the list.

| Op | Name | Accounts | Data |
| --- | --- | --- | --- |
| 0 | `initialize` | payer (signer, writable), vault (writable), System program | domain, key |
| 1 | `withdraw` | vault (writable), recipient (writable), receipt, sponsor (signer); or vault (writable), recipient (writable, signer), receipt, the recipient being the sponsor | amount, nonce, expiry |
| 2 | `authorize` | vault (writable), receipt, sponsor (signer) | nonce, expiry, head |
| 3 | `claim` | vault (writable), recipient (writable) | amount, nonce, next |
| 4 | `execute` | vault (writable), receipt, target program, sponsor (signer), 0 to 60 further accounts | nonce, expiry, count (0 to 61), one byte per call entry, call data |
| 5 | `begin` | sponsor (signer), receipt (writable) | seed (16 bytes), key, signature head (2,928 bytes), context length, context, message |
| 6 | `advance` | sponsor (signer), receipt (writable) | seed (16 bytes), one or more whole layers (704 bytes each) |
| 7 | `close` | sponsor (signer, writable), receipt (writable) | seed (0 to 32 bytes) |

`initialize` needs no signature from the wallet key, only a payer: the state it
writes is fixed by the domain and the key, and the bump it stores is the
canonical one. It refuses an all-zero key and takes any other 32 bytes as
given; the client derives the address from the key it holds.

## Signed messages

Every wallet signature is pure SLH-DSA-SHA2-128s (FIPS 205) over a SHA-256
digest, under the context string `Qallet/wallet/2`. A signature made under
another context, including the empty one, is refused by the wallet
instructions. A tool that holds the key signs under this context only after
decoding a complete wallet request, and once at key creation over 32 zero
bytes to test the key. `scope` is domain ∥ program id ∥ vault address ∥ key;
`sponsor` is the address of the sponsor account of the instruction that acts.

| Action | Digest input |
| --- | --- |
| Withdraw | `Qallet/withdraw/3` ∥ scope ∥ sponsor ∥ recipient ∥ amount ∥ nonce ∥ expiry |
| Plan | `Qallet/plan/3` ∥ scope ∥ sponsor ∥ nonce ∥ expiry ∥ head |
| Plan link | `Qallet/pay/2` ∥ scope ∥ recipient ∥ amount ∥ nonce ∥ expiry ∥ next |
| Execute | `Qallet/execute/3` ∥ scope ∥ sponsor ∥ nonce ∥ expiry ∥ target ∥ count ∥ (address ∥ flags) per call entry ∥ call data |

The nonce must equal the vault's nonce. The expiry is a slot, nonzero, valid
through that slot inclusive. A signed success advances the nonce by one in the
same instruction as its effect, so a settled request fails when replayed. A
request that passes every other check and lacks a matching receipt fails with
custom error 1. `initialize` carries no signed request. A payer that cannot
cover its top-up fails there with the System program's own custom error 1.

A request signed in the `/2` format matches no wallet digest: its receipt
verifies, and the acting instruction refuses it with custom error 1. A
transaction built with the `/2` account lists (no sponsor account) is refused
before the signature test, with `InvalidArgument` or `MissingRequiredSignature`.
A plan link keeps the `Qallet/pay/2` format, so an installed plan keeps its
claims. A deposit left in a receipt by a `/2` send is returned by `close`,
which the client's `reclaim` sends.

## Withdraw

The recipient receives exactly the signed amount. The vault keeps at least the
rent floor of its size (see [What the program relies on](#what-the-program-relies-on))
and at least one lamport. A withdrawal clears any
payment plan. `withdraw` and `claim` refuse a recipient account that is a
program, that is an account the runtime marks executable (`InvalidArgument`):
only that program's authority could move lamports paid to it, and the wallet
has no way to recall a payment. A program's data account is not executable and
passes this test; check that the intended recipient controls the address.

## Execute

`execute` makes one call to another program, with the vault as signer when the
signed call flags it. The signed preimage fixes the target, the resolved
addresses and requested flags in order, and the call data. Identifying that
request from an independently supplied digest and receipt uses the request-hash
and framing collision exclusions. The signed header includes the scope, sponsor
and target. The order of extra outer accounts, unnamed extra accounts, the
fee-payer role and the other transaction instructions lie outside the execute
preimage. When the signed call requests the vault as signer, the target receives
that signer privilege and may pass it to a permitted nested call. This one
instruction sends SPL Token and Token-2022 tokens (`TransferChecked`, or
`TransferCheckedWithFee` for a mint with a transfer fee), NFTs and Metaplex
Core assets (`TransferV1`), and closes token accounts. The shipped clients
build `TransferCheckedWithFee` for every Token-2022 mint, with a fee of zero
when the mint has no transfer fee, and `TransferChecked` for SPL Token.

A token transfer is signed for the recipient's token account address. In the
same transaction, before the transfer, the client's fee key runs the
associated token program's idempotent creation for that address: it checks
that the account belongs to the recipient's wallet and to the mint, and
reopens it from the fee address if its owner closed it in between. For a Core
asset the signed call names the fee address as the payer the Core program
asks for.

The count byte is 0 to 61, one per call entry. The list holds at most 60
further accounts, 59 in a transaction of 64 addresses unless the program
account is one of them. Each call entry holds an index into the instruction's account list in
bits 0 to 5, indexes 0 to 63 (0 is the vault, 1 the receipt, 2 the target, 3
the sponsor, 4 onward the further accounts), the writable flag in bit 6 and the signer flag in bit 7. The flags
hashed after each address are writable + 2 × signer. Two entries that name the
same account are identical. A further account that no call entry names is
not passed to the call; the four fixed accounts keep their roles whether an
entry names them or not. The target is not Qallet; the runtime refuses a call to an
account that is not a program.

The nonce advances and the plan clears before the call. After it, the vault
holds at least the lamports it held before. A failed call reverts the whole
instruction.

The signature authorizes that one call at the state it executes in. What the
target does with accounts it owns follows the target's rules: a token
delegate, a freeze authority or a Core plugin keeps the powers its program
gives it. Every signer of the transaction that a call entry flags as signer is
passed as signer to the call. An entry that names position 3 with the signer
bit passes the fee key's signature to the call: a fee key that presents calls
for others decodes them first.

## Ordered payments

The client builds a SHA-256 chain from the last payment to the first. Each link
commits to the scope, one recipient, one amount, its nonce, the plan's expiry
and the hash of its successor. The last successor is 32 zero bytes.
`authorize` stores the head under one signature. Each `claim` then needs no
signature from the wallet key: the link recomputed from its fields must equal
the stored head, which becomes the successor. The first claim
uses the authorization nonce plus one.

The first plan extends the vault from 81 to 121 bytes, and the balance must
cover the rent of 121 bytes. The vault stays at 121 bytes afterwards and keeps
each payout leaves it at least the rent floor of 121 bytes. A zero head
cancels. A new `authorize` at the current nonce replaces the plan. Every
payment of a plan can be claimed from the slot the plan is installed, and
consecutive payments may share a transaction up to its size, account and
compute limits. Each claim spends the request number, so a cancellation or
replacement signed before a claim lands is refused after it; the owner signs
it again at the current number. Claims stop at the signed expiry. A payment
to an empty address below the rent minimum of an empty account, or to a
program account (`InvalidArgument`), is refused, and the plan stands still
behind it until that address holds enough, or, for a program account, until
the plan is replaced, cleared or expires. A withdrawal or an `execute` also
clears the plan, and the client says so before it asks. A claim needs the
vault address, the link's recipient, amount, nonce and successor, and a fee
key; not the wallet key.

The program accepts a request through its expiry slot. The client reads the
slot before it signs and before each step it sends after a wait, and stops
once the slot has reached the expiry.

## Receipt

A signature is a head of 2,928 bytes (the randomizer and the FORS signature)
followed by seven hypertree layers of 704 bytes. `begin` reads the head for one
key, context and message and starts the receipt. `advance` climbs whole layers
in order. When the seventh layer is climbed, the top node must be the root in
the public key: the receipt is then verified. A step that fails writes nothing. The
context is at most 255 bytes and the message at most 256 bytes, and `begin`
refuses anything longer. An application with longer messages signs their
digest, as the wallet does.

| Bytes | Field |
| --- | --- |
| 0 | Stage: 0 blank, 1 to 7 while layers remain, 8 verified |
| 1 to 32 | Public key |
| 33 to 64 | Binding: SHA-256 of `0x00 ∥ context length ∥ context ∥ message` |
| 65 to 80 | Current node |
| 81 to 88, 89 to 92 | Tree index, leaf index (little-endian) |

The client makes a direct withdrawal in three transactions signed by the
sponsor alone: create the receipt and `begin`; `advance`; then `advance`,
`withdraw` and `close`. The program accepts any split into whole layers in
order; a transaction holds at most 4,096 bytes, so one `advance` carries at
most five layers (six take 4,241 bytes of instruction data).
Only the sponsor whose address derives the receipt can start it, advance it or
close it, and closing returns all its lamports to that sponsor. An account that
is not at the derived address is refused with `InvalidSeeds`, before its
length is looked at; at the derived address, a length other than 93 is
`InvalidAccountData` for `begin` and `advance`. `close` takes the
seed the account was created with, 0 to 32 bytes, and any account Qallet owns
at that address, except one of 81 or 121 bytes that starts with the wallet
magic.

`withdraw`, `authorize` and `execute` accept a receipt owned by Qallet, at
stage 8, for the vault's key, whose binding is that of the current request
under the wallet context. These three instructions refuse a sponsor account
that is not a signer of the instruction and compute the message with its
address: a request acts only with the signature of the sponsor it names. The
receipt may come from any fee key, and only the fee key that derives a receipt
can advance or close it; the transaction payer may be a third key. A sponsor
that is a program-derived address signs through its program, which decides
when its requests act. For a reachable receipt that accepts a key and binding,
the successful start and step bytes assemble a signature that verifies under
that key for a context and message producing the binding. It grants nothing
else. Under the linked verifier, a Qallet-owned 93-byte account on a reachable
ledger is zero-filled or its bytes come from successful receipt operations. An
accepting receipt has the latter history.

## Receipts for other programs

Another program accepts a signature by reading a receipt. It makes no call to
Qallet. It checks that the account is owned by the Qallet program id, is 93
bytes long, is at stage 8, and carries the expected key and the binding of its
own context and message. The context is its own string, never the wallet
context. Its message binds its program id, accounts, action, amount, nonce and
expiry, and it consumes its nonce itself. It reads the receipt in the
instruction that acts: a receipt is not consumed by being read, anyone may pass
it to that program, and its sponsor may restart or close it afterwards. See the
[integration guide](docs/INTEGRATION.md).

## Network trust

The shipped client uses its fee key as the sponsor and as the only signer of
each transaction, with a recent blockhash, and relays a request in three
transactions. It checks the genesis hash of the cluster. On mainnet it
compares the program bytes with the digest it was built with, once per
command before it asks: the bytes after the 45-byte header of the program
data account the program account points to, or the bytes after the first 48
bytes of the program account. On devnet and local networks it checks that an
account exists at the program address. Every account read refuses an account
the endpoint reports as executable, and a recipient that is a program account
is refused before signing. It takes balances, rent,
simulation results, the slot, the request number and the program bytes from
the RPC endpoint it is given. The endpoint decides the expiry and the request
number a signature carries, and whether a transaction is forwarded or
reported. It cannot make a signature usable by any key other than the fee key
the signature names: the program acts on a request only in a transaction that
key signs. The program has no upgrade authority on
either network: its bytes are final.

## What the program relies on

The program bytes rely on these for as long as they run: the slot, read as the
first 8 bytes of the Clock sysvar; the rent minimum, read from the Rent sysvar,
with a floor of 0 when the read fails or the minimum is refused or would
overflow, the runtime's own rent rule then deciding what an account must keep
(an exemption threshold other than 1 or 2 is applied in floating point and the
result truncated); the syscalls `sol_get_sysvar`,
`sol_sha256`, `sol_create_program_address`, `sol_try_find_program_address`,
`sol_invoke_signed_c`, `sol_memcpy_`, `sol_memset_` and `sol_panic_`; SBPF v3
under the upgradeable loader; 3,025 bytes of instruction data in one piece for
the `begin` of a wallet signature, through the transaction format or through a
calling program; and the System program's `Transfer`, `Allocate` and `Assign`
to open a wallet.

From the loader's input, the program uses the header byte of each account as a
borrow counter, the header's resize field, 40 of the 10,240 spare bytes after
a vault's data for its extension from 81 to 121 bytes, and writes the
length at `close`. The wallet model admits external assignment of zero-filled
data to Qallet. With the linked receipt layout, a reachable Qallet-owned 93-byte
account is blank or carries bytes produced by successful receipt operations.

## Verification scope

The decisions and arithmetic of `withdraw`, `authorize`, `claim` and `execute`,
the message encoders and the vault byte codec live in the dependency-free
crate [core](core/src/lib.rs). The verifier and the receipt live in the crate
[slh](slh/src/lib.rs), in safe Rust. Aeneas extracts these sources and the
program’s dispatcher and eight handlers into Lean. On every representable account
and instruction slice, the dispatcher agrees with the ledger model under its
supplied slot, callee oracle and normal borrow operations. Under ABI v1 with
copied account memory, the runtime bridge relates successful outer `initialize`,
both forms of `withdraw`, `authorize`, `claim`, `begin`, `advance` and `close` to
their exit ledgers on represented, index-coherent inputs satisfying each instruction's
account, source-read and event conditions. The compiled code
must produce the prescribed System calls and enrollment stores, payment stores,
authorization and receipt writes, or close refund and clearing stores for the
instruction it runs. For `execute`, the bridge proves child permissions for a
successful copied-memory call and identifies the ledger returned by dispatch given
the selected child, its oracle equation and a successful held-balance check.
Connecting the outer stores, every returned slot, loader read-back and frame pop
to that ledger for arbitrary call metadata remains open. On-chain correspondence
relies on the Solana SDK adapter, source-to-ELF compilation, the validator profile,
signer provenance and bank save rules.
[Wallet theorems](proofs/THEOREMS.md) · [Wallet assumptions](proofs/TRUST.md) ·
[Verifier theorems](slh/proofs/THEOREMS.md) · [Verifier assumptions](slh/proofs/TRUST.md) ·
[Runtime event contracts](proofs-runtime/TRUST.md)
