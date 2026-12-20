"""The readout verifier pin, and the earlier pins whose recorded evidence stays valid.

`readout_overlay.VERIFIER_PIN` is the checkout a NEW measured verification compiles in, and `rule_fingerprint()` (the
sha256 of `readout_overlay.py`) is the `ruleSha256` that evidence carries. Moving the pin moves both, and every measured
receipt archived before the move names the earlier pair. Those receipts are already verified and published, so the
publisher must keep accepting them as STORED evidence -- and must never accept the earlier pair for a new verification.

THE RULE (`recorded-readout-evidence-v1`): a measured readout evidence object is admitted when it equals the evidence
re-derived HERE at the current pin (the ordinary case), or when ALL of these hold:

  1. its (verifierPin, ruleSha256) is a pair in `RECORDED_READOUT_PAIRS` (an unknown pair is refused, exactly as before);
  2. it is offered as stored evidence -- a receipt the publisher did not just produce (`stored=True`); a verification
     made in this run names the current pair or is refused;
  3. its canonical sha256 is in `RECORDED_READOUT_EVIDENCE`: one of the measured evidence objects archived on
     `submission-results` under that pair up to `RECORDED_SNAPSHOT` (a closed list, read offline), so no other receipt
     can claim the earlier pair;
  4. with its pair replaced by the current one it equals the re-derived evidence, field for field: same compiled
     document, same policy, same source, same rule -- only the pin label differs.

The stored evidence is then returned unchanged, so a stored receipt is priced and published with the pair it was
recorded under, byte for byte as before the move. Nothing else is relaxed: every other gate runs as for a new receipt.

This module is not `readout_overlay.py` on purpose: editing that file rotates the published `ruleSha256`.
"""
from __future__ import annotations

from hashlib import sha256
from typing import Any, Dict, Optional, Tuple

from . import readout_overlay
from .canon import canonical_json

