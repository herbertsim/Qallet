#!/usr/bin/env bash
# A user journey on a local validator with the basalt executable, checked against the chain with the Solana CLI.
# Usage: journey.sh BASALT_BINARY WORK_DIR
# Needs a validator started as docs/LOCALNET.md shows, with PQS_LOCAL_PORT, PQS_LOCAL_FEE_PAYER and
# PQS_LOCAL_GENESIS exported, and solana, solana-keygen, spl-token, curl and python3 on PATH.
# JOURNEY_NETWORK=devnet|mainnet runs the same journey on the public endpoint instead (see journey_net.py):
# JOURNEY_FUNDER (keypair file) pays for everything, JOURNEY_CHECK_RPC_FILE names the endpoint of the script's own
# transactions and checks, the executable reaches the public endpoint through a recording relay.
# JOURNEY_BUDGET_ONLY=1 prints the budget and stops (JOURNEY_FUNDER may then be an address).
set -euo pipefail

BASALT=$1
WORK=$2
NETWORK=${JOURNEY_NETWORK:-local}
TOOLS=$(cd "$(dirname "$1")" && pwd)
netpy() { python3 -I "$TOOLS/journey_net.py" "$@"; }
if [ "$NETWORK" != local ]; then
  : "${JOURNEY_FUNDER:?}" "${JOURNEY_CHECK_RPC_FILE:?}"
  if [ "${JOURNEY_BUDGET_ONLY:-}" = 1 ]; then
    FUNDER=$JOURNEY_FUNDER
    [ -f "$FUNDER" ] && FUNDER=$(solana-keygen pubkey "$FUNDER")
    netpy budget "$NETWORK" "$FUNDER" journey.sh
    exit 0
  fi
fi
rm -rf "$WORK"
mkdir -p "$WORK/home"
WORK=$(cd "$WORK" && pwd)
if [ "$NETWORK" = local ]; then
  : "${PQS_LOCAL_PORT:?}" "${PQS_LOCAL_FEE_PAYER:?}" "${PQS_LOCAL_GENESIS:?}"
  RPC="http://127.0.0.1:$PQS_LOCAL_PORT"
  FP=$PQS_LOCAL_FEE_PAYER
  NET=(--local)
  sol() { solana --config /dev/null --url "$RPC" --keypair "$FP" --commitment confirmed "$@"; }
  spl() { spl-token --url "$RPC" --fee-payer "$FP" "$@"; }
  SEND=0.01 SENT=10000000 PAY1=2000000 PAY2=3000000 HELD22=50 HELDF=100
else
  RPC=check
  FP=$(cd "$(dirname "$JOURNEY_FUNDER")" && pwd)/$(basename "$JOURNEY_FUNDER")
  CFG=$(netpy config "$WORK" "$NETWORK")
  [ -f "$CFG" ] || exit 1
  sol() { solana --config "$CFG" --keypair "$FP" --commitment confirmed "$@"; }
  spl() { spl-token --config "$CFG" --fee-payer "$FP" "$@"; }
  SEND=0.001 SENT=1000000 PAY1=1000000 PAY2=1500000 HELD22=20 HELDF=10
  (exec python3 -I "$TOOLS/journey_net.py" relay "$NETWORK" "$WORK/relay.jsonl" "$WORK/label" "$WORK/port") &
  RELAY_PID=$!
  trap 'kill "$RELAY_PID" 2>/dev/null || true' EXIT
  for _ in $(seq 1 50); do [ -s "$WORK/port" ] && break; sleep 0.1; done
  NET=(--network "$NETWORK" --rpc "http://127.0.0.1:$(cat "$WORK/port")")
fi
export HOME="$WORK/home"
mkdir -p "$HOME/.config/solana"
ln -s "$FP" "$HOME/.config/solana/id.json"
FUNDER=$(solana-keygen pubkey "$FP")
FEE=$FUNDER
TOKEN_2022=TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb
ROWS=""

