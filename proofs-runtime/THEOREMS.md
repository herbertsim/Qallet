# Runtime bridge theorems

For close, withdrawal, claim, initialization, authorization, receipt begin and receipt advance, the input ledger represents the account table after the runtime writes the current instruction index. The write preserves every account outside the Instructions sysvar. Under each instruction's role, source and SDK event conditions, successful ABI-v1 execution with copied account memory agrees with the wallet result after pop. Initialization follows the conditional funding transfer, signed allocation and assignment, enrollment writes and loader return.

## General results

### Representation

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.runtime_bytes` | Runtime bytes survive an extracted-byte round trip. |
| `Qallet.RuntimeBridge.shell_bytes` | Extracted bytes survive a runtime-byte round trip. |
| `Qallet.RuntimeBridge.pubkey_address` | Decoding and re-encoding a runtime address preserves all 32 bytes. |
| `Qallet.RuntimeBridge.address_pubkey` | Encoding and decoding an extracted address preserves it. |
| `Qallet.RuntimeBridge.system_pubkey` | The Shell System address encodes to the runtime System program ID. |
| `Qallet.RuntimeBridge.linked_hash` | The extracted verifier and Solanalib SHA-256 use the same function on the same bytes. |
| `Qallet.RuntimeBridge.find_pda_canonical` | A successful runtime PDA search returns a derivable address and the greatest working bump. The search tries 255 down to 1. |
| `Qallet.RuntimeBridge.word64_val` | A runtime natural number below 2⁶⁴ retains its value in a Shell u64. |
| `Qallet.RuntimeBridge.world_canonical` | The world built from the runtime satisfies the public Shell canonical-PDA condition. |
| `Qallet.RuntimeBridge.rent_clock` | For unique keys and a non-System program in a coherent world, length at most 10,485,760, rate at most 879,598,564,933 at threshold two, and u64 rent and slot outputs give the exact profile reserve and slot. The result also identifies both cache prefixes and the eight-byte Clock reply. |
| `Qallet.RuntimeBridge.shell_cell_rep` | A well-formed runtime account yields the same owner, lamports, logical bytes and executable bit in the Shell. |
| `Qallet.RuntimeBridge.represented_entry` | A bounded account table with distinct keys and matching lengths has a represented Shell ledger. |
| `Qallet.RuntimeBridge.frame_refs` | Re-encoding all in-range invocation references preserves indices, order, signer and writable bits. |
| `Qallet.RuntimeBridge.frame_nodup` | The Shell duplicate predicate is equivalent to distinct runtime transaction indices in the frame. |
| `Qallet.RuntimeBridge.represented_invocation` | One transaction and frame supply the represented cells, executing program key, ordered references and instruction bytes. |

### CloseBuffer

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.close_layout` | Two distinct close accounts produce a full sponsor record followed by a full receipt record. |
| `Qallet.RuntimeBridge.sponsor_offset` | The sponsor record starts at byte 8. |
| `Qallet.RuntimeBridge.receipt_offset` | The receipt starts after the sponsor record, including reserved backing and padding. |
| `Qallet.RuntimeBridge.close_buffer_store_region` | The source-ordered stores credit the sponsor, write the original-length resize counter and zero the target header. |
| `Qallet.RuntimeBridge.close_marker_pair` | Two successful copied-memory stores of 254 then 255 at a free marker expose 254 while held and restore the whole invocation state on release. |
| `Qallet.RuntimeBridge.close_buffer_slice_unchanged` | Every slice disjoint from the balance, original-length resize-counter and zero-header writes retains its serialized bytes. |
| `Qallet.RuntimeBridge.close_buffer_receipt_backing` | Close preserves the original target data in its serialized backing region. |
| `Qallet.RuntimeBridge.close_buffer_zero_header` | The final close buffer has 48 zeros across target owner, balance and length. |
| `Qallet.RuntimeBridge.close_buffer_receipt_vals` | Loader read-back sees a System-owned receipt, zero lamports and zero logical bytes. |
| `Qallet.RuntimeBridge.close_buffer_sponsor_vals` | Loader read-back sees the credited sponsor with its original owner, length and bytes. |
| `Qallet.RuntimeBridge.receipt_entry_padding` | The fresh receipt record has a zero four-byte resize counter. |
| `Qallet.RuntimeBridge.close_buffer_resize_counter` | The shrink counter encodes minus the original length modulo 2^32. |
| `Qallet.RuntimeBridge.close_buffer_receipt_tail` | Close preserves target bytes from the data offset onward, including reserved backing. |
| `Qallet.RuntimeBridge.close_buffer_sponsor_nonzero` | A positive refund produces a nonzero sponsor balance in the loader buffer. |

### CloseEntry

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.CloseReads.separate` | Accepted close inputs with seed bytes distinguish sponsor and target indices. |
| `Qallet.RuntimeBridge.close_dispatch` | Close accepts a seed of 0–32 bytes when ownership, derivation, signer, writable, wallet-protection and refund checks succeed. |

### Execution

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.trace_readback` | A successful runtime invocation containing account stores, loads and SHA-256 reads ends with loader read-back of exactly its ordered stores. |
| `Qallet.RuntimeBridge.readback_account` | A successful ABI-v1/L per-account read-back applies lamports, data and owner in order, accounts for the balance delta, and marks a reassigned account as touched. |
| `Qallet.RuntimeBridge.Represents.of_accounts` | Unchanged transaction keys and accounts preserve the represented ledger across metadata updates. |
| `Qallet.RuntimeBridge.close_guard_release` | An initial account lease is free. Releasing the last shared or exclusive lease preserves the cell and restores its free lease. |
| `Qallet.RuntimeBridge.instruction_body` | A successful instruction has an admitted frame, successful program execution and accepted pop. |
| `Qallet.RuntimeBridge.instructionEntry_of_write` | The account table projected for an instruction is the state returned by a successful Instructions-sysvar index write. |
| `Qallet.RuntimeBridge.push_instructionEntry` | Pushing a frame from the projected entry gives the same result as pushing it from the raw table. |
| `Qallet.RuntimeBridge.instruction_entry` | A successful instruction supplies the actual index write and the same successful execution from its result. |
| `Qallet.RuntimeBridge.instruction_entry_ordinary` | Every complete account outside the Instructions sysvar is identical before and after the administrative write. |
| `Qallet.RuntimeBridge.sbf_run` | Successful execution of the selected SBF code supplies an emitted run and a successful runtime invocation. |