RULE = "recorded-readout-evidence-v1"
#: The pairs measured evidence was recorded under before the current pin, with what recorded them.
RECORDED_READOUT_PAIRS: Dict[Tuple[str, str], str] = {
    ("3a2b878c7e6194e182e10ad9bc06dec90e027a06",
     "892db5df3fba435e93509499862f804dc95d65faaa21aace116775f735f70903"):
        "the operational pin before the comparator integration (ForShor 3a2b878); the measured receipts archived on submission-results",
    ("ca934108f733b51cd5c5098cb131074c346cf6ca",
     "ea5949aadea3fde89a0904f412396a14f1192ebc3d3da1e145588a590564ec38"):
        "the operational pin before the PhaseProduct leaf (ForShor ca93410); the measured receipts archived on submission-results",
    ("3ed5646037137fe27be2c25c07d350c784424fb1",
     "f3092cf75699273d750a4f930787a158a1d097ccf38db754f7e6f048c399b604"):
        "the operational pin before the move to ForShor 99f671f (ForShor 3ed5646); the measured receipts archived on submission-results",
    ("99f671f8f1d08b25c78e2b51b736c3524e3f9998",
     "bce6ca07cc9388898f047ec62a42df3ab3abcb5862a74548274a97908d119994"):
        "the operational pin before the move to ForShor 624ea86 (ForShor 99f671f); the measured receipts archived on submission-results",
    ("624ea86ce73cf508fa0906be05190beb9d5f8570",
     "85b9e94cc62b15e6c1e135d0556bff4844347ab5998529d6469c4d323abd734f"):
        "the operational pin before the move to ForShor b5f9485 (ForShor 624ea86); the measured receipts archived on submission-results",
    ("b5f9485a850a89c046c5c73a21929c4d4a000a2b",
     "ac8417a2e9bdb22fe477d83ef05714c27252cfee575735afef4e101168998af2"):
        "the operational pin before the move to ForShor ef6ae76 (ForShor b5f9485); the measured receipts archived on submission-results",
    ("ef6ae76d97062a3e91202e2aa4d1173ac68892d0",
     "d766cdf7856f12caf763ae49bf12929bd11a260ca7b105cb3636fc766694e512"):
        "operational pin before the ancilla-free arithmetic release; archived evidence only",
    ("183ae1cec4b2fc27a1a115dcbf8b2b74638e8cc2",
     "88ee5a27a7b4cdcdf2456770453d9c8e45024b57003b61cf173634d00b26b2ab"):
        "operational pin before the windowed order-finding release (ForShor 183ae1c); archived evidence only",
}
#: The first recorded pin: the only one whose receipts were published with design rule labels older than the current ones.
FIRST_RECORDED_PIN = "3a2b878c7e6194e182e10ad9bc06dec90e027a06"
#: The `submission-results` commit the ledger below was read from (every measured receipt archived up to and including
#: it). A receipt archived under a recorded pair after this snapshot is refused (`RECORDED_ONLY`) until it is appended.
RECORDED_SNAPSHOT = "5d48a396a5dfc07dae0ef6b1ac73699f9f6b1dad"
#: sha256 of `canonical_json` of every measured readout evidence object archived under a recorded pair
#: (`origin/submission-results`, `results/policy-submissions/<head>/verification.json`). Append-only, one block per
#: snapshot read.
RECORDED_READOUT_EVIDENCE = frozenset({
    # 9904f4a: 9 heads, 8 objects (0082340d98c6 and 5fd97dc2a202 carry the same source and document)
    "45d5d241b8e3d8f207fde310b34b3b2d6eb538056e6f605864cd506417096568",  # 0082340d98c6, 5fd97dc2a202
    "5fcea3e451e737ec9e8eda0bcd6dca1195fe6378f0c3471ef67700806da21910",  # 5ffcee408e77
    "758da98d81c35c7d37bf3213d50a6cfad97d1a5692edc9838a9f040607656719",  # b3438c236c9f
    "8af52c0b89355c391be21b9c147200fc0783645627100ad086845ab1f7acd3e6",  # f00353fd7fa1
    "9aacec34df8f855fcc16ed48c1ee282abf440c2f828546135507ff04ed86d6e8",  # 7ad16dbe4eaf
    "b4bdc9fcf2536d806f14a63d0b1225d91d763088b37fe5a155aa50c9cd5a7be8",  # ae4764955c89
    "c83c056a9195fbb262ea687c4c1a8f067ec4118585e5f894852390e26e631a1f",  # 478d40b1e174
    "d75e19ad0adbdd0952186a2995e957b1c01ef4f88d5042462d4a801d209db8e8",  # fa406b341212
    # 9904f4a..86b6457 (PRs #163-#181): 12 heads, 12 objects
    "1f260c1506167088265915b3cff11c4c67dbdeb9fc1582d748d976dd67f674ac",  # c479c1f7db79
    "e9b3e46bde5d34c317ecc9f55c784fbe93efe0a868cbe0a6d519307b0cda42dc",  # 5e80c115160c
    "ec72a10cd8bb513d09739f42a0935fee42928e65eef5a53a3c706f83610eb95b",  # 150b4f2a2ad9
    "9d3d3601f894b76a42aae0a029ce876b37aa0b3af7a4d99a5f7877f978414724",  # d19275a105b5
    "ad760822e2041129cfe5830b93b6f7f1608ed5dfe820484e8ab33b0b94133a47",  # db8bddb0dbb9
    "e9536dd9f8e84fbceef3b9d44bdc345d6ce48667735e9e15825f56b406773c67",  # 7ddd6d07de6e
    "a4b80b4f65ad29fc73e2b83299a3a5db4ea3e5265910cecb618cefbc3bf12178",  # 3e7e0da94aa2
    "8e068c3abae4092c59354f9faf024eb6a2196c770c5c4a6f2d548ca0476480c4",  # c08f4080a718
    "2f773c949d47743fbfb8a1a9bf5ca2aa777449a40c8bbebe54661cb9cdf841ad",  # 7c66de5758a6
    "600e1a2441582c0208c7b08d139baf5a153af35f145e5190e504a1e0844a96f9",  # f9addc6ff541
    "47ff02100be515174f1180ec3621a7c6321c3edc3f8711d270c63e5db12d5af9",  # b008b4bbaad0
    "1913b245fcbb4665c1a2dab79d5995cb7a4882e2a6224d5e7135d92da6dcf6c1",  # 0e578e269f75
    # 1eb9222: the receipts archived under the ca93410 pair (verifierPin ca93410, ruleSha256 ea5949aa): 22 objects
    "05fe938b19b3af8f33fc1132c01257a536c8de8ecd3987e199ea78aceb9bdc1f",  # 820fad6d926e
    "0f54b5bdbf88c43f030d389283b27115313a19b3e8e056fa07a3be053c2460a7",  # 25b65f77e14b
    "123191df791ce727e51722fbeefbbafa7fdb584f48d2d514737c8f34a341544e",  # bb7209477dcc
    "1b8b1b86d65806ef71a426a3ff67199dbc49e03d97df97ebc38f1763dd8ac389",  # 3a6dbfc30c04
    "3867e4bc846f954609cdfa08a7c20da660538d4cbe1f9033d2a9a356fae13c9a",  # 333f22039cb0
    "3f3527ed635579a97c07ab3643c7c85140ed14a100c7a7ea55496ea1583227d3",  # b0e25da72356
    "5455f9596e990a7a5404d53e13343e3a7109d72fc3b53e7e9fe857155666d7d1",  # 32c5b0ff1610
    "58e4cf6a3f8869e004969f3c69aae4e4cb2ad83ec6191154d3d4d2119ce54316",  # 70db0e1331d6
    "660cff2bc1f569b52862c26246a77a7a0dabac477af07a594d027a93f53063ca",  # 0c66da0ff1b4
    "73e52492648f828b747fedad651df2dff024977420e19cf6f3d5a09b55600ffc",  # f14e9b392bf8
    "77cfb29a1ea657edaef8d6cbe9f75e85da0819deac1c221d55a9160c528a9301",  # 2f4202db8069
    "7900c33d82b43578c57e871e673a75922b91c48b48f4ea2ab21c60135494dc50",  # a9585a93fbe7
    "83d3957a9e01a675f97b0fdaa3a82b5e44dce6f59f4c9bab03b1d9e501bf5ad7",  # bc17694908da
    "854b05660f5abd98e00757451ba8f9a86198c590f2ef7fe0523bfce0aa58eca4",  # d3f7998f3fa2
    "9eeae8003a06d78366a0da0941ae4a33864533a8a3d852cc82aeb6f3fdbc9cf2",  # 26a0299e434d
    "a1615956546169311559b3438f259d4c6eb888a68d5b64a6136be7a4ff8f3534",  # 7584483bdb7d
    "bbe6137a1d8664b9c22aa7fae16a0320602d915f1b0287381e0a2fe9472696ae",  # 720b3c4f49ab
    "be70bde9d3eea4e0dfa3847f1b063ba72e7156a4e0c87ee232ad1a8f0f221742",  # dac385b71c86
    "d0b93075af25996d933cdbb60e21497b2cac8f70f2d0a4c10b9eab2e015471fa",  # 62552e72dec9
    "d879829117bb2003a0a2812518c6a005f42a5d4fc8e8f70879c8565cc8b692bf",  # fed00ee0367c
    "e6c7e37a68d636c55afd3133661f82a9aef4c5d84e07dbd3b067ef0f00de67c8",  # 6e02e89ea580
    "f8279b2d4ae107dd80080dc52844a1c92ded745aa3bccc2c638452448562e379",  # e1ed3aeb15d8
    # 63859d5: three more receipts under the ca93410 pair, and the first under the 3ed5646 pair (verifierPin 3ed5646, ruleSha256 f3092cf7)
    "4471fc804b2118f5dedac448a1413f194e0e4f2677901bcb218a97b40f62bba7",  # a91ca5b3b002
    "b4339981631ef7a25a306356d7f309df7e4b1b3fce078a4bee05ce2b2966bf10",  # 18098dbdf599
    "5722c519aa93b35904fb25e25f619b3f3bef984fbe395944dd1da8d34e8a7670",  # 5ed7f5ff394d
    "a330ec1437342892b3b51c1cad795225b2fab4444bb9c5c2fa8ef461ae14ea8e",  # ba60020e8b9c
    # b08fef7: the receipts archived under the 99f671f pair (verifierPin 99f671f, ruleSha256 bce6ca07): 4 objects
    "1ed74969088261c786244f9fa1e1d63f7d324309ef21c96c9cbaf1bb6c68bbd8",  # ea6334360fd3
    "52e051936b19783c88bc5c13a0632c901f5cf082545e8e56d5b7040f6116a1dc",  # eed3c2997737
    "92391a8007f252c93019f9c6a119719fd7df02469a52d4a5da42964e55dfbc08",  # c1c4539ed217
    "c564f37686bb35b0d392cb081807cb62f8b1511617e65a083858fc197c488a1c",  # f5c648f51086
    # 8744e77: the receipts archived under the 624ea86 pair (verifierPin 624ea86, ruleSha256 85b9e94c): 1 object
    "02cffa1085ac28af4b4da541253f1f978061832ccae2304d27b41b9acea1080f",  # cd970da5fc50
    # cd12b84: the receipts archived under the b5f9485 pair (verifierPin b5f9485, ruleSha256 ac8417a2): 2 objects
    "766840f53516c7e8448b7da55e0f46242e415dc0211105c19d8a948bc28a90bc",  # a6c11c7e3091
    "9ef118051f263d1f56ee64c8f3d0c298f70dc641f01ec6e237a35655a6fba125",  # e90b15ac5141
    # a2d62f3: measured receipts at ef6ae76
    "010d0773633e9c50a8da3a2692e91661b81e26010046d66960b4dfa71f6e2860",  # 5a8035f39bff
    "046fb35b7abdedc0f4429ebb76247ac5a947d7e2094082fdf25427b33545b5fd",  # 9e05756d86ae
    "114f7f7cb55c9695483e421d1392f0fb4621e017e345a07220b714830c6b488d",  # ac5e8012913a
    "489747321eb940f2c52c97195c182d4a2c1abc7788191649e50dae18368a964e",  # 181bc22e0043
    "4c709931180b8272abff594607667c84d709e306e411adc333f6a20de482c5b2",  # 716f5c620ce8
    "5e6e305cc71ae714a32be82db3ba8546affb4abffa53b1ed980d74eb743a8b68",  # b23a52ccfc7e
    "5eaf292d2b476c761da86f9c151f5c691e28dcf80c19f1245c6aa15082723672",  # 0575d97061b2
    "646bbc7a4490322aeb0f2f33032879301c9fa9d360632851b3e02cda7be8a6f6",  # 1b472b33e47c
    "68c2af54ff0d72b97fe217e6ba6344baa64c3dcb1de65a845d395f8639c50c23",  # 67efa23b13ee
    "6938e4238e530f404fa501d4e53e1ebb920aef16bd9660f1a8fcb07a6eaae4bf",  # 7957c3d61d8e
    "6f21e723a154779f2c448bfd0184de9a4f7c9ecd55d9aa8fbe783f680e91ebe1",  # 021293e25f47, b674aa63896e
    "7602fa742589f7c9bbb60bd46d0475a8c40fc96fadc75e02b64c64a713dadef6",  # c15914f4a9da
    "77b5e8bdab1e872efc3268bfd5c5bc1ff71311d4355969bd327c04c3626b0d9a",  # 69369649e421
    "82f5477baea0d0e1684c0667baf365cc33f7849676a96cfc832b61658b04a53e",  # 191c1b377576
    "98904d88ef4ffe8a405f75dddb27e519dcf664ad45959144545ca88537415d48",  # b889b62a29e5
    "c015e11754c2839e925534ffe0a628b089fa0e9cf49be84fa8703c1626c9eec4",  # f728dcbe71e0
    "d88a72c93a738a11d0cf2f1a9aa9834920637ba0e7b8fc8eb1551eaec2407dda",  # e036a1e19f57
    "eb30dc5ce9146149dc34ccee7986f1af725fad04bf7aac61f4cf243cfb640b1d",  # 02f1327c7c76
    "efa19ed151c472c3d5cc1e92056faa172ff892d826e466e1747f5f8923c0f0d2",  # d6c41b856607
    "f010347deaf0fc17ba992756de456a6304d52e198865ed172bd2382d3beaa4d9",  # 927883f40279
    "f07041f54c9e8e5788716ceeecd970bb22cd7eabd44189baaa28616e46069e2c",  # 12562be11e75
    # 5d48a39: measured receipts at 183ae1c
    "f4d2bb867a1757a53a8e8cc5fd25429eedca38e48305a3e5117af68586e5d7d3",  # 5da48315879e
})
#: The refusal for evidence that binds neither the current verifier nor a recorded one (the standing message).
NOT_BOUND = "the qualified readout evidence does not bind this source and this verifier"
#: The refusal for the recorded pair offered by a verification made now, or by evidence that was never archived.
RECORDED_ONLY = ("the qualified readout evidence names a recorded earlier verifier pin, which is accepted only for a "
                 "measured receipt archived under it, never for a new verification")


