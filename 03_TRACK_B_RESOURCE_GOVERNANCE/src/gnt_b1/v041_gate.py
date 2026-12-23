"""Fail closed on a changed document, contract, implementation, test or RNG registry."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import platform
import re

from .v041_rng import RNG_SHA, registry

ROOT = Path(__file__).resolve().parents[2]
SEAL_FILE = ROOT / "configs/v041_prerun_seal.json"
AUDIT = "00_GOVERNANCE/reviews/B1_V04_B01_CLOSURE_AUDIT_2026-12-22.md"
AUDIT_SHA = "c563efe94e0f8ae00f5846da29cc4e4616581ac805495d59162131c343330a98"
CONTRACT = "W1_V04_NEIGHBOR_COMPARISON_CONTRACT_v0.1.md"
BOUND = {
    "RESEARCH_SPEC_B1_v0.4_DESIGN_GATE.md":
        "737ab4cbec78b18182e01bc658c84037e3269559aa3fbd19b9c16d6a1ce4bfc5",
    CONTRACT: "198d8ae1e30c724059d4a904c7ae87e53d7861c1eace9792d64cd36b4a27e02f",
    "RESEARCH_SPEC_B1_v0.4.1_B01_CLOSED.md":
        "7db6412cccbe07f0dbdf8ce6cf984c76391a34f80e6ece51823deae6bb16337e",
}
FIELDS = ("比较对象及范围", "旧状态及映射", "任务、信息、策略和动作对应", "允许参数与校准",
          "固定条件预测", "裁决分类及处理", "证据边界")
ROWS = {"1": ("R07", "尚可区分"), "2a": ("R08", "尚可区分"), "2b": ("R08", "INCOMPARABLE"),
        "3a": ("C02", "ABSORBABLE"), "3b": ("C02", "INCOMPARABLE"),
        "4": ("e00", "尚可区分"), "5": ("既有覆盖", "INCOMPARABLE")}
DECIDING = ("1", "2a", "4")
ORDER = ("启动前", "有效性优先", "仅作一次合取判断", "失败即停止", "全部满足也仅提交复核")


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def contract_check(text):
    table, order = text.split("## 3　§6.3 唯一判读顺序\n")
    parts = table.split("### Row ")[1:]
    require(tuple(p.split()[0] for p in parts) == tuple(ROWS), "Contract row set/order")
    deciding = []
    for part in parts:
        label, _, body = part.partition("\n")
        key = label.split()[0]
        cells = re.findall(r"^\| ([^|]+?) \| (.+?) \|$", body, flags=re.M)[1:]
        require(tuple(k for k, _ in cells) == FIELDS and all(v.strip() for _, v in cells),
                f"Row {key} missing a frozen field")
        role, treatment = ROWS[key]
        require(role in label and treatment in dict(cells)[FIELDS[5]], f"Wrong Row {key} ruling")
        if treatment == "尚可区分":
            deciding.append(key)
    require(tuple(deciding) == DECIDING and "只有 Row 1、2a、4 可裁决" in order,
            "Changed adjudication scope")
    require(re.findall(r"^\d\. \*\*(.+?)。\*\*", order, flags=re.M) == list(ORDER),
            "Changed adjudication sequence")
    return tuple(deciding)


def verify_bindings(root=ROOT):
    hashes = {name: digest(root / name) for name in BOUND}
    require(hashes == BOUND, "§7.6 signed SHA256 mismatch")
    signature = root.parent / AUDIT
    require(digest(signature) == AUDIT_SHA, "Unrecognized final signature")
    report = signature.read_text(encoding="utf8")
    require(all(f"| {n} | {h} |" in report for n, h in hashes.items()),
            "Version not in signed §3.2")
    contract_check((root / CONTRACT).read_text(encoding="utf8"))
    return hashes


def sources():
    paths = [ROOT / "scripts/run_w4_v041_exploration.py", ROOT / "pyproject.toml",
             *sorted((ROOT / "src/gnt_b1").glob("*.py")),
             *sorted((ROOT / "tests").glob("*.py"))]
    return {str(p.relative_to(ROOT)): digest(p) for p in paths}


def verify_seal():
    hashes = verify_bindings()
    registry()
    seal = json.loads(SEAL_FILE.read_bytes())
    require(seal["bindings"] == hashes and seal["signature_sha256"] == AUDIT_SHA
            and seal["rng_sha256"] == RNG_SHA and seal["source_sha256"] == sources(),
            "Changed pre-run seal inputs")
    tests = seal["tests"]
    require(seal["version"] == "v0.4.1" and seal["scope"] == list(DECIDING)
            and datetime.fromisoformat(seal["timestamp"]).tzinfo is not None
            and tests["python"] == platform.python_version()
            and tests["legacy"] == 48 and tests["new"] > 0
            and tests["passed"] == tests["collected"] == 48 + tests["new"]
            and tests["failed"] == tests["skipped"] == tests["errors"] == 0
            and tests["gates"] == [f"7.{i}" for i in range(1, 8)]
            and tests["risk_combinations"] == [8385, 8]
            and len(set(tests["passed_ids"])) == tests["passed"]
            and "tests/test_v041_pre_run_gates.py::test_v04_single_cell_risk_8_passing_tuples"
            in tests["passed_ids"], "Unverified pre-run suite")
    return seal