### Commit

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.commit_at` | A unique message key keeps its old bank record when unsaved. A save removes a zero-balance account and stores the whole positive-balance record. |
| `Qallet.RuntimeBridge.refusal_keeps_account` | On any failed bank processing path, a key distinct from the fee payer and any validated durable nonce keeps its entire pretransaction record. |

### Close

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.close_readback` | Accepted ABI-v1 copied-memory close read-back represents the exact refund ledger, conserves loaded lamports and touches the closed target under the bounded-seed and wallet-exclusion checks. |
| `Qallet.RuntimeBridge.close_invocation` | Under the checked close inputs and either ordered schedule, successful runtime invocation gives Shell dispatch, the same refund ledger, conservation and a touched receipt. |
| `Qallet.RuntimeBridge.close_trace_buffer` | Each accepted store schedule produces exactly the ordered close buffer and preserves the other invocation fields. The sponsor and receipt field, backing and marker results apply to both schedules. |
| `Qallet.RuntimeBridge.close_trace_readback` | With actual load and hash replies, either successful trace reads back the ordered close buffer. |
| `Qallet.RuntimeBridge.close_invocation_of_stores` | Given the close reads, representation, matching program and hash, size bound, copied memory and successful execution, the three account stores are one sufficient store schedule. |
| `Qallet.RuntimeBridge.close_proc_instruction` | For a close satisfying its source and trace contract, the ledger at the index write dispatches to the post-pop ledger. Total loaded lamports equal the raw pre-push total, and the receipt is touched. |
| `Qallet.RuntimeBridge.close_proc_instruction_of_coherent` | On a coherent pre-push table the close theorem takes the represented raw ledger directly. |
| `Qallet.RuntimeBridge.close_guard_byte` | The serialized close target carries the free SDK marker at entry and after the close writes. |
| `Qallet.RuntimeBridge.close_removed` | A final zero-lamport, touched, save-eligible receipt is absent after the runtime commit fold. |
| `Qallet.RuntimeBridge.close_transaction` | A successful transaction ending in the represented close ledger removes the touched, zero-balance, save-eligible target from the bank at its unique key. |

### PaymentEntry

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.withdraw_complete` | Explicit acting sponsor signature and sponsor-bound signed message are part of the certificate. |
| `Qallet.RuntimeBridge.claim_complete` | The successful parse, load, claim-message hash, core decision and encoder observations imply the public permissionless claim certificate. |
| `Qallet.RuntimeBridge.withdraw_dispatch` | Four-role sponsored withdrawal dispatch, with instruction-wide distinctness. |
| `Qallet.RuntimeBridge.claim_dispatch` | Two distinct claim references and the exact opcode and fields select the public payment ledger. |
| `Qallet.RuntimeBridge.raw_withdraw_entry` | Raw frame has four distinct roles [vault, recipient, receipt, sponsor]. |
| `Qallet.RuntimeBridge.raw_claim_entry` | A well-formed runtime table and two-role permissionless claim frame project to the same entry ledger and public Shell dispatch at the bank slot. |

### PaymentBuffer

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.PaymentBuffer.stores_length` | Successful copied-memory stores preserve the length of the serialized buffer. |
| `Qallet.RuntimeBridge.PaymentBuffer.stores_slice` | A slice disjoint from every actual store retains its entry bytes. |
| `Qallet.RuntimeBridge.PaymentBuffer.entry_slice` | A field of a serialized full account record reads the corresponding bytes of that actual record. |
| `Qallet.RuntimeBridge.PaymentBuffer.payment_balances` | The two ordered balance stores leave the exact little-endian vault and recipient balances in the caller buffer. |
| `Qallet.RuntimeBridge.PaymentBuffer.vault_vals` | The loader sees the encoded vault data, new balance and original owner and length after the source stores. |
| `Qallet.RuntimeBridge.PaymentBuffer.recipient_vals` | The loader sees the recipient credit and its original owner, length and data. |
| `Qallet.RuntimeBridge.PaymentBuffer.unchanged_vals` | A later payment record whose fields are disjoint from the prefix stores retains its entry values. |
| `Qallet.RuntimeBridge.PaymentBuffer.layout_two` | Two distinct claim references occupy two full loader slots. |
| `Qallet.RuntimeBridge.PaymentBuffer.records_two` | The two distinct claim records serialize the actual vault and recipient accounts. |
| `Qallet.RuntimeBridge.PaymentBuffer.layout_three` | Three distinct withdrawal references occupy three full loader slots. |
| `Qallet.RuntimeBridge.PaymentBuffer.records_three` | The withdrawal records serialize the actual vault, recipient and receipt in order. |
| `Qallet.RuntimeBridge.PaymentBuffer.payment_records` | For a vault, recipient and optional receipt with pairwise-distinct indices, the copied ABI-v1 layout, width bounds and ordered store conditions give both paid slots and the expected owner, lamports, logical length and data for every account slot. The optional receipt retains all four values. |

### PaymentTrace

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.payment_query_state` | A successful payment hash, PDA, sysvar or modelled copy query preserves the invocation state. |
| `Qallet.RuntimeBridge.payment_trace_readback` | Solanalib checks every observed load, query and store and synchronizes the buffer left by those stores. |
| `Qallet.RuntimeBridge.payment_stores_state` | Copied-memory stores preserve the transaction state until loader synchronization. |

### PaymentReadBack

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.readback_permissions` | A successful full record read-back implies the actual runtime permissions and size bounds. A debit or data change requires a writable account owned by the executing program. |
| `Qallet.RuntimeBridge.readback_slot` | Successful read-back applies each nonduplicate buffer slot once and implies its permissions on the original account. |

### PaymentBank

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.withdraw_exit_rent` | A successful sponsored withdrawal leaves the represented vault positive and covering its program-computed floor. |
| `Qallet.RuntimeBridge.claim_exit_rent` | Covers positive vault balance and the program-computed effective floor, without unconditional profile-rent equality. |
| `Qallet.RuntimeBridge.committed_vault_present` | From a funded, owned, decodable vault and a represented committed trace with aligned unique keys, a positive prior bank record or a save gives a committed record with positive lamports. Saving writes the whole final runtime account. |
| `Qallet.RuntimeBridge.committed_vault_record` | For a funded decodable vault on a represented committed trace and aligned unique keys, the runtime balance is positive. The bank contains the final record if saved and otherwise retains the prior lookup. |
| `Qallet.RuntimeBridge.committed_vault_present_of_present` | Any prior record or a save gives an occupied committed lookup for a funded represented vault. An unsaved prior record can hold zero lamports. |
| `Qallet.RuntimeBridge.enrolled_vault_committed` | With the mainnet rent equality and aligned unique keys, the enrolled runtime vault and the committed bank record both have positive lamports if the prior record was positive or the account is saved. |
| `Qallet.RuntimeBridge.enrolled_vault_committed_of_present` | With the mainnet rent equality, any prior record or a save gives bank presence for the represented enrollment. |
| `Qallet.RuntimeBridge.enrollment_bank_presence` | Under any rent schedule and at each represented committed prefix with aligned unique keys, enrollment gives positive runtime lamports. A positive prior bank record or a save gives a positive committed record. An unsaved key retains its prior record. |
| `Qallet.RuntimeBridge.enrollment_bank_presence_of_present` | Under any rent schedule, any prior record or a save gives bank presence for the represented enrollment. |

### Payments

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.payment_invocation` | A successful claim or withdrawal in either account shape yields the represented payment ledger and a positive vault covering the effective floor. |
| `Qallet.RuntimeBridge.payment_proc_instruction` | With the ledger at the index write and the payment trace contract, a successful claim or either withdrawal shape dispatches to the represented post-pop ledger. The vault stays positive and covers its effective floor. |
| `Qallet.RuntimeBridge.payment_proc_instruction_of_coherent` | On a coherent pre-push table the payment theorem takes the represented raw ledger directly. |