now() { if [ -n "${EPOCHREALTIME:-}" ]; then echo "$EPOCHREALTIME"; else date +%s; fi; }
fail() { echo "FAILED: $*" >&2; exit 1; }
lamports() { sol balance --lamports "$1" | cut -d' ' -f1; }
token_amount() { spl balance --address "$1" 2>/dev/null || echo 0; }
history() { sol transaction-history "${1:-$FEE}" | grep -E '^[1-9A-HJ-NP-Za-km-z]{64,88}$' | sort || true; }
meta() { chain call getTransaction '["'"$1"'",{"encoding":"base64","commitment":"confirmed","maxSupportedTransactionVersion":1}]'; }
field() { echo "$1" | grep -o "\"$2\":[0-9]*" | head -n 1 | cut -d: -f2; }
# logged NAME TEXT: one of the step's transactions logged TEXT.
logged() { local sig; for sig in $(cat "$WORK/$1.sigs"); do meta "$sig" | grep -q "$2" && return 0; done; return 1; }
# chain fee SIG ADDRESS: the fee of a transaction and its change to ADDRESS's lamports, from the transaction metadata.
# chain finalized SIG...: waits until every signature is finalized and fails on any transaction error.
cat > "$WORK/chain.py" <<'EOF'
import json, os, ssl, sys, time, urllib.request
rpc, mode, args = sys.argv[1], sys.argv[2], sys.argv[3:]
if rpc == "check":
    rpc = open(os.environ["JOURNEY_CHECK_RPC_FILE"]).read().strip()
