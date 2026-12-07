## How it works

```mermaid
flowchart TD
    A["Owner"] --> B["Qallet Wallet"]
    B --> C["SLH-DSA-SHA2-128s Signature"]
    C --> D["Qallet Solana Program"]
    D --> E{"Signature Valid?"}
    E -->|Yes| F["Transfer Funds"]
    E -->|No| G["Reject Transaction"]
    F --> H["Recipient"]
```