### InitCpi

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.InitCpi.signer_iff` | Runtime signer derivation on the four vault seeds returns exactly this signer if and only if the stored-bump PDA operation returns this address. |
| `Qallet.RuntimeBridge.InitCpi.canonical_signer` | Successful canonical search supplies the vault signer computed by invoke_signed. |
| `Qallet.RuntimeBridge.InitCpi.prepare_vault` | The runtime builds the single writable signer slot at the vault index using the supplied vault PDA signer and the actual caller privileges. |
| `Qallet.RuntimeBridge.InitCpi.unsigned_vault_refused` | The same signer request from a nonsigning outer vault with no derived signer fails with PrivilegeEscalation. |
| `Qallet.RuntimeBridge.InitCpi.prepare_transfer` | The top-up frame carries the signing payer first and the writable nonsigning vault second, with no PDA signer. |
| `Qallet.RuntimeBridge.InitCpi.transfer_data` | The System decoder reads the exact bounded top-up from the 12 emitted bytes. |
| `Qallet.RuntimeBridge.InitCpi.allocate_data` | The System decoder reads Allocate with a space of 81 bytes. |
| `Qallet.RuntimeBridge.InitCpi.assign_data` | The System decoder reads Assign with all 32 bytes of the program owner. |
| `Qallet.RuntimeBridge.InitCpi.prepared_frame` | Successful CPI preparation retains the actual derived signer list, privilege-checked frame and translated account-info list. |
| `Qallet.RuntimeBridge.InitCpi.cpi_execution` | An actual successful CPI synchronizes into the callee, runs the inner instruction, copies back its result and resumes the caller with that reply. |
| `Qallet.RuntimeBridge.InitCpi.native_result` | When the selected System builtin decodes an ordinary instruction, every successful program body must return that native processor result. |
| `Qallet.RuntimeBridge.InitCpi.allocate_process` | The System processor dispatches the prepared signed vault frame to an 81-byte allocation. |
| `Qallet.RuntimeBridge.InitCpi.assign_process` | The System processor dispatches the signed vault frame to assignment to the decoded owner. |
| `Qallet.RuntimeBridge.InitCpi.transfer_process` | The System processor dispatches the prepared two-account frame to its bounded native transfer. |
| `Qallet.RuntimeBridge.InitCpi.signed_vault_frame` | An admitted Allocate or Assign request with the canonical vault seeds and correct lookup yields the exact signed writable vault frame. |
| `Qallet.RuntimeBridge.InitCpi.payer_transfer_frame` | An admitted top-up with empty signer seeds preserves the outer payer signature and emits exactly the two ordered roles. |

### InitSystem

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.InitSystem.transfer_result` | A successful positive native transfer requires a signing, writable, empty System-owned source, a writable destination, sufficient funds and bounded credit. It changes exactly the two balances. |
| `Qallet.RuntimeBridge.InitSystem.transfer_zero` | At zero top-up the initialize branch skips the transfer and preserves the whole input state. |
| `Qallet.RuntimeBridge.InitSystem.allocate_result` | A successful native allocation at 81 requires a signing address and writable empty System account, fills all 81 bytes with zeros and preserves other fields and accounts. |
| `Qallet.RuntimeBridge.InitSystem.assign_result` | Native assignment changes only the owner. An already-correct owner skips all setters; a changed owner requires a signer, writable System account and zeroed data. |

### InitBridge

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.InitBridge.transfer_subcall` | A skipped top-up or successful native System transfer determines the public Shell transfer and matching payer and vault records. |
| `Qallet.RuntimeBridge.InitBridge.allocate_subcall` | Given a represented vault, canonical derivation and the normalized SDK account-info premise that the vault is nonexecutable, successful native allocation gives the matching Shell allocation and zero-filled 81-byte record. |
| `Qallet.RuntimeBridge.InitBridge.assign_subcall` | Native assignment from a different owner under the canonical vault derivation gives the public Shell owner update and the same account. |

### InitStages

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.InitStages.initialize_complete` | The elementary checks and subcall equations in an initialization certificate imply that the public initialize handler returns it. |
| `Qallet.RuntimeBridge.InitStages.initialize_from_subcalls` | Successful native transfer, allocation and assignment with the source checks and an explicit nonexecutable-vault allocation premise produce public initialization and matching payer and vault records. |

## Fixtures and examples

The close fixture uses a constant test digest.

### Representation

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.Fixtures.missing_cell_witness` | The runtime missing-account record represents an empty, nonexecutable System cell. |
| `Qallet.RuntimeBridge.Fixtures.repeated_frame_witness` | Two views of index zero fail the Shell duplicate predicate. |

### CloseBuffer

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.Fixtures.close_layout_witness` | Two concrete, distinct instruction references yield the two nonduplicate slots. |

### Execution

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.Fixtures.shared_guard_witness` | Releasing one of two shared guards leaves one shared guard. |

### Commit

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.Fixtures.rollback_payer_witness` | With a two-lamport stored payer and a one-lamport validated payer, ordinary rollback stores one lamport at the payer address. |