TLS = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)
def post(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(6):
        try:
            request = urllib.request.Request(rpc, body, {"content-type": "application/json"})
            return json.load(urllib.request.urlopen(request, timeout=30, context=TLS))
        except OSError:
            if attempt == 5:
                raise
            time.sleep(1 + attempt)
def call(method, params):
    return post(method, params)["result"]
may_fail = set(os.environ.get("JOURNEY_MAY_FAIL", "").split())
if mode == "call":
    print(json.dumps(post(args[0], json.loads(args[1])), separators=(",", ":")))
elif mode == "fee":
    tx = call("getTransaction", [args[0], {"encoding": "json", "commitment": "confirmed",
                                           "maxSupportedTransactionVersion": 1}])
    meta, keys = tx["meta"], tx["transaction"]["message"]["accountKeys"]
    keys = keys + meta.get("loadedAddresses", {}).get("writable", []) + meta.get("loadedAddresses", {}).get("readonly", [])
    delta = sum(meta["postBalances"][i] - meta["preBalances"][i] for i, k in enumerate(keys) if k == args[1])
    print(meta["fee"], delta)
else:
    for _ in range(90):
        statuses = [s for i in range(0, len(args), 200)
                    for s in call("getSignatureStatuses", [args[i:i + 200], {"searchTransactionHistory": True}])["value"]]
        if any(s and s["err"] is not None and sig not in may_fail for sig, s in zip(args, statuses)):
            sys.exit("a listed transaction failed")
        if all(s and s["confirmationStatus"] == "finalized" for s in statuses):
            print(len(statuses))
            sys.exit(0)
        time.sleep(1)
    sys.exit("not all listed transactions are finalized")
EOF
chain() { python3 -I "$WORK/chain.py" "$RPC" "$@"; }
fresh() { solana-keygen new --config /dev/null --no-bip39-passphrase --silent --force --outfile "$WORK/$1.json" >/dev/null
          solana-keygen pubkey "$WORK/$1.json"; }

# step NAME EXPECTED_EXIT COMMAND...: runs the client, then counts the fee address's new transactions,
# their compute units and fees.
step() {
  local name=$1 expected=$2 start end code=0 sigs count=0 units=0 fees=0 sig detail missing
  shift 2
  history > "$WORK/before.txt"
  echo "$name" > "$WORK/label"
  start=$(now)
  "$@" > "$WORK/$name.out" 2>&1 || code=$?
  end=$(now)
  echo - > "$WORK/label"
  [ "$code" = "$expected" ] || { cat "$WORK/$name.out" >&2; fail "$name exited $code, expected $expected"; }
  history > "$WORK/after.txt"
  if [ "$NETWORK" != local ]; then
    # the endpoint of the checks indexes a transaction a little after the client saw it confirmed
    for _ in $(seq 1 30); do
      missing=0
      for sig in $(netpy sent "$WORK/relay.jsonl" "$name"); do grep -q "$sig" "$WORK/after.txt" || missing=1; done
      [ "$missing" = 0 ] && break
      sleep 1
      history > "$WORK/after.txt"
    done
  fi
  sigs=$(comm -13 "$WORK/before.txt" "$WORK/after.txt")
  echo "$sigs" | sed '/^$/d' > "$WORK/$name.sigs"
  for sig in $sigs; do
    detail=$(meta "$sig")
    count=$((count + 1))
    units=$((units + $(field "$detail" computeUnitsConsumed)))
    fees=$((fees + $(field "$detail" fee)))
  done
  ROWS="$ROWS$(printf '%-28s %4s %10s %8s %8s' "$name" "$count" "$units" "$fees" \
    "$(awk -v a="$start" -v b="$end" 'BEGIN { printf "%.1f", b - a }')")
"
  echo "ok $name"
}

# Without a terminal the guided start only explains; new creates the wallet.
step guided-start 0 sh -c "'$BASALT' ${NET[*]} < /dev/null"
if [ "$NETWORK" = local ]; then HINT='basalt --local new'; else HINT="basalt --network $NETWORK new"; fi
grep -qF "Run $HINT to create your wallet." "$WORK/guided-start.out" || fail "no hint to create the wallet"
[ ! -e "$HOME/.basalt" ] || fail "the guided start created files"
step new 0 "$BASALT" "${NET[@]}" new
[ -f "$HOME/.basalt/wallets/wallet-1.pem" ] || fail "no wallet key"
VAULT=$("$BASALT" "${NET[@]}" address)
rent() { netpy rpc getMinimumBalanceForRentExemption "[$1]"; }

if [ "$NETWORK" = local ]; then
  sol transfer "$VAULT" 1 --allow-unfunded-recipient >/dev/null
  [ "$(lamports "$VAULT")" = 1000000000 ] || fail "funding"
else
  FEE=$(solana-keygen pubkey "$HOME/.basalt/fees.json")
  FUNDER_START=$(lamports "$FUNDER")
  history "$FUNDER" > "$WORK/funder-before.txt"
  # The wallet: its account, the SOL sends, the plan and the stopped send. The fee key: what one send needs,
  # the three recipient token accounts it opens, and the fees.
  WALLET_LAMPORTS=$(( $(rent 121) + 2 * SENT + PAY1 + PAY2 + SENT ))
  FEE_LAMPORTS=$(( 3 * 5000 + $(rent 93) + $(rent 0) + $(rent 165) + $(rent 170) + $(rent 178) + 500000 ))
  netpy budget "$NETWORK" "$FUNDER" journey.sh
  echo "funding wallet $WALLET_LAMPORTS and fee key $FEE_LAMPORTS lamports"
  sol transfer "$VAULT" "$(awk -v l="$WALLET_LAMPORTS" 'BEGIN { printf "%.9f", l / 1e9 }')" --allow-unfunded-recipient >/dev/null
  sol transfer "$FEE" "$(awk -v l="$FEE_LAMPORTS" 'BEGIN { printf "%.9f", l / 1e9 }')" --allow-unfunded-recipient >/dev/null
  [ "$(lamports "$VAULT")" = "$WALLET_LAMPORTS" ] && [ "$(lamports "$FEE")" = "$FEE_LAMPORTS" ] || fail "funding"
fi
step address 0 "$BASALT" "${NET[@]}" address
step assets 0 "$BASALT" "${NET[@]}" assets

R1=$(fresh r1)
step send-sol-first 0 "$BASALT" "${NET[@]}" send "$R1" "$SEND" --yes
[ "$(lamports "$R1")" = "$SENT" ] || fail "first send"
R2=$(fresh r2)
if [ "$NETWORK" = local ]; then
  step send-sol-second 0 "$BASALT" "${NET[@]}" send "$SEND" SOL "$R2" --yes
else
  # The order AMOUNT SOL RECIPIENT is refused after --network/--rpc; the same choices given by environment.
  step send-sol-second 0 env BASALT_NETWORK="$NETWORK" BASALT_RPC="${NET[3]}" "$BASALT" send "$SEND" SOL "$R2" --yes
fi
[ "$(lamports "$R2")" = "$SENT" ] || fail "second send"

# An SPL token arrives in the wallet, then part of it leaves.
# to_wallet MINT AMOUNT: AMOUNT tokens of a new mint into the wallet; on the public network minted straight into
# the wallet's own token account, so no account of the funder is left behind.
to_wallet() {
  if [ "$NETWORK" = local ]; then
    spl create-account "$1" --owner "$FP" >/dev/null
    spl mint "$1" "$2" --mint-authority "$FP" >/dev/null
    spl transfer --owner "$FP" "$1" "$2" "$VAULT" --fund-recipient --allow-unfunded-recipient \
      --allow-non-system-account-recipient >/dev/null
  else
    local account
    account=$(spl address --token "$1" --owner "$VAULT" --verbose | sed -n 's/^Associated token address: *//p')
    spl create-account "$1" --owner "$VAULT" >/dev/null
    spl mint "$1" "$2" "$account" --mint-authority "$FP" >/dev/null
  fi
}
CLOSABLE=()
[ "$NETWORK" = local ] || CLOSABLE=(--enable-close)
MINT=$(spl create-token --mint-authority "$FUNDER" --decimals 6 | sed -n 's/^Address: *//p')
to_wallet "$MINT" 100
SOURCE=$(spl address --token "$MINT" --owner "$VAULT" --verbose | sed -n 's/^Associated token address: *//p')
[ "$(token_amount "$SOURCE")" = 100 ] || fail "token received"
R3=$(fresh r3)
step send-spl 0 "$BASALT" "${NET[@]}" send "$R3" 100 --token "$MINT" --yes
[ "$(token_amount "$SOURCE")" = 0 ] || fail "token sent"
DEST=$(spl address --token "$MINT" --owner "$R3" --verbose | sed -n 's/^Associated token address: *//p')
[ "$(token_amount "$DEST")" = 100 ] || fail "token received by recipient"

# A Token-2022 token to a recipient without a token account.
MINT22=$(spl create-token --program-id "$TOKEN_2022" --mint-authority "$FUNDER" --decimals 2 ${CLOSABLE[@]+"${CLOSABLE[@]}"} |
  sed -n 's/^Address: *//p')
to_wallet "$MINT22" "$HELD22"
R4=$(fresh r4)
step send-token-2022-new 0 "$BASALT" "${NET[@]}" send "$R4" 20 --token "$MINT22" --yes
DEST22=$(spl address --program-id "$TOKEN_2022" --token "$MINT22" --owner "$R4" --verbose |
  sed -n 's/^Associated token address: *//p')
[ "$(token_amount "$DEST22")" = 20 ] || fail "token-2022 received"
logged send-token-2022-new 'Instruction: TransferCheckedWithFee' || fail "token-2022 send without the fee-checked transfer"

# A Token-2022 token with a 1% transfer fee: the recipient gets the amount less the fee, as the confirmation said.
MINTF=$(spl create-token --program-id "$TOKEN_2022" --mint-authority "$FUNDER" --decimals 2 \
  --transfer-fee-basis-points 100 --transfer-fee-maximum-fee 1000 ${CLOSABLE[@]+"${CLOSABLE[@]}"} | sed -n 's/^Address: *//p')
to_wallet "$MINTF" "$HELDF"
R5=$(fresh r5)
step send-token-2022-fee 0 "$BASALT" "${NET[@]}" send "$R5" 10 --token "$MINTF" --yes
grep -q 'The recipient gets 9.9 (990 base units)' "$WORK/send-token-2022-fee.out" || fail "fee not shown"
DESTF=$(spl address --program-id "$TOKEN_2022" --token "$MINTF" --owner "$R5" --verbose |
  sed -n 's/^Associated token address: *//p')
[ "$(token_amount "$DESTF")" = 9.9 ] || fail "token-2022 with fee: recipient did not get 9.9"
logged send-token-2022-fee 'Instruction: TransferCheckedWithFee' || fail "fee send without the fee-checked transfer"

# A plan of two payments, then both claims.
P1=$(fresh p1)
P2=$(fresh p2)
step plan 0 "$BASALT" "${NET[@]}" plan --yes --pay "$P1:$PAY1" --pay "$P2:$PAY2"
CLAIMS=$(grep -E ' claim [1-9A-HJ-NP-Za-km-z]+ [0-9]+ --request' "$WORK/plan.out" |
  sed 's/.* claim //' || true)
[ "$(echo "$CLAIMS" | wc -l | tr -d ' ')" = 2 ] || fail "plan printed no claims"
grep -q "^From wallet [1-9A-HJ-NP-Za-km-z]*\.$" "$WORK/plan.out" || fail "plan does not name the paying wallet"
FIRST=$(echo "$CLAIMS" | sed -n 1p)
SECOND=$(echo "$CLAIMS" | sed -n 2p)
step claim-1 0 "$BASALT" "${NET[@]}" claim $FIRST --yes
step claim-2 0 "$BASALT" "${NET[@]}" claim $SECOND --yes
[ "$(lamports "$P1")" = "$PAY1" ] && [ "$(lamports "$P2")" = "$PAY2" ] || fail "claims"

step close-token 0 "$BASALT" "${NET[@]}" close-token "$MINT" --yes
spl account-info --address "$SOURCE" >/dev/null 2>&1 && fail "token account still open"
if [ "$NETWORK" != local ]; then
  # The wallet's emptied Token-2022 accounts close too, so their rent comes back with the wallet's SOL.
  SOURCE22=$(spl address --program-id "$TOKEN_2022" --token "$MINT22" --owner "$VAULT" --verbose | sed -n 's/^Associated token address: *//p')
  SOURCEF=$(spl address --program-id "$TOKEN_2022" --token "$MINTF" --owner "$VAULT" --verbose | sed -n 's/^Associated token address: *//p')
  step close-token-2022 0 "$BASALT" "${NET[@]}" close-token "$MINT22" --yes
  step close-token-2022-fee 0 "$BASALT" "${NET[@]}" close-token "$MINTF" --yes
  spl account-info --address "$SOURCE22" >/dev/null 2>&1 && fail "token-2022 account still open"
  spl account-info --address "$SOURCEF" >/dev/null 2>&1 && fail "token-2022 fee account still open"
fi

# Not enough SOL: refused, nothing sent.
BEFORE=$(lamports "$FEE")
step send-refused 2 "$BASALT" "${NET[@]}" send "$R1" 1000 --yes
[ "$(lamports "$FEE")" = "$BEFORE" ] || fail "refused send paid something"

# A send stopped after its first transaction; the guided start only reports the deposit, reclaim returns it.
BEFORE=$(lamports "$FEE")
history > "$WORK/stop-before.txt"
start=$(now)
echo send-stopped > "$WORK/label"
"$BASALT" "${NET[@]}" send "$R1" 0.001 --yes --priority-fee 1 > "$WORK/interrupted.out" 2>&1 &
PID=$!
while kill -0 "$PID" 2>/dev/null && ! grep -q '^2/3' "$WORK/interrupted.out"; do sleep 0.05; done
kill -9 "$PID" 2>/dev/null || true
wait "$PID" 2>/dev/null || true
grep -q '^2/3' "$WORK/interrupted.out" || fail "the send finished before it could be stopped"
# The stop came before the last step left, so no pending send file is written.
[ ! -e "$HOME/.basalt/pending-$VAULT" ] || fail "a pending send file after a stop before the last step"
echo - > "$WORK/label"
# A step sent just before the stop can still land: wait until the fee address history stops changing.
history > "$WORK/settled.txt"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 2
  history > "$WORK/settling.txt"
  cmp -s "$WORK/settled.txt" "$WORK/settling.txt" && break
  mv "$WORK/settling.txt" "$WORK/settled.txt"
done
HELD=$((BEFORE - $(lamports "$FEE")))
comm -13 "$WORK/stop-before.txt" "$WORK/settled.txt" | sed '/^$/d' > "$WORK/send-stopped.sigs"
ROWS="$ROWS$(printf '%-28s %4s %10s %8s %8s' send-stopped '-' '-' '-' \
  "$(awk -v a="$start" -v b="$(now)" 'BEGIN { printf "%.1f", b - a }')")
"
echo "ok send-stopped (fee address holds $HELD lamports less)"
step guided-shows-deposit 0 sh -c "'$BASALT' ${NET[*]} < /dev/null"
grep -qF "Run ${HINT% new} reclaim to return it." "$WORK/guided-shows-deposit.out" || fail "waiting deposit not shown"
[ ! -s "$WORK/guided-shows-deposit.sigs" ] || fail "the guided start sent a transaction"
step reclaim 0 "$BASALT" "${NET[@]}" reclaim --yes --verbose
grep -q '^Returned ' "$WORK/reclaim.out" || fail "no deposit returned"
RECEIPT=$(grep -o '"receipt": "[^"]*"' "$WORK/reclaim.out" | cut -d'"' -f4)
[ -n "$RECEIPT" ] || fail "no receipt address in the reclaim output"
# The fee address after the return, computed from the metadata: fees charged, deposit paid, refund received.
CHARGED=0 DEPOSIT=0 REFUND=0
for sig in $(cat "$WORK/send-stopped.sigs"); do
  line=$(chain fee "$sig" "$RECEIPT") || fail "no metadata for $sig"
  read -r fee delta <<< "$line"
  CHARGED=$((CHARGED + fee)) DEPOSIT=$((DEPOSIT + delta))
done
for sig in $(cat "$WORK/reclaim.sigs"); do
  line=$(chain fee "$sig" "$RECEIPT") || fail "no metadata for $sig"
  read -r fee delta <<< "$line"
  CHARGED=$((CHARGED + fee)) REFUND=$((REFUND - delta))
done
[ "$DEPOSIT" -gt 0 ] && [ "$REFUND" = "$DEPOSIT" ] || fail "deposit $DEPOSIT, refund $REFUND"
EXPECTED=$((BEFORE - CHARGED - DEPOSIT + REFUND))
echo "fee address: $BEFORE before the stopped send; computed $EXPECTED = $BEFORE - $CHARGED fees - $DEPOSIT deposit + $REFUND refund"

# Back up, remove the keys, import them from the backup: same wallet address, same balances.
ASSETS_BEFORE=$("$BASALT" "${NET[@]}" assets 2>&1)
rm -rf "$WORK/backup" && mkdir "$WORK/backup"
cp -p "$HOME/.basalt/wallets/wallet-1.pem" "$WORK/backup/key.pem" && cp -p "$HOME/.basalt/fees.json" "$WORK/backup/fees.json"
rm -f "$HOME/.basalt/wallets/wallet-1.pem" "$HOME/.basalt/fees.json"
step import 0 "$BASALT" "${NET[@]}" import "$WORK/backup"
[ "$("$BASALT" "${NET[@]}" address)" = "$VAULT" ] || fail "another wallet address after the import"
[ "$("$BASALT" "${NET[@]}" assets 2>&1)" = "$ASSETS_BEFORE" ] || fail "other balances after the import"
step import-again 0 "$BASALT" "${NET[@]}" import "$WORK/backup"
[ "$(grep -c 'already here' "$WORK/import-again.out")" = 2 ] || fail "the second import did not find both keys in place"
rm -rf "$WORK/backup"

# Final balances, read at finalized commitment.
finalized() { chain call "$1" '["'"$2"'",{"commitment":"finalized"}]'; }
# final KIND ADDRESS EXPECTED: waits up to 60 s for the finalized SOL or token balance.
final() {
  local got=""
  for _ in $(seq 1 60); do
    if [ "$1" = sol ]; then got=$(field "$(finalized getBalance "$2")" value)
    else got=$(finalized getTokenAccountBalance "$2" | grep -o '"uiAmountString":"[^"]*"' | cut -d'"' -f4); fi
    [ "$got" = "$3" ] && { FINAL="$FINAL$(printf '%-6s %-44s %s' "$1" "$2" "$got")
"; return 0; }
    sleep 1
  done
  fail "finalized $1 balance of $2 is $got, expected $3"
}
FINAL=""
R1_FINAL=$SENT
# The stopped send pays R1 only if its last step landed.
[ "$NETWORK" = local ] || R1_FINAL=$(lamports "$R1")
final sol "$R1" "$R1_FINAL"
final sol "$R2" "$SENT"
final sol "$P1" "$PAY1"
final sol "$P2" "$PAY2"
final token "$DEST" 100
final token "$DEST22" 20
final token "$DESTF" 9.9
final sol "$FEE" "$EXPECTED"
finalized getAccountInfo "$SOURCE" | grep -q '"value":null' || fail "closed token account still open at finalized"
for _ in $(seq 1 60); do
  finalized getAccountInfo "$RECEIPT" | grep -q '"value":null' && break
  sleep 1
done
finalized getAccountInfo "$RECEIPT" | grep -q '"value":null' || fail "receipt $RECEIPT still open at finalized"
EARLY=$(sed -n 's/^.*arlier attempts\{0,1\} paid a fee: //p' "$WORK"/*.out | tr '\n' ' ')
[ -z "$EARLY" ] || echo "steps that ran too early and were sent again: $EARLY"
SIGNED=$(JOURNEY_MAY_FAIL="$(cat "$WORK/send-stopped.sigs") $EARLY" chain finalized $(cat "$WORK"/*.sigs)) ||
  fail "a listed transaction is not finalized without error"
FAILED_STOPPED=$(for sig in $(cat "$WORK/send-stopped.sigs"); do
  chain call getSignatureStatuses '[["'"$sig"'"],{"searchTransactionHistory":true}]' | grep -q '"err":null' || echo "$sig"; done)

if [ "$NETWORK" != local ]; then
  if [ "$NETWORK" = devnet ]; then
    # Stress: assets 15 times back to back, recording when the endpoint starts refusing and what the user sees.
    echo stress-assets > "$WORK/label"
    for i in $(seq 1 15); do
      a=$(now); code=0
      "$BASALT" "${NET[@]}" assets > "$WORK/stress-$i.out" 2>&1 || code=$?
      printf 'stress assets %2s exit %s %5.1f s %s\n' "$i" "$code" "$(awk -v a="$a" -v b="$(now)" 'BEGIN { print b - a }')" \
        "$(grep -m1 -i 'error' "$WORK/stress-$i.out" || true)" >> "$WORK/stress.txt"
    done
    echo - > "$WORK/label"
    cat "$WORK/stress.txt"
  fi
  # Everything that can return goes back to the funder: the wallet's SOL by a Basalt send as the last scenario.
  SIZE=$(chain call getAccountInfo '["'"$VAULT"'",{"encoding":"base64","commitment":"confirmed"}]' |
    python3 -I -c 'import base64,json,sys; v=json.load(sys.stdin)["result"]["value"]; print(len(base64.b64decode(v["data"][0])) if v else 81)')
  KEEP=$(rent "$SIZE")
  BACK=$(( $(lamports "$VAULT") - KEEP ))
  step send-back 0 "$BASALT" "${NET[@]}" send "$FUNDER" "$(awk -v l="$BACK" 'BEGIN { printf "%.9f", l / 1e9 }')" --yes
  [ "$(lamports "$VAULT")" = "$KEEP" ] || fail "the wallet kept $(lamports "$VAULT"), expected its rent $KEEP"
  chain finalized $(cat "$WORK/send-back.sigs") >/dev/null || fail "the send back is not finalized without error"
  [ ! -e "$HOME/.basalt/pending-$VAULT" ] || fail "the pending send file is still there after the send back"
  echo - > "$WORK/label"
  for name in r1 r2 p1 p2; do
    [ "$(lamports "$(solana-keygen pubkey "$WORK/$name.json")")" = 0 ] ||
      sol transfer --from "$WORK/$name.json" "$FUNDER" ALL --allow-unfunded-recipient >/dev/null
  done
  # recipients' token accounts: withheld fees out, tokens burned, accounts closed; then the Token-2022 mints.
  spl withdraw-withheld-tokens "$DESTF" "$DESTF" --withdraw-withheld-authority "$FP" >/dev/null
  for pair in "r3 $DEST" "r4 $DEST22" "r5 $DESTF"; do
    set -- $pair
    spl burn "$2" ALL --owner "$WORK/$1.json" >/dev/null
    spl close --address "$2" --owner "$WORK/$1.json" --recipient "$FUNDER" >/dev/null
  done
  spl close-mint "$MINT22" --close-authority "$FP" --recipient "$FUNDER" >/dev/null
  spl close-mint "$MINTF" --close-authority "$FP" --recipient "$FUNDER" >/dev/null
  sol transfer --keypair "$HOME/.basalt/fees.json" "$FUNDER" ALL --allow-unfunded-recipient >/dev/null
  for account in "$DEST" "$DEST22" "$DESTF" "$MINT22" "$MINTF" "$FEE"; do
    [ "$(chain call getAccountInfo '["'"$account"'",{"commitment":"confirmed"}]' | grep -c '"value":null')" = 1 ] ||
      fail "$account still open after the cleanup"
  done
  FUNDER_END=$(lamports "$FUNDER")
  history "$FUNDER" > "$WORK/funder-after.txt"
  comm -13 "$WORK/funder-before.txt" "$WORK/funder-after.txt" | sed '/^$/d' > "$WORK/funder.list"
  { for f in "$WORK"/*.sigs; do sed "s|^|$(basename "$f" .sigs) |" "$f"; done
    sed 's/^/funder /' "$WORK/funder.list"; } > "$WORK/signatures.txt"
fi

printf '\nbinary sha256 %s\n' "$(shasum -a 256 "$BASALT" | cut -d' ' -f1)"
printf '%-28s %4s %10s %8s %8s\n' step txs CU fees seconds
printf '%s' "$ROWS"
printf '\nfinalized balances\n%s' "$FINAL"
printf '\nfee address read %s, computed %s\n' "$(field "$(finalized getBalance "$FEE")" value)" "$EXPECTED"
printf '%s listed signatures finalized, without error except the stopped send: %s\nreceipt %s absent at finalized\n' \
  "$SIGNED" "${FAILED_STOPPED:-none failed}" "$RECEIPT"
if [ "$NETWORK" != local ]; then
  printf '\nwallet %s keeps %s lamports (its account rent); funder %s: %s before, %s after, %s lamports not back\n' \
    "$VAULT" "$KEEP" "$FUNDER" "$FUNDER_START" "$FUNDER_END" "$((FUNDER_START - FUNDER_END))"
  printf 'addresses: wallet %s fee key %s mints %s %s %s recipients %s %s %s %s %s %s %s\n' "$VAULT" "$FEE" "$MINT" \
    "$MINT22" "$MINTF" "$R1" "$R2" "$R3" "$R4" "$R5" "$P1" "$P2"
  echo "signatures: $WORK/signatures.txt ($(wc -l < "$WORK/signatures.txt" | tr -d ' '))"
  echo
  netpy report "$WORK/relay.jsonl"
fi