def current_pair() -> Tuple[str, str]:
    return readout_overlay.VERIFIER_PIN, readout_overlay.rule_fingerprint()


def pair_of(evidence: Any) -> Optional[Tuple[Any, Any]]:
    return (evidence.get("verifierPin"), evidence.get("ruleSha256")) if isinstance(evidence, dict) else None


def is_recorded(evidence: Any) -> bool:
    """Whether `evidence` names a recorded earlier pair (not whether it is admitted: see `admit`)."""
    return pair_of(evidence) in RECORDED_READOUT_PAIRS


#: The QFT design rule and the composed readout rule, each with the rule-file sha256, as every receipt recorded under a
#: recorded pair was published with them. The catalytic phase-product step moved both labels and both files' bytes, and
#: no number: a stored receipt republishes with these original values, a freshly priced design carries the current ones.
RECORDED_DESIGN_RULES: Dict[str, Tuple[str, str]] = {
    "qft": ("qft-design-axis-v4", "bd0a5b1fbccf408f16a388389ae7928d6201de69a6d46d40eed38af2dd29f465"),
    "composed": ("readout-qft-compose-v3", "1ade694346e2954fdecc22bc552d7886f14a97644f14750b368759a17e71f879"),
}
#: Which recorded pins those labels belong to. A pin that is not here was published with the design rules the current files
#: carry (the files did not change after it), so its receipts keep the current labels and `as_recorded_design` is the identity.
RECORDED_DESIGN_RULES_PINS = frozenset({FIRST_RECORDED_PIN})
#: Why a stored receipt's view cannot be given its recorded design labels.
NOT_RECORDED_DESIGN = ("a stored receipt recorded under an earlier verifier pin cannot carry a catalytic phase-product step: "
                       "no publisher before the step priced one")