### CloseWitness

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.CloseFixture.checked_reads` | The concrete close fixture satisfies the bounded-seed, seeded-owner, signature, writable, wallet-exclusion and refund checks. |
| `Qallet.RuntimeBridge.CloseFixture.initial_receipt_free` | The concrete receipt begins with a free data lease. |
| `Qallet.RuntimeBridge.CloseFixture.credited` | The fixture refund adds the 10-lamport receipt to the 997-lamport sponsor. |
| `Qallet.RuntimeBridge.CloseFixture.wrong_address_refused` | Changing the receipt key fails the seeded-address check with the same digest. |
| `Qallet.RuntimeBridge.CloseFixture.offsets` | The fixture serializes the sponsor and receipt records at their specified byte offsets. |
| `Qallet.RuntimeBridge.CloseFixture.store_sponsor` | The real sponsor balance store succeeds in copied input memory. |
| `Qallet.RuntimeBridge.CloseFixture.store_counter` | The real receipt resize-counter store succeeds in the state following the sponsor write. |
| `Qallet.RuntimeBridge.CloseFixture.store_header` | The real 48-byte header clear succeeds following the counter write. |
| `Qallet.RuntimeBridge.CloseFixture.last_buffer` | The final fixture buffer equals the general close buffer. |
| `Qallet.RuntimeBridge.CloseFixture.readback` | The loader accepts the concrete buffer and produces the specified transaction state. |
| `Qallet.RuntimeBridge.CloseFixture.execution` | The runtime executes the three concrete stores and returns success through actual read-back. |
| `Qallet.RuntimeBridge.CloseFixture.terminal_accounts` | The sponsor holds 1007 lamports, its owner and bytes survive, the receipt is empty and the transaction deltas are zero lamports and −93 bytes. |
| `Qallet.RuntimeBridge.CloseFixture.backing` | All 93 original nonzero bytes remain in receipt backing after the actual close. |
| `Qallet.RuntimeBridge.CloseFixture.push_succeeds` | The fixture frame is admitted onto the initially empty instruction stack. |
| `Qallet.RuntimeBridge.CloseFixture.dispatched` | The loader dispatches the fixture’s executable program under ABI v1. |
| `Qallet.RuntimeBridge.CloseFixture.pop_succeeds` | Pop accepts the balanced final state, returning control after the instruction. |
| `Qallet.RuntimeBridge.CloseFixture.instruction_execution` | The concrete fixture executes a complete successful close instruction through Solanalib ProcInstr. |
| `Qallet.RuntimeBridge.CloseFixture.nonvacuity` | One environment meets the checked close input, admits the restricted three-store program and executes it through pop. |
| `Qallet.RuntimeBridge.CloseFixture.handler_binding` | The normalized fixture program meets the entire close source-operation contract on every successful run. |
| `Qallet.RuntimeBridge.CloseFixture.unique_keys` | The three concrete transaction keys are pairwise distinct. |
| `Qallet.RuntimeBridge.CloseFixture.table_wf` | Every loaded account in the concrete close input satisfies the runtime account bounds. |
| `Qallet.RuntimeBridge.CloseFixture.program_distinct` | The concrete executable program key differs from the System program. |
| `Qallet.RuntimeBridge.CloseFixture.fixture_correspondence` | One concrete successful runtime close dispatches on the canonical Shell table and represents the same post-pop accounts. |
| `Qallet.RuntimeBridge.CloseFixture.Later.constructed` | The two-instruction message starts with the Instructions sysvar constructed from its keys and instructions. |
| `Qallet.RuntimeBridge.CloseFixture.Later.budget_runs` | The first compute-budget instruction succeeds and leaves the wallet instruction at index one. |
| `Qallet.RuntimeBridge.CloseFixture.Later.second_index` | The wallet pre-push table fails index coherence. The actual index write changes its sysvar trailer from [0, 0] to [1, 0]. |
| `Qallet.RuntimeBridge.CloseFixture.Later.wallet_runs` | The second instruction executes the finite close program through push, SBF invocation, loader readback and pop. |
| `Qallet.RuntimeBridge.CloseFixture.Later.two_instructions` | The complete two-instruction message succeeds, leaves the sponsor with 1007 lamports, closes the receipt and records index one in the sysvar. |
| `Qallet.RuntimeBridge.CloseFixture.Guarded.execution` | The fixture reads marker 254 and receipt length 93 while borrowed, reads 255 on release, and executes the three account stores and loader readback. |
| `Qallet.RuntimeBridge.CloseFixture.Guarded.instruction` | The finite guarded program satisfies the close contract and succeeds through pop with 1007 sponsor lamports and an empty receipt. |

### PaymentWitness

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.PaymentFixture.withdrawal_occurs` | The concrete four-role withdrawal fixture returns its certificate with the acting sponsor. |
| `Qallet.RuntimeBridge.PaymentFixture.claim_occurs` | The claim fixture pays three lamports, leaves balances 97 and 43 and advances the nonce to two. |
| `Qallet.RuntimeBridge.PaymentFixture.vault_readback` | The loader applies the program-owned vault debit to 97 and its 81-byte data update. |
| `Qallet.RuntimeBridge.PaymentFixture.recipient_readback` | The loader credits the System-owned recipient to 43 following the vault update. |
| `Qallet.RuntimeBridge.PaymentFixture.withdrawal_record_copied` | The actual 81-byte withdrawal encoding is read back on the nominal runtime vault, with both paid balances and zero net lamport and length deltas. |
| `Qallet.RuntimeBridge.PaymentFixture.foreign_debit_refused` | The loader refuses a debit from an account owned by another program. |
| `Qallet.RuntimeBridge.PaymentFixture.foreign_write_refused` | The loader refuses a change to the logical bytes of an account owned by another program. |

### InitSystem

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.InitSystem.Fixtures.native_calls_witness` | A finite native System sequence executes a transfer, allocation to 81 zero bytes and assignment to the program owner. |
| `Qallet.RuntimeBridge.InitSystem.Fixtures.allocate_unsigned_control` | The concrete allocation without the requested vault signer is refused. |
| `Qallet.RuntimeBridge.InitSystem.Fixtures.transfer_funds_control` | The concrete payer cannot transfer more than its balance. |
| `Qallet.RuntimeBridge.InitSystem.Fixtures.assign_already_owner_control` | Repeating assignment to the existing owner succeeds on the unsigned account and leaves the state unchanged. |

### InitSignWitness

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.InitSignFixture.serialized_slot` | The real ABI-v1 layout starts with the expected complete vault record at offset 8. |
| `Qallet.RuntimeBridge.InitSignFixture.canonical_bump` | The named mock hash and curve predicate return the fixture vault at the first search candidate, bump 255. |
| `Qallet.RuntimeBridge.InitSignFixture.allocate_prepared` | With the actual serialization pointers, the mainnet profile accepts Allocate(81) and produces the one writable signer vault slot. |
| `Qallet.RuntimeBridge.InitSignFixture.missing_seed_refused` | Removing just the signer seed group causes the same CPI request to return PrivilegeEscalation. |
| `Qallet.RuntimeBridge.InitSignFixture.outer_vault_unsigned` | The fixture has a nonsigning outer vault, a signing writable inner vault, and executable System and caller accounts. |

