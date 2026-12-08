"""Solana wallet watch (mallow and any other Solana venue), added 8 Dec 2026.

Public RPC only (SOL_RPC_URL overrides api.mainnet-beta), cursors in data/wallet_state.json["sol"]:
- Own Metaplex Core assets: config `sol_assets` plus any asset the wallet creates (found from its CreateV2 txs).
  A tx on an asset that the wallet did not sign is someone else acting on it: a bid, a buy, an auction settle.
- The wallet itself: SOL arriving in a tx the wallet did not sign (sale proceeds, settlements, edition mints,
  royalties). Dust below `min_sol` (spam airdrops) is ignored.
The first run only sets cursors, nothing is replayed."""

from __future__ import annotations

import os

import httpx

CORE = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d"   # Metaplex Core program
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _rpc(method: str, params: list):
    url = os.environ.get("SOL_RPC_URL") or "https://api.mainnet-beta.solana.com"
    r = httpx.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=30)
    r.raise_for_status()
    j = r.json()
    if "error" in j:
        raise RuntimeError(f"solana {method}: {j['error']}")
    return j["result"]


def _sigs(addr: str, until: str | None) -> list[dict]:
    """New signatures on addr, oldest first (newest only, when there is no cursor yet)."""
    if until is None:
        return _rpc("getSignaturesForAddress", [addr, {"limit": 1}])
    return list(reversed(_rpc("getSignaturesForAddress", [addr, {"limit": 100, "until": until}])))


def _tx(sig: str) -> dict:
    return _rpc("getTransaction", [sig, {"maxSupportedTransactionVersion": 0, "encoding": "jsonParsed"}])


def _keys(tx: dict) -> list[dict]:
    return tx["transaction"]["message"]["accountKeys"]


def _instr(tx: dict) -> list[str]:
    return [l.split("Instruction: ", 1)[1] for l in (tx["meta"].get("logMessages") or []) if "Instruction: " in l]


def _delta(tx: dict, addr: str) -> float:
    ks = [k["pubkey"] for k in _keys(tx)]
    if addr not in ks:
        return 0.0
    i = ks.index(addr)
    return (tx["meta"]["postBalances"][i] - tx["meta"]["preBalances"][i]) / 1e9


def _b58(b: bytes) -> str:
    n, s = int.from_bytes(b, "big"), ""
    while n:
        n, r = divmod(n, 58)
        s = B58[r] + s
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + s


def _core_name(asset: str) -> str | None:
    """Name of a Core asset (None when the account is not a Core asset)."""
    import base64
    v = _rpc("getAccountInfo", [asset, {"encoding": "base64"}])
    v = v and v.get("value")
    if not v or v.get("owner") != CORE:
        return None
    b = base64.b64decode(v["data"][0])
    o = 34 + (32 if b[33] in (1, 2) else 0)          # key, owner, update authority (type + optional address)
    n = int.from_bytes(b[o:o + 4], "little")
    return b[o + 4:o + 4 + n].decode("utf-8", "replace")


def _kind(ins: list[str]) -> str:
    s = " ".join(ins).lower()
    if "bid" in s:
        return "new bid"
    if any(k in s for k in ("buy", "settle", "accept", "claim", "purchase", "fill")):
        return "sold"
    if "offer" in s:
        return "new offer"
    return "activity"


def check(wallet: str, st: dict, assets: list[dict], min_sol: float = 0.01) -> list[tuple[str, str, str, str]]:
    """Pings (key, title, text, click) for one tick; updates st["sol"] in place."""
    s = st.setdefault("sol", {})
    cur = s.setdefault("cursors", {})
    known = s.setdefault("assets", {})                 # mint -> name, learned from the wallet's own CreateV2 txs
    for a in assets:
        known.setdefault(a["mint"], a.get("label") or a["mint"][:6])
    out: list[tuple[str, str, str, str]] = []

    # 1) the wallet: new own assets + SOL arriving from txs the wallet did not sign
    for x in _sigs(wallet, cur.get(wallet)):
        sig = x["signature"]
        if wallet in cur and not x.get("err"):
            tx = _tx(sig)
            if tx:
                signers = [k["pubkey"] for k in _keys(tx) if k.get("signer")]
                ins = _instr(tx)
                if wallet in signers and any(i.startswith("CreateV2") for i in ins):
                    for k in signers:
                        if k != wallet and k not in known:
                            nm = _core_name(k)
                            if nm is not None:
                                known[k] = nm
                d = _delta(tx, wallet)
                if wallet not in signers and d >= min_sol:
                    out.append((f"sol:{sig}", f"SOL received: +{d:g} SOL",
                                f"{_kind(ins) if ins else 'transfer'} · solana ({', '.join(ins[:3]) or 'no program log'})",
                                f"https://solscan.io/tx/{sig}"))
        cur[wallet] = sig

    # 2) own assets: anything someone else signs on them (bids, buys, settles)
    for mint, name in known.items():
        for x in _sigs(mint, cur.get(mint)):
            sig = x["signature"]
            if mint in cur and not x.get("err"):
                tx = _tx(sig)
                if tx:
                    signers = [k["pubkey"] for k in _keys(tx) if k.get("signer")]
                    if wallet not in signers:
                        ins = _instr(tx)
                        paid = -_delta(tx, signers[0]) if signers else 0.0
                        if _kind(ins) == "activity" and paid < 0.001:
                            cur[mint] = sig      # fee-only touch with nothing recognisable (indexers, spam): no ping
                            continue
                        out.insert(0, (f"sol:{sig}", f"{_kind(ins)}: {name}",
                                       f"{paid:g} SOL moved by {signers[0][:4]}…{signers[0][-4:]} · solana ({', '.join(ins[:3]) or 'no program log'})"
                                       if signers else f"solana ({', '.join(ins[:3])})",
                                       f"https://solscan.io/tx/{sig}"))
            cur[mint] = sig
    return out