def as_recorded_design(views: Any, pin: str = FIRST_RECORDED_PIN) -> Any:
    """`views` (a stored receipt's priced views) with the design rule labels it was published under, for a receipt recorded
    under `pin`: the identity for a pin published with the current design rules (`RECORDED_DESIGN_RULES_PINS`).

    Exactly four values are mapped back: the current QFT design and composed readout rule ids and their rule-file sha256
    (`RECORDED_DESIGN_RULES`). Everything else, every number included, is untouched; the views are priced by the current
    rules, which price a design without phase-product steps exactly as the recorded ones did. A view that carries
    phase-product steps is refused (`NOT_RECORDED_DESIGN`) rather than relabelled."""
    from . import qft_overlay, readout_qft_overlay
    if pin not in RECORDED_DESIGN_RULES_PINS:
        return views
    back = {qft_overlay.RULE: RECORDED_DESIGN_RULES["qft"][0],
            qft_overlay.rule_fingerprint(): RECORDED_DESIGN_RULES["qft"][1],
            readout_qft_overlay.RULE: RECORDED_DESIGN_RULES["composed"][0],
            readout_qft_overlay.rule_fingerprint(): RECORDED_DESIGN_RULES["composed"][1]}

    def walk(o):
        if isinstance(o, dict):
            if o.get("phaseSteps"):
                raise ValueError(NOT_RECORDED_DESIGN)
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return back.get(o, o) if isinstance(o, str) else o
    return walk(views)


def evidence_sha256(evidence: Dict[str, Any]) -> str:
    return sha256(canonical_json(evidence).encode()).hexdigest()


def admit(stored: Any, derived: Dict[str, Any], *, stored_evidence: bool) -> Dict[str, Any]:
    """`stored` if it is admitted against `derived` (the evidence `bind_compiled_readout` re-derived at the current pin)
    under the rule above; raises `ValueError` otherwise (`NOT_BOUND` or `RECORDED_ONLY`)."""
    if stored == derived:
        return stored
    if not is_recorded(stored) or pair_of(derived) != current_pair():
        raise ValueError(NOT_BOUND)
    if not stored_evidence or evidence_sha256(stored) not in RECORDED_READOUT_EVIDENCE:
        raise ValueError(RECORDED_ONLY)
    if {**stored, "verifierPin": derived["verifierPin"], "ruleSha256": derived["ruleSha256"]} != derived:
        raise ValueError(NOT_BOUND)
    return stored