### EnrollmentBuffer

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.EnrollmentBuffer.serialized_fields` | A complete serialized ABI-v1 record exposes the exact owner, lamports, length word and logical data at its original offset. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.Fields.loader` | Loader decoding returns all four represented fields when lamports and length fit the wire words. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.Fields.caller` | An in-region account info with the live length reads the same four copied fields in its ABI-v1 caller. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.Fields.disjoint` | An overwrite disjoint from a record's live fields preserves those fields. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.caller_refresh` | Successful in-region copied-memory copy-back with equal or growing data returns the new length and writes the native result at the original record. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.refreshed_fields` | A fitting refresh from the previous length word establishes the four new fields and preserves disjoint slices. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.callee_fields` | One successful synchronized copy-in preserves buffer, account table and keys when its account-info fields already represent the account. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.callee_table` | A sequence of synchronized copy-ins preserves the input buffer, account table and keys. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.Info.live_length` | The SDK length read from a represented record is its current logical data length. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.copyback_fields` | A successful writable copy-back refreshes the current fields, returns the SDK length and preserves the transaction state. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.stores_chunks` | Consecutive successful copied-memory stores of an in-bounds sequence overwrite exactly its concatenated bytes. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.enrollment_stores` | The five consecutive source stores install all 81 enrollment bytes, retain the account header and preserve all disjoint slices and the transaction state. |
| `Qallet.RuntimeBridge.EnrollmentNative.native_accounts` | A successful prepared native System instruction, including push and pop, applies the exact Transfer, Allocate or Assign effects to the two ordinary account records. |
| `Qallet.RuntimeBridge.EnrollmentNative.native_writable` | Writable accounts of each enrollment System frame are limited to its payer and vault. |
| `Qallet.RuntimeBridge.EnrollmentNative.native_selection` | The registered System builtin is selected after a successful push for the ordinary, native-owned System key. |
| `Qallet.RuntimeBridge.EnrollmentCalls.synchronized_call` | Successful copy-in, native processing and copy-back advance payer and vault records, preserve the System record and preserve every buffer slice after the vault payload. |
| `Qallet.RuntimeBridge.EnrollmentCalls.returned_lengths` | Successful copy-back of writable translated roles returns their info indices and actual native lengths in order. |
| `Qallet.RuntimeBridge.EnrollmentCalls.vault_reply` | A successful single-vault copy-back places its current native length in the actual syscall reply at its writable, in-region info index. |
| `Qallet.RuntimeBridge.EnrollmentFixture.allocate_copyback` | The finite native allocation grows the originally empty vault to 81. Its actual CPI copy-back and reply return the new SDK length. |
| `Qallet.RuntimeBridge.EnrollmentFixture.allocated_fields` | The original fixture slot now represents the allocated vault at its unchanged offset. |
| `Qallet.RuntimeBridge.EnrollmentFixture.assign_copyin` | The following real copy-in with the refreshed length 81 preserves the System-owned fixture vault. |
| `Qallet.RuntimeBridge.EnrollmentFixture.stale_length_refused` | The same fixture copy-in with stale length zero is refused with ExternalAccountDataModified. |

