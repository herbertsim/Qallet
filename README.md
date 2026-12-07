

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/header-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/header-light.svg">
  <img alt="Qallet — Post-Quantum Solana Wallet" src="docs/header-dark.svg" width="100%">
</picture>

<div align="center">

[![Solana](https://img.shields.io/badge/Solana-Wallet-9945FF?style=for-the-badge&logo=solana&logoColor=white)](https://solana.com/)
[![Post-Quantum](https://img.shields.io/badge/Cryptography-Post--Quantum-00C2A8?style=for-the-badge)](https://csrc.nist.gov/pubs/fips/205/final)
[![FIPS 205](https://img.shields.io/badge/Standard-FIPS%20205-2563EB?style=for-the-badge)](https://csrc.nist.gov/pubs/fips/205/final)
[![Rust](https://img.shields.io/badge/Built%20with-Rust-orange?style=for-the-badge&logo=rust&logoColor=white)](https://www.rust-lang.org/)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue?style=for-the-badge)](LICENSE)

**A post-quantum wallet for Solana.**

Qallet brings SLH-DSA signature verification on-chain, enabling wallet authorization using a standardized hash-based post-quantum signature scheme.

[Overview](#overview) · [Architecture](#architecture) · [How It Works](#how-it-works) · [Installation](#installation) · [Performance](#performance) · [Security](#security-and-verification) · [Support Development](#support-development)

</div>

---

## Overview

Qallet is a post-quantum Solana wallet built around **SLH-DSA-SHA2-128s**, the stateless hash-based digital signature algorithm standardized in NIST FIPS 205.

Instead of relying on conventional elliptic-curve signatures for wallet authorization, Qallet uses a post-quantum signature scheme whose security is based on cryptographic hash functions.

The wallet combines:

- **SLH-DSA-SHA2-128s** for post-quantum transaction authorization.
- **On-chain signature verification** through a dedicated Solana program.
- **Multi-transaction signature delivery** to accommodate large post-quantum signatures.
- **Receipt-based verification state** maintained between transactions.
- **Replay protection** through request numbering and expiry checks.
- **SOL, SPL Token, Token-2022, and Metaplex Core asset support.**
- A Rust command-line wallet and Python integration client.

Qallet is designed to make post-quantum authorization usable within Solana's transaction model without requiring the entire signature to fit into one transaction.

## Architecture

<div align="center">
  <img src="docs/wallet.png" alt="Qallet wallet interface" width="800">
</div>

### Cryptographic foundation

| Component | Implementation |
|---|---|
| Signature scheme | SLH-DSA-SHA2-128s |
| Standard | NIST FIPS 205 |
| Security category | Category 1 |
| Signature verification | On-chain Solana program |
| Conventional signatures | Ed25519 for fee-related and Solana consensus operations |
| Implementation language | Rust |
| Wallet interface | CLI |

The wallet's authorization mechanism is separate from the conventional signature mechanisms used by the underlying Solana network.

---

## How It Works

Qallet separates signature generation from on-chain verification. The wallet creates a post-quantum signature locally, then submits the signature and payment information through a sequence of Solana transactions.

The program maintains a small verification receipt between transactions, allowing the complete signature to be processed without requiring it to fit into a single transaction.

### Transaction and verification flow

```mermaid
sequenceDiagram
    autonumber
    actor Owner
    participant CLI as Qallet CLI
    participant Program as Qallet Solana Program
    participant Recipient

    Owner->>CLI: send RECIPIENT AMOUNT

    Note over CLI: Generate SLH-DSA-SHA2-128s signature locally

    Note over CLI: Signature binds fee key, recipient, amount, request number and expiry

    CLI->>Program: Transaction 1 — Signature head
    Note over Program: Open 93-byte verification receipt

    CLI->>Program: Transaction 2 — Five signature layers
    Note over Program: Continue verification state

    CLI->>Program: Transaction 3 — Final two layers + payment
    Note over Program: Complete signature verification

    Program->>Program: Verify root against wallet public key
    Program->>Program: Check request number and expiry

    alt Signature valid and request authorized
        Program->>Recipient: Transfer exact signed amount
        Program-->>CLI: Return receipt deposit to fee key
    else Verification fails
        Program-->>CLI: Reject transaction
    end
```

### Signature processing

A complete SLH-DSA-SHA2-128s signature is approximately **7,856 bytes**.

Qallet delivers it over three transactions:

1. **Signature initialization** — the first transaction submits the signature head and opens a 93-byte receipt.
2. **Signature continuation** — the second transaction submits five signature layers.
3. **Final verification and payment** — the third transaction submits the final two layers and executes the payment after verification.

The program retains the verification state between transactions using the receipt.

The final transaction checks that:

- The reconstructed signature root matches the wallet's public key.
- The request number is current.
- The request has not expired.
- The payment matches the signed recipient and amount.

The request number advances in the same instruction as the payment. The fee key is bound by the wallet signature.

This prevents a valid authorization from being reused for a different payment or replayed as a new request.

For the full protocol specification, see [`DESIGN.md`](DESIGN.md).

---

## Installation

### macOS / Linux

```bash
curl -fsSL https://raw.githubusercontent.com/herbertsim/Qallet/main/scripts/install.sh | sh
```

### Windows PowerShell

```powershell
irm https://raw.githubusercontent.com/herbertsim/Qallet/main/scripts/install.ps1 | iex
```

### Build from source

Requirements:

- Rust toolchain
- Cargo
- OpenSSL 3.5 or later for the Python client

```bash
git clone https://github.com/herbertsim/Qallet.git
cd Qallet
cd cli
cargo build --release --locked -p qallet
```

---

## Getting Started

Launch Qallet:

```bash
qallet
```

On first launch, Qallet creates a wallet and fee key in:

```text
~/.qallet/
```

The wallet can then receive SOL through an ordinary Solana transfer.

### Wallet files

```text
~/.qallet/
├── wallets/
│   └── wallet-1.pem
└── fees.json
```

### Import an existing wallet

```bash
qallet import FOLDER
```

### View your address

```bash
qallet address
```

### View wallet assets

```bash
qallet assets
```

---

## Usage

### Send SOL

```bash
qallet send 0.5 SOL RECIPIENT
```

### Send an SPL token

```bash
qallet send RECIPIENT 2.5 --token MINT
```

### Send a Metaplex Core asset

```bash
qallet send RECIPIENT --asset ASSET
```

### Manage transaction fees

```bash
qallet send fees 0.01
```

### Use Solana Devnet

```bash
qallet --network devnet assets
```

### Additional commands

| Command | Description |
|---|---|
| `qallet` | Open the wallet interface |
| `qallet address` | Display wallet address |
| `qallet assets` | List wallet assets |
| `qallet send` | Send an authorized transfer |
| `qallet plan` | Create a payment plan |
| `qallet claim` | Claim a planned payment |
| `qallet reclaim` | Reclaim eligible funds |
| `qallet close-token` | Close a token account |
| `qallet sign` | Sign a message |

For the complete command reference, consult the CLI documentation.

---

## Supported Assets

| Asset type | Support |
|---|---|
| SOL | Supported |
| SPL Token | Supported |
| Token-2022 | Supported |
| Metaplex Core assets | Supported |
| Programmable NFTs | Not implemented |
| Compressed NFTs | Not implemented |
| Active transfer hooks | Not implemented |

For SPL token transfers, the recipient must have the appropriate associated token account.

When using `spl-token transfer`, add:

```bash
--allow-non-system-account-recipient
```

Delegates, freeze authorities, and Metaplex Core plugins may retain their respective asset-control powers. Qallet does not remove those underlying permissions.

---

## Network Configuration

Qallet supports Solana Mainnet and Devnet.

| Network | RPC endpoint |
|---|---|
| Mainnet | `https://api.mainnet.solana.com` |
| Devnet | `https://api.devnet.solana.com` |

### Custom RPC

```bash
qallet --rpc https://YOUR_RPC_ENDPOINT assets
```

Or configure:

```bash
export QALLET_RPC=https://YOUR_RPC_ENDPOINT
```

Qallet checks the network genesis hash and validates the expected Mainnet program bytes.

The default RPC configuration is designed around approximately 40 requests per 10 seconds, with 10 token listings.

---

## On-Chain Programs

| Property | Mainnet | Devnet |
|---|---|---|
| Program address | `BASALLukwuXwv7d2iNsg1DeC6wmooo5GuoUfLzuRdQrz` | `ARX4VqgT14JSTQjYJpdYudbknxWKteAUXBUamUUvvr9u` |
| ELF SHA-256 | `9dc0552dfb41222ea37b3099f5aef7e264db2657b33ee0992d120b682969caf6` | `9dc0552dfb41222ea37b3099f5aef7e264db2657b33ee0992d120b682969caf6` |
| Program size | 36,144 bytes | 36,144 bytes |
| Upgrade authority | Removed | Removed |

The Mainnet and Devnet deployments use the same reported program binary hash.

---

## Performance

Qallet's transaction flow is designed around the computational and transaction-size requirements of post-quantum signature verification.

### Transaction benchmarks

| Operation | Compute units | Transactions | Fee |
|---|---:|---:|---:|
| SOL transfer | 345,284 CU | 3 | 15,000 lamports |
| SOL transfer (later measurement) | 347,859 CU | 3 | 15,000 lamports |
| SPL Token transfer | 367,496 CU | 3 | 15,000 lamports |
| Token-2022 transfer | 373,615 CU | 3 | 15,000 lamports |
| Metaplex Core transfer | 351,275 CU | 3 | 15,000 lamports |
| Planned payment | 2,547 CU | 1 | 5,000 lamports |

### Devnet measurements

| Metric | Result |
|---|---:|
| SOL transfer compute range | 334,273–357,095 CU |
| Median observed time | 1.7 seconds |
| Mainnet receipt deposit | 1,122,680 lamports |
| Devnet receipt deposit | 569,075 lamports |

The receipt deposit is returned to the fee key after successful completion.

### Verification overhead

A separate Qallet signature receipt verification read by another program was measured at **203 compute units**.

Integration documentation and examples are available in:

- [`docs/INTEGRATION.md`](docs/INTEGRATION.md)
- [`examples/session`](examples/session)

---

## Security and Verification

Qallet includes cryptographic, program-level, and formal verification work.

### Cryptographic verification

The FIPS 205 SLH-DSA-SHA2-128s verifier is tested against a shared hash-function implementation.

Verification coverage includes:

- Whole-signature verification.
- Every admitted grouping of seven signature layers.
- Rejection of contexts larger than 255 bytes.
- Rejection of messages larger than 256 bytes.

Technical documentation:

- [`slh/proofs/THEOREMS.md`](slh/proofs/THEOREMS.md)
- [`slh/proofs/TRUST.md`](slh/proofs/TRUST.md)

### Wallet and receipt model

The wallet model covers reachable ledger states, receipt handling, and signature authorization logic.

See:

- [`proofs/THEOREMS.md`](proofs/THEOREMS.md)
- [`proofs/TRUST.md`](proofs/TRUST.md)

### Lean verification

The formal verification work includes Lean kernel checking.

The documented axioms are:

- `propext`
- `Classical.choice`
- `Quot.sound`

See [`proofs/CHECKING.md`](proofs/CHECKING.md).

### Test coverage

Reported validation includes:

| Test area | Coverage |
|---|---:|
| LiteSVM program cases | 724 |
| Local validator transactions | 240 |
| C differential verdicts | 200,000 |
| OpenSSL signature testing | Included |

The C differential tests are available at:

[`pqs/tests/differential.py`](pqs/tests/differential.py)

### Network activity

Reported Mainnet activity:

- 996 requests.
- Zero refused requests.

Supporting records:

- [`demo/mainnet.json`](demo/mainnet.json)
- [`demo/devnet.json`](demo/devnet.json)
- [`demo/devnet-paths.json`](demo/devnet-paths.json)

---

## Python Client

Qallet includes a Python client for integrations and automation.

### Requirements

- Python 3.12
- OpenSSL 3.5 or later
- OpenSSL support for `SLH-DSA-SHA2-128s`

The Python client is located in:

```text
client/
```

The client can be used to integrate Qallet signing and wallet functionality into external applications.

---

## Repository Structure

```text
Qallet/
│
├── cli/
│   └── Rust command-line wallet
│
├── client/
│   └── Python client
│
├── slh/
│   └── SLH-DSA implementation and proofs
│
├── proofs/
│   └── Formal verification and trust documentation
│
├── pqs/
│   └── Differential testing
│
├── scripts/
│   ├── install.sh
│   └── install.ps1
│
├── docs/
│   ├── header-dark.svg
│   ├── header-light.svg
│   ├── wallet.png
│   └── INTEGRATION.md
│
├── examples/
│   └── session/
│
├── demo/
│   ├── mainnet.json
│   ├── devnet.json
│   └── devnet-paths.json
│
├── DESIGN.md
└── README.md
```

---

## Limitations and Scope

Qallet's post-quantum authorization protects the wallet's transaction authorization path. It does not change the cryptographic signature scheme used by Solana consensus or other network-level components.

The current implementation has the following scope:

- SLH-DSA-SHA2-128s is used for wallet authorization.
- Ed25519 remains in use for fee-related and Solana consensus operations.
- Programmable NFTs and compressed NFTs are not implemented.
- Active transfer hooks are not implemented.
- Existing token delegates, freeze authorities, and Core plugins retain their respective powers.

Qallet should therefore be understood as a post-quantum wallet authorization system operating on Solana, not as a replacement for Solana's entire cryptographic infrastructure.

---

## Documentation

| Resource | Description |
|---|---|
| [`DESIGN.md`](DESIGN.md) | Protocol and architecture |
| [`docs/INTEGRATION.md`](docs/INTEGRATION.md) | External program integration |
| [`slh/proofs/THEOREMS.md`](slh/proofs/THEOREMS.md) | Cryptographic theorems |
| [`slh/proofs/TRUST.md`](slh/proofs/TRUST.md) | Cryptographic trust assumptions |
| [`proofs/THEOREMS.md`](proofs/THEOREMS.md) | Wallet model theorems |
| [`proofs/TRUST.md`](proofs/TRUST.md) | Wallet trust model |
| [`proofs/CHECKING.md`](proofs/CHECKING.md) | Lean verification |
| [`examples/session`](examples/session) | Integration example |

---

## License

Qallet is released under the **Apache License 2.0**.

See [`LICENSE`](LICENSE).

---

## Support Development

Qallet is an independent open-source project. Contributions and support help fund continued development, testing, cryptographic research, and maintenance.

### Solana Donation Wallet

<div align="center">

**Support Qallet**

```text
Fk6CQ1kMJouUEK9iUPXtNzEeKRJ1vfhHrG5AuLxp1rn2
```

</div>

---

<div align="center">

**QALLET**

*Post-quantum authorization for Solana.*

[GitHub Repository](https://github.com/herbertsim/Qallet)

</div>

