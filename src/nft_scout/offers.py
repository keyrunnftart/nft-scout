"""Offers on works that are NOT listed (26 Nov 2026).

bids.py only watches listings the wallet made, so an offer on an unlisted work never pinged: Prana (SuperRare Infinite
Loops #4) got a 0.02 ETH SuperRare offer on 25 Nov 22:30 UTC with no ping. Here every offer event on the known offer
venues is read by NFT contract (an indexed topic), for every contract that holds the wallet's work:
  - contracts of the collections the wallet created (OpenSea creator collections + config my_contracts),
  - shared platform contracts the wallet minted on (only its own token ids there),
  - config "offer_contracts" (e.g. collab collections owned by someone else: all their tokens count).
OpenSea offers are off-chain and are pinged by wallet._os_pings; objkt offers by wallet._tz_pings."""

from __future__ import annotations

from . import bids, chain
from .analyze import log

# venue -> how its offer event is laid out. Add a venue here when a marketplace takes offers on unlisted works on-chain.
VENUES = {
    "ethereum": [
        {"name": "SuperRare", "address": "0x6d7c44773c52d396f43c2d511b81aa168e9a7a42",
         # OfferPlaced(address indexed originContract, address indexed bidder, address indexed currency, uint256 amount, uint256 tokenId, bool convertible)
         "topic0": "0xacbe96367816f728b84abf006ca777225b704072592132845e9a3dbd7b023691",
         "contract_topic": 1, "bidder_topic": 2, "amount_word": 0, "token_word": 1,
         "url": "https://superrare.com/artwork/eth/{c}/{t}"},
    ],
}
CHUNK, MAX_BACK = 5000, 7200
ZERO_ADDR = "0x" + "0" * 40


def _topic(addr: str) -> str:
    return "0x" + "0" * 24 + addr.lower()[2:]


def check(wallet: str, st: dict, own: set[str], shared_tokens: set[tuple[str, str]], extra: set[str],
          min_eth: float = 0) -> list[tuple[str, str, str, str]]:
    """own: contracts whose every token is the wallet's (or a collab it watches); shared_tokens: (contract, id) on shared contracts."""
    out = []
    for ch, venues in VENUES.items():
        cur = st.setdefault("offers", {}).get(ch)
        head = int(chain.call(ch, "eth_blockNumber", []), 16)
        whole = {c.lower() for c in own | extra}
        shared = {c for c, _ in shared_tokens}
        contracts = sorted((whole | shared) - {ZERO_ADDR})
        if cur is None:
            st["offers"][ch] = head          # first run: start now
            continue
        for v in venues:
            for i in range(0, len(contracts), 20):
                part = [_topic(c) for c in contracts[i:i + 20]]
                topics: list = [v["topic0"]] + [None] * (v["contract_topic"] - 1) + [part]
                for start in range(max(cur + 1, head - MAX_BACK), head + 1, CHUNK):
                    end = min(head, start + CHUNK - 1)
                    for lg in chain.call(ch, "eth_getLogs", [{"address": v["address"], "topics": topics,
                                                              "fromBlock": hex(start), "toBlock": hex(end)}]) or []:
                        c = "0x" + lg["topics"][v["contract_topic"]][-40:]
                        w = bids._words(lg["data"])
                        tid, amt = int(w[v["token_word"]], 16), int(w[v["amount_word"]], 16) / 1e18
                        if c not in whole and (c, str(tid)) not in shared_tokens:
                            continue                 # someone else's work on a shared contract
                        bidder = "0x" + lg["topics"][v["bidder_topic"]][-40:]
                        if bidder == wallet or amt < min_eth:
                            continue
                        name, _ = bids._label(ch, c, tid)
                        out.append((f"offer:{ch}:{lg['transactionHash']}:{int(str(lg['logIndex']), 0)}",
                                    f"new offer: {name or f'{c[:8]}… #{tid}'}",
                                    f"{amt:g} ETH · {v['name']} offer · {ch}\nfrom {bidder[:6]}…{bidder[-4:]}",
                                    v["url"].format(c=c, t=tid)))
        st["offers"][ch] = head
    log(f"offers: {sum(len(v) for v in VENUES.values())} venues, cursor {st.get('offers')}", public=True)
    return out