## Outer initialization

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.initialize_proc_instruction` | Under the role, source and SDK event conditions, successful copied ABI-v1 enrollment agrees with public and translated dispatch. After pop, every complete record outside the payer and vault equals its record at the index write, including a writable System reference. |
| `Qallet.RuntimeBridge.initialize_proc_instruction_of_coherent` | On a coherent pre-push table enrollment preserves complete peer records against that raw table. |
| `Qallet.RuntimeBridge.initialize_readback` | Successful initialization read-back represents the enrolled payer/vault records and preserves the exact System record. |
| `Qallet.RuntimeBridge.stores_append` | A successful concatenation of store lists factors into consecutive successful executions at an intermediate invocation state. |
| `Qallet.RuntimeBridge.InitBridge.transfer_ok` | Positive funding from an empty System-owned source with sufficient balance and a bounded credit, or a zero top-up, admits a Shell initialization transfer. |
| `Qallet.RuntimeBridge.EnrollmentTranslation.prepared_roles` | Successful pointer-checked request translation derives the ordered writable in-region account infos with their supplied live SDK lengths. |
| `Qallet.RuntimeBridge.EnrollmentTranslation.prepared_operation` | Raw System request bytes, the canonical signer and effective outer privileges determine the prepared native instruction frame. |
| `Qallet.RuntimeBridge.EnrollmentTranslation.Caller.of_keys` | System lookup and caller privileges survive changes that leave the transaction keys fixed. |
| `Qallet.RuntimeBridge.EnrollmentTranslation.caller_of_frame` | Three distinct outer roles with unique message keys and the initialization flags provide the transaction lookups and caller privileges used by the CPIs. |
| `Qallet.RuntimeBridge.EnrollmentTrace.before_stores` | A successful normalized invocation reaches the final stores with the accumulated native funding conditions and both current records represented in its original buffer. |
| `Qallet.RuntimeBridge.EnrollmentLedger.program_calls_issued` | Only a positive top-up issues a transfer. Allocate and Assign occur in both branches. |
| `Qallet.RuntimeBridge.EnrollmentLedger.program_accounts` | The native sequence yields the exact payer debit, vault credit, 81 zero bytes and assigned program owner. |
| `Qallet.RuntimeBridge.EnrollmentLedger.program_funding` | A successful positive top-up supplies the source ownership, empty-data, available-balance and bounded-credit conditions. |
| `Qallet.RuntimeBridge.EnrollmentLedger.initialized` | The source checks, represented inputs, funding and explicit native nonexecutable-vault premise produce public initialization and matching payer and vault records. |
| `Qallet.RuntimeBridge.EnrollmentLedger.dispatch_initialized` | The public dispatcher returns the initialized ledger on its distinct three-role opcode-zero envelope. |
| `Qallet.RuntimeBridge.EnrollmentReadBack.entry_images` | Three distinct enrollment records supply bounded payer/vault images, the unchanged System record and original post-vault buffer slices. |
| `Qallet.RuntimeBridge.EnrollmentReadBack.selected_record` | Successful copied ABI-v1 loader read-back applies the decoded fields of a selected valid full record in a nonduplicated layout. |
| `Qallet.RuntimeBridge.EnrollmentReadBack.final_records` | Final enrollment guard and stores determine both complete payer/vault images, preserve the transaction state and preserve every copied-buffer slice after the vault 81-byte payload. |
| `Qallet.RuntimeBridge.EnrollmentFixture.assign_copyback` | Actual native Assign and copy-back refresh the owner of the grown vault, returning the unchanged SDK length of 81. |
| `Qallet.RuntimeBridge.EnrollmentFixture.assigned_fields` | After the second copy-back the original slot holds the program owner and 81 zero bytes. |
| `Qallet.RuntimeBridge.EnrollmentFixture.five_writes` | The five fitting stores after Assign succeed and install exactly the result of the extracted Rust slice writes for every 81-byte source. |
| `Qallet.RuntimeBridge.EnrollmentFixture.enrollment_return` | On the two-record vault/System fixture the five stores, full loader read-back and outer pop succeed, preserving the System record and installing the extracted enrollment bytes. |
| `Qallet.RuntimeBridge.EnrollmentEntryFixture.valid_reads` | The concrete enrollment fixture supplies the parsed domain/key, source flags, System identity, empty vault, PDA search and top-up observations. |
| `Qallet.RuntimeBridge.EnrollmentEntryFixture.unbound_program` | A separately loaded SBF program can return zero on that fixture and preserve the original empty vault through loader read-back and pop. |
| `Qallet.RuntimeBridge.EnrollmentEntryFixture.source_enrolls` | The concrete enrollment fixture satisfies public initialization with the staged effective rent floor. |
| `Qallet.RuntimeBridge.EnrollmentFixture.chunks_exist` | Fitting consecutive copied-memory store chunks admit an actual successful store sequence. |
| `Qallet.RuntimeBridge.EnrollmentRunFixture.enrollment_execution` | A three-role, rent-funded empty vault runs both signed System CPIs and all five writes through the actual outer instruction and pop. |
| `Qallet.RuntimeBridge.EnrollmentRunFixture.enrollment_adapter` | The concrete loaded program supplies the normalized primitive event contract for that successful instruction. |
| `Qallet.RuntimeBridge.EnrollmentRunFixture.enrollment_correspondence` | The successful three-role runtime fixture instantiates the public initialization theorem and represents its same full post-pop ledger. |

## Authorization and sponsored receipt updates

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.EnrollmentReadBack.serialized_room` | Every full ABI-v1 account record reserves its original bytes and the permitted growth region inside the serialized input. |
| `Qallet.RuntimeBridge.UpdateBytes.inside` | An in-bounds write in the original serialized buffer induces precisely the same relative overwrite in the selected data slice. |
| `Qallet.RuntimeBridge.UpdateBytes.Pair.marker` | A one-byte borrow-marker store at either account preserves both loader views and their capacity and separation. |
| `Qallet.RuntimeBridge.UpdateBytes.Pair.patch` | Consecutive in-bounds source field stores replace just their addressed subrange of the target data and preserve the peer. |
| `Qallet.RuntimeBridge.UpdateBytes.initial_resize_delta` | The four bytes at offset 4 of every original full ABI-v1 record encode a zero cumulative resize delta. |
| `Qallet.RuntimeBridge.UpdateBytes.Pair.grow` | The SDK's length, delta and zero stores grow the original 81-byte account to 121 bytes with a forty-byte zero suffix and preserve the peer. |
| `Qallet.RuntimeBridge.UpdateBytes.ordered_fields` | A successful ordered sequence of local patches, optional SDK growth and borrow-marker stores realizes the specified byte edits while retaining the complete peer image. |
| `Qallet.RuntimeBridge.UpdateBytes.entry_pair` | The serializer supplies disjoint target and peer images, full layout membership and the growth reservation for either order of two distinct accounts. |
| `Qallet.RuntimeBridge.UpdateBytes.proc_records` | A successful two-account instruction with an admitted edit schedule, copied buffer and coherent entry installs the target's computed data after pop and preserves every other full runtime record. |
| `Qallet.RuntimeBridge.UpdateBytes.from_dispatch` | A successful public Shell dispatch fixes the raw ledger entry and the translated Rust dispatcher return with the identical ledger and input. |
| `Qallet.RuntimeBridge.Authorization.encode_edits` | A successful extracted vault encoder determines the exact relative nonce write and, for an extended vault, the head and expiry writes. |
| `Qallet.RuntimeBridge.Authorization.authorize_edits` | On successful extraction the SDK resize condition, forty new zeros and subsequent exact encoder stores produce the authorization result, including both no-growth layouts. |
| `Qallet.RuntimeBridge.Authorization.complete` | Authorization checks the sponsor signature before loading the vault and includes the sponsor address in its signed message. |
| `Qallet.RuntimeBridge.Authorization.proc_instruction` | With the ledger at the index write and the source and event conditions, successful authorization installs the plan. Every other complete record, including the receipt and a writable sponsor, equals its entry record. |
| `Qallet.RuntimeBridge.ReceiptUpdates.codec_parts` | The six stores of a canonical receipt contain its stage, key, binding, node, little-endian tree and little-endian leaf in source order. |
| `Qallet.RuntimeBridge.ReceiptUpdates.receipt_edits` | The six receipt fields have widths 1, 32, 32, 16, 8 and 4 and overwrite exactly the 93-byte verifier result on any correctly sized input. |
| `Qallet.RuntimeBridge.ReceiptUpdates.begin_proc_instruction` | Under the begin source and event conditions, successful readback and pop install all 93 start bytes. Every record outside the receipt equals its record at the index write. |
| `Qallet.RuntimeBridge.ReceiptUpdates.advance_proc_instruction` | Under the advance source and event conditions, successful readback and pop install all 93 step bytes. Every record outside the receipt equals its record at the index write. |
| `Qallet.RuntimeBridge.UpdateBytes.Pair.resize_possible` | Every reserved 81-byte view has an actual successful run of all three SDK resize stores, yielding the complete 121-byte view and preserving the peer. |
| `Qallet.RuntimeBridge.Authorization.clear_base` | Clearing a base vault succeeds and advances its nonce while keeping its 81-byte allocation, even with a plan rent floor above its balance. |

## Signed external calls

| Lean name | Checked statement |
| --- | --- |
| `Qallet.RuntimeBridge.EnrollmentTranslation.key_lookup` | Every valid transaction index is recovered by looking up its key in a unique key list. |
| `Qallet.RuntimeBridge.ExecuteMetas.prepared` | Successful raw preparation for indexed requests returns the actual program lookup and payload, preserves each ordered occurrence, merges duplicate flags by OR, and bounds requested privileges by outer flags or runtime-derived PDAs. |
| `Qallet.RuntimeBridge.ExecuteMetas.resolved_members` | Every resolved execute metadata occurrence selects an input reference of the extracted handler. |
| `Qallet.RuntimeBridge.ExecuteMetas.loaded_signer` | The stored-bump derivation in a loaded vault yields the singleton runtime PDA signer for its represented transaction key. |
| `Qallet.RuntimeBridge.ExecuteMetas.call_prepared` | An admitted SDK request for the extracted call yields its target, exact data, ordered effective flags, public privilege bounds and actual account-info translation. |
| `Qallet.RuntimeBridge.ExecuteAuthority.Protection.refl` | An unchanged account satisfies the existing-owner and new-assignment clauses. |
| `Qallet.RuntimeBridge.ExecuteAuthority.Protection.trans` | Existing-owner protection and zero data upon assignment compose across successive foreign operations. |
| `Qallet.RuntimeBridge.ExecuteAuthority.direct_readback` | A successful complete copied ABI-v1 record preserves an external owner, data and length and cannot debit it. Reassignment requires ownership, writability and zero data. |
| `Qallet.RuntimeBridge.ExternalOwnerFixture.nested_owner_changes` | An actual non-System outer instruction legitimately calls System and changes an initially System-owned account from zero to 81 bytes and assigns it a new owner. |
| `Qallet.RuntimeBridge.ExecuteTrace.run_prefix` | A successful normalized prefix of reads, pure queries and stores continues from exactly the state produced by the ordered stores. |
| `Qallet.RuntimeBridge.ExecuteTrace.balance_read` | An eight-byte load in copied input returns the indicated slice and a value exactly representable as a u64. |
| `Qallet.RuntimeBridge.ExecuteTrace.ordered_call` | The first balance observation follows the encode stores. The actual CPI runs between copy-in and copy-back, and the second balance observation and extracted held comparison use the resumed caller buffer. |
| `Qallet.RuntimeBridge.ExecuteTrace.child_failure` | An actual failed child after successful prepare and copy-in propagates its instruction error at the invoke position. |
| `Qallet.RuntimeBridge.ExecuteTrace.failed_transaction` | A failed instruction after a successful message prefix produces its real error index and rolls back every ordinary application key, retaining the validated payer and nonce semantics. |
| `Qallet.RuntimeBridge.ExecuteTrace.held_refusal` | A decreased representable balance returns Funds, the translated refusal returns InsufficientFunds, and runtime exit word 6 × 2³² gives the same instruction error. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.overwrite` | One in-bounds byte write preserves the buffer length and every slice disjoint from its written interval. |
| `Qallet.RuntimeBridge.EnrollmentBuffer.combine` | The combined footprint of consecutive bounded overwrites is contained in any interval covering both. |
| `Qallet.RuntimeBridge.ExecuteCopyBack.fields` | For a successful in-region copied ABI-v1 return with a matching previous length and enough room, the buffer has the child’s owner, lamports, length and data. The SDK reports the child’s length, and slices outside the stated interval are unchanged. Shrink clears the removed suffix, and the child transaction table is preserved. |
| `Qallet.RuntimeBridge.ExecuteAuthority.Protects.of_accounts` | Equal transaction account arrays protect every index. |
| `Qallet.RuntimeBridge.ExecuteAuthority.Protects.trans` | The runtime protection of an entire account table composes pointwise. |
| `Qallet.RuntimeBridge.ExecuteAuthority.setter` | All five successful runtime setters protect records belonging to another program and require zero data for new assignments to it. |
| `Qallet.RuntimeBridge.ExecuteAuthority.loader` | For both loader ABIs in copied memory, successful read-back under foreign authority protects every account of the excluded owner. |
| `Qallet.RuntimeBridge.ExecuteAuthority.sync` | Nested CPI copy-in in copied memory applies the active issuer’s authority through the ordered translation pass. |
| `Qallet.RuntimeBridge.ExecuteAuthority.native_system` | Each successfully decoded concrete native System operation protects every other owner, including through allocation, assignment, creation and transfer. |
| `Qallet.RuntimeBridge.ExecuteAuthority.ForeignFrame.preserve` | A foreign frame and its protected ancestor persist across unchanged transaction keys and stack. |
| `Qallet.RuntimeBridge.ExecuteAuthority.ForeignFrame.current` | The current program of a foreign frame differs from its protected ancestor. |
| `Qallet.RuntimeBridge.ExecuteAuthority.enter_foreign` | Actual successful push above an ancestor enters a foreign frame when the target or immediate caller differs from that ancestor. |
| `Qallet.RuntimeBridge.ExecuteAuthority.push_rights` | The instruction push and return-data reset preserve ownership and balance protections for every program distinct from the sysvar owner. |
| `Qallet.RuntimeBridge.ExecuteAuthority.nested` | A successful copied foreign child and all its descendants preserve the owner and bytes of accounts initially owned by its active caller, never debit them and leave only zero data on new assignments to that caller. |
| `Qallet.RuntimeBridge.CellRep.unique` | One concrete runtime record determines all four public cell fields uniquely. |
| `Qallet.RuntimeBridge.Represents.total` | The total balance of a represented public ledger equals the transaction table’s lamport sum. |
| `Qallet.RuntimeBridge.ExecuteMetas.writable` | Writable membership in the prepared merged frame is equivalent to an originally requested writable occurrence for the same index. |
| `Qallet.RuntimeBridge.execute_permitted` | A successful copied foreign child between two represented synchronized ledgers derives the public callee permission from prepared privileges, PDA validation, readonly framing, ownership and conservation. |
| `Qallet.RuntimeBridge.execute_call` | For a successful copied-memory invocation with the stated caller, key, frame, privilege and PDA conditions, a coherent synchronized entry and represented child input and output, the runtime determines the target, payload and ordered OR-merged flags and establishes all six callee permission clauses, including for nested effects. |
| `Qallet.RuntimeBridge.ExecuteCopyBack.ordered_return` | In copied ABI v1, if every writable translated slot is in-region, successful return synchronization applies their buffer updates in order, preserves the child table and returns their SDK info indices and final lengths. |
| `Qallet.RuntimeBridge.ExecuteCopyBack.earlier_fields` | In copied ABI v1, a preceding in-bounds field image survives successful copy-back if every writable translated slot is in-region and starts its field writes after that image. |
| `Qallet.RuntimeBridge.ExecuteCopyIn.accounts` | For a successful copied ABI-v1 entry, suppose every translated occurrence is in-region, has a valid index and matches one account image per index in fields and live length, with a balance fitting in 64 bits. Copy-in applies those images at the translated indices and keeps all other records. |
| `Qallet.RuntimeBridge.ExecuteCopyIn.represented` | In copied ABI v1, successful copy-in preserves an initially represented ledger if every translated peer has a valid index, is in-region, and exposes the original account fields and live length. |
| `Qallet.RuntimeBridge.ExecuteTrace.translated_member` | Each translated account corresponds to a real first occurrence in the prepared child frame. |
| `Qallet.RuntimeBridge.ExecuteTrace.translated_after_first` | In the canonical vault-first ABI-v1 layout, the loader fields of each translated account with a different index start after the first account’s logical bytes. |
| `Qallet.RuntimeBridge.ExecuteTrace.omitted_record` | With an index-coherent synchronized child entry, an omitted index retains its complete caller transaction record through successful copy-in, child execution and return, including when its caller buffer contains a pending store. |
| `Qallet.RuntimeBridge.ExecuteTrace.copy_in_buffer` | CPI copy-in in copied memory preserves the complete caller byte buffer. |
| `Qallet.RuntimeBridge.ExecuteSource.Reads.encoder` | Successful execute reads with the sponsor at index 3 and a 225-byte signed header yield the expected vault edits. |
| `Qallet.RuntimeBridge.ExecuteSource.returned` | For the source reads, distinct roles and matching wire, the three dispatchers return the selected child witness’s output ledger when the supplied oracle selects that witness on the encoded input and the held-balance comparison succeeds. |
| `Qallet.RuntimeBridge.ExecuteSource.permitted_omitted_store` | If the call omits its vault, installing the same data at that vault in both ledgers preserves all six public callee permission clauses. |
| `Qallet.RuntimeBridge.ExecuteSource.returned_omitted` | For a successful copied-memory call omitting the vault, take the matching source reads, wire, caller frame, signing seeds and PDA interpretation, the unique keys, the index-coherent synchronized entry and the represented child input and output required by `Qallet.RuntimeBridge.ExecuteSource.returned_omitted`. The raw and caller-visible ledger pairs both satisfy the public callee permission. The raw vault record survives, the visible vault carries the source bytes and balance, and an oracle for that observed call selects the same result for all three dispatchers. |
| `Qallet.RuntimeBridge.ExecuteSource.omitted_buffer` | For a successful invocation omitting the vault, assume copied ABI v1, the canonical vault-first layout, a two-record initial buffer, a represented and index-coherent synchronized entry, successful source-ordered stores and an in-region slot for every writable return. The resumed buffer contains the child vault’s owner and lamports and the source encoding’s length and bytes. |

## Additional results

| Lean name | Statement |
| --- | --- |
| `Qallet.RuntimeBridge.EnrollmentLedger.program_calls_nonempty` | Allocation and assignment occur even when the conditional funding transfer is skipped. |
| `Qallet.RuntimeBridge.EnrollmentTrace.vault_plain_of_nonempty` | The first call in a supplied nonempty normalized enrollment trace carries the account-info premise that the vault is nonexecutable. |
| `Qallet.RuntimeBridge.EnrollmentEntryFixture.fixture_rent` | The concrete enrollment fixture establishes its staged effective-rent floor. |
| `Qallet.RuntimeBridge.claim_exit_reserve` | Mathematical profile reserve follows only with explicit equality to the program-computed effective floor. |
| `Qallet.RuntimeBridge.withdraw_exit_reserve` | Mathematical profile reserve follows only with explicit equality to the program-computed effective floor. |
| `Qallet.RuntimeBridge.PaymentBuffer.layout_four` | Four distinct sponsored-withdrawal roles occupy four full serialized records. |
| `Qallet.RuntimeBridge.PaymentBuffer.payment_records_roles` | For a vault, recipient and up to two peers with pairwise-distinct indices, the copied ABI-v1 layout, width bounds and ordered store conditions fix each slot’s owner, lamports, logical length and data. Both paid slots exist and every peer retains those fields, including a writable sponsor. |
| `Qallet.RuntimeBridge.PaymentBuffer.records_four` | Four distinct sponsored-withdrawal records serialize vault, recipient, receipt and sponsor in order. |
| `Qallet.RuntimeBridge.raw_withdraw_self_entry` | For the matching three-role frame, payload and withdrawal certificate, the input ledger represents the transaction table and public dispatch returns the signing recipient’s payment ledger. Exit representation follows from `Qallet.RuntimeBridge.payment_proc_instruction` under its execution premises. |
| `Qallet.RuntimeBridge.withdraw_self_dispatch` | Three-role withdrawal dispatch uses the recipient as acting sponsor, preserving self-funded support. |
| `Qallet.RuntimeBridge.payment_invocation_reserve` | Successful payment invocation covers mathematical profile rent when the effective floor equals that minimum. |
| `Qallet.RuntimeBridge.payment_proc_instruction_reserve` | The payment result at the index write covers the post-pop mathematical profile reserve when the effective floor equals that minimum. |
| `Qallet.RuntimeBridge.clock_get_sysvar_of_prefix` | A cache entry starting with the eight little-endian slot bytes makes the Clock getter return exactly those bytes. |
| `Qallet.RuntimeBridge.clock_get_sysvar_decoded_of_prefix` | With that eight-byte Clock prefix and a slot below 2⁶⁴, decoding the getter reply returns the natural slot. |
| `Qallet.RuntimeBridge.rent_get_sysvar_of_prefix` | A Rent cache entry starting with the eight rate bytes and eight threshold bytes makes the getter return exactly those 16 bytes. |
| `Qallet.RuntimeBridge.read_rent_of_prefix` | With the 16-byte Rent prefix and threshold bits below 2⁶⁴, the read returns the rate modulo 2⁶⁴ and the exact natural threshold bits. |
| `Qallet.RuntimeBridge.clock_get_sysvar` | The full sysvar cache invariant supplies the slot prefix for the eight-byte Clock getter. |
| `Qallet.RuntimeBridge.clock_get_sysvar_decoded` | Under the full cache invariant and a slot below 2⁶⁴, the eight-byte Clock reply decodes to that natural slot. |
| `Qallet.RuntimeBridge.read_rent_coherent` | With the full cache invariant and representable rate and threshold fields, the Rent read returns the rate word and the natural threshold bits. |
| `Qallet.RuntimeBridge.rent_get_sysvar` | The full sysvar cache invariant supplies the rate and threshold bytes for the 16-byte Rent getter. |
| `Qallet.RuntimeBridge.rent_positive` | After a successful Rent read and a fitting checked product, a strictly positive minimum returned at a supported threshold gives a strictly positive effective floor. |
| `Qallet.RuntimeBridge.rent_product_failure` | Overflow of the preliminary checked product yields effective floor zero after successful Rent read. |
| `Qallet.RuntimeBridge.rent_read_failure` | Failure to read the Rent object yields effective floor zero. |
| `Qallet.RuntimeBridge.rent_sdk_failure` | Supported SDK refusal yields effective floor zero even if preliminary multiplication fits. |
| `Qallet.RuntimeBridge.rent_success` | After a successful Rent read, if the preliminary product fits and the supported minimum query succeeds, the effective floor equals the returned word. |
| `Qallet.RuntimeBridge.sdk_length_failure` | SDK refuses allocation lengths exceeding 10,485,760. |
| `Qallet.RuntimeBridge.sdk_threshold_one` | For threshold one and length at most 10,485,760, the model returns the u64 word of (128 + length) times the rate. |
| `Qallet.RuntimeBridge.sdk_threshold_two` | For threshold two, length at most 10,485,760 and rate at most 879,598,564,933, the model returns the u64 word of twice (128 + length) times the rate. |
| `Qallet.RuntimeBridge.UpdateBytes.Pair.marker_outside` | Borrow-marker writes outside both loader field spans preserve their complete images. |
| `Qallet.RuntimeBridge.UpdateBytes.proc_records_three` | For an index-coherent input and an admitted three-role edit schedule, successful copied-memory execution changes only target data and preserves every other complete input record. |
| `Qallet.RuntimeBridge.UpdateBytes.entry_three` | Three distinct serialized slots supply both preserved peers and the target growth reservation. |
| `Qallet.RuntimeBridge.UpdateBytes.ordered_fields_later` | Ordered target edits and peer marker writes preserve a later third record. |
