"""Deterministic W4 v0.1 log extraction. No simulation or random inputs."""
import csv
import hashlib
import itertools
import json
import math
from collections import Counter, defaultdict
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "outputs/w4_exploration_v0.1"
OUT = ROOT / "outputs/w4_exploration_v0.1_diagnostics"
MARK = "EXPLORATORY DIAGNOSTICS ONLY — READ-ONLY EXTRACTION FROM v0.1 LOGS"
ORIGINAL = "EXPLORATORY ONLY — NOT CONFIRMATION"
UN, NA = "UNRECOVERABLE", "NOT_APPLICABLE"
SEAL = "5700f13ced3f5907cb886254d27be89c1095add017d6fc387b8ea5a7afbbc126"
REGIONS = range(4)
PATHS = ((0,), (1, 1), (2, 2, 3), (3, 3))
WRITERS = {}
FILES = ExitStack()
COUNTS = Counter()


def require(test, reason):
    if not test:
        raise ValueError(reason)


def digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source_rows(file):
    with file.open(encoding="utf-8", newline="") as f:
        require(f.readline().strip() == ORIGINAL, f"Missing source marker {file}")
        yield from csv.DictReader(f)


def verify_source():
    path = SOURCE / "manifest.csv"
    require(digest(path) == SEAL, "Source manifest changed")
    files = list(source_rows(path))
    require(len(files) == 220, "Incomplete manifest")
    for row in files:
        p = SOURCE / row["file"]
        require(p.stat().st_size == int(row["bytes"]) and digest(p) == row["sha256"], p)


def meta(m):
    return {k: m[k] for k in ("exp", "stage", "env", "mode", "arm", "entry", "rho",
                              "pulse", "timing", "branch", "rep", "run_id")}


def emit(name, row):
    if name not in WRITERS:
        require(Path(name).name == name and name.endswith(".csv"), "Unregistered output")
        f = FILES.enter_context((OUT / name).open("x", encoding="utf-8", newline=""))
        f.write(MARK + "\n")
        writer = csv.DictWriter(f, list(row), lineterminator="\n")
        writer.writeheader()
        WRITERS[name] = writer
    writer = WRITERS[name]
    require(len(writer.fieldnames) == len(row), f"Column mismatch: {name}")
    writer.writerow(row)
    COUNTS[name] += 1


def quantile(values, p):
    if not values:
        return NA
    pos = (len(values)-1) * p
    i = int(pos)
    return values[i] if i == pos else values[i] + (values[i+1]-values[i]) * (pos-i)


def mean(values):
    return math.fsum(values)/len(values) if values else NA


def stats(xs):
    xs = sorted(xs)
    mu = mean(xs)
    return dict(n=len(xs), **{f"p{q:02d}": quantile(xs, q/100) for q in (5,25,50,75,95)},
                mean=mu, sd=math.sqrt(math.fsum((x-mu)**2 for x in xs)/(len(xs)-1))
                if len(xs)>1 else NA)


def fmt(v):
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in rows:
        require(len(row) == len(head), "Markdown width mismatch")
        lines.append("| " + " | ".join(fmt(x).replace("|", r"\|") for x in row) + " |")
    return "\n".join(lines)


def derive(m, records):
    """Reconcile already realized flows only. No transition kernel, RNG or simulated packets."""
    central = m["arch"] == "central"
    pulse = m["exp"] == "A"
    rid = m["run_id"]
    den = 320000
    nums = [den*4//5]*4
    if pulse:
        # Exact initial snapshot from the recorded, finite-decimal tick-0 h.
        nums = [int(Fraction(h)*den) for h in records[0]["h"].split("|")]
        work = (0,4) if m["pulse"] == "maintenance" else (4,0)
        require(tuple(map(int, m["prelude"].split("|"))) == work and
                int(m["J_start"]) == 896, rid)
        F0 = Fraction(4,5)*Fraction(19,20)**3
        expected = [F0]*4
        expected[2] = F0 + (Fraction(work[1],160) - Fraction(work[0],640)) * (
            Fraction(19,20)**(2 if m["timing"]=="early" else 1))
        require(nums == [h*den for h in expected], f"{rid}: pulse start")
    occupancy = (8,)*4
    ticks = []
    tau = math.inf
    D = Fraction(0)
    for n, raw in enumerate(records):
        require(raw["run_id"] == rid and int(raw["n"]) == n, f"Sequence mismatch {rid}/{n}")
        t = dict(n=n, raw=raw, den=den, hx_num=tuple(nums), hx=tuple(x/den for x in nums),
                 initial=occupancy, timeouts=int(raw["timeouts"]), commitments=int(raw["commitments"]))
        for k in ("h", "f", "A", "M", "U", "estimates", "v"):
            t[k] = tuple(map(float, raw[k].split("|")))
        for k in ("ages", "accepted", "protections", "requested", "occupancy"):
            t[k] = tuple(map(int, raw[k].split("|")))
        packets, hops = {}, [0]*4
        for token in raw["sends_tau_k_lost"].split("|"):
            key, delay, k, lost = token.split("/")
            d, r = key[0], int(key[1])
            require((d, r) not in packets and d in ("u","d") and r in REGIONS, "Bad packet ID")
            packets[d, r] = float(delay), int(k), int(lost)
            for owner in PATHS[r] if central else (r,):
                hops[owner] += 1
        require(sum(hops) == float(raw["comm"]) and len(packets)==4+int(float(raw["sense"])), rid)
        t["packets"], t["hops"] = packets, tuple(hops)
        e = t["estimates"]
        average_term = math.fsum(e)/16
        t["score"] = tuple(.75*v+average_term for v in e) if central else e
        # Maximum error on [0,1] at 12 significant digits is 5e-13.
        req = tuple(UN if abs(v-.2) <= 5.1e-13 else int(v >= .2) for v in t["score"])
        t["req"] = req
        require(req.count(1) <= t["commitments"] <= req.count(1) + req.count(UN),
                f"Protection count {rid}/{n}")
        for r in REGIONS:
            # Match the current sample to its actual permit (separate from action arbitration).
            permit = True
            if n >= 5:
                issuer = ticks[n-5]
                _, k, lost = issuer["packets"]["d", r]
                permit = issuer["requested"][r] and not lost and k <= 4
            require(bool(permit) == (("u", r) in packets), f"Permit {rid}/{n}/{r}")
            seq = t["accepted"][r]
            if seq == -1:
                require(not t["protections"][r], f"Unexpected protection {rid}/{n}/{r}")
            else:
                require(0 <= seq < n, f"Command index {rid}/{n}/{r}")
                _, k, lost = ticks[seq]["packets"]["d", r]
                require(not lost and seq+k == n and k <= 4 and
                        ticks[seq]["req"][r] in (UN, t["protections"][r]),
                        f"Accepted request mismatch {rid}/{n}/{r}")
        A, M, U = t["A"], t["M"], t["U"]
        post = tuple(64*U[i]-A[i]-hops[i] for i in REGIONS)
        shift = tuple(post[i]*t["protections"][i] for i in REGIONS)
        basic = tuple(M[i]-shift[i] for i in REGIONS)
        t.update(after=post, transfer=shift, base=basic)
        require(sum(post) == float(raw["replication"]) and sum(A)==float(raw["task"])
                and sum(M)==float(raw["maintenance"]) and min(*post,*basic)>=0
                and all(A[i]+M[i]+post[i] == 8*occupancy[i] for i in REGIONS), f"RU {rid}/{n}")
        # Restore f and the loss increment from the logged task and the realized
        # M,U ledger. Day n uses only the preceding entries of that ledger.
        demand = 16 if pulse and n == 0 else (24 if m["env"] == "e0" else 30)
        unit = 2*den*demand
        service = [min(unit, (den+nums[i])*int(A[i])) for i in REGIONS]
        covered = sum(5*v >= 3*unit for v in service)
        require(all(abs(t["h"][i]-t["hx"][i]) < 6e-13 and
                    abs(t["f"][i]-service[i]/unit) < 6e-13 for i in REGIONS) and
                abs(t["v"][0]-sum(service)/(4*unit)) < 6e-13 and t["v"][1]==covered/4,
                f"Signal reconciliation {rid}/{n}")
        t["loss"] = Fraction(max(0,3*unit-sum(service))+max(0,3-covered)*unit, 8*unit)
        D += t["loss"]
        if t["loss"] and tau == math.inf:
            tau = n
        # Exact prefix reconciliation of h using the recorded net flow
        # M/160 - U/10. Both grid products below are integers on this L=8 grid.
        next_den = 20*den
        nums = [min(next_den, max(0, 19*nums[i]+int(M[i]*8-U[i]*128)*(den//64)))
                for i in REGIONS]
        occupancy = t["occupancy"]
        den = next_den
        ticks.append(t)
    require(sum(sum(t["protections"]) for t in ticks) == int(m["actions"]), f"Actions {rid}")
    require(D==Fraction(m["exact"].split("|")[0]) and tau==float(m["tau"]), f"Endpoint {rid}")
    return ticks


def batches():
    """Join each shard in file order. Bound memory by one job and one rep at a time."""
    audit = {x["job"]:x for x in source_rows(SOURCE/"audit.csv")}
    with (SOURCE/"plan.json").open(encoding="utf-8") as f:
        next(f)
        plan = json.load(f)
    require(audit.keys()==plan["jobs"].keys() and plan["trials"]==32, "Plan mismatch")
    for job in sorted(audit):
        if job.startswith("C"):
            continue
        paths = list(source_rows(SOURCE/"raw"/f"{job}_paths.csv"))
        shards = sorted((SOURCE/"ticks").glob(f"{job}_*.csv"))
        require(len(paths)==int(audit[job]["paths"]) and len(shards)==int(audit[job]["chunks"]), job)
        stream = itertools.chain.from_iterable(map(source_rows, shards))
        batch, current = [], 0
        nrows = 0
        for m in paths:
            size = 32 if m["stage"]=="I" else 128
            rows = list(itertools.islice(stream, size))
            require(len(rows)==size and rows[0]["run_id"]==m["run_id"], job)
            nrows += size
            if m["exp"] not in ("A","B"):
                continue
            rep = m["rep"] = int(m["rep"])
            m["arm"] = m["arch"][0].upper()+m["sampling"][0].upper()
            if rep != current:
                require(rep == current+1 and batch, "Unordered repeat")
                yield batch
                batch, current = [], rep
            batch.append((m, derive(m, rows)))
        require(current==31 and next(stream,None) is None and nrows==int(audit[job]["ticks"]), job)
        yield batch

class Resolution:
    """Audit §6.1. The primary sampling unit is always the registered replicate."""
    def __init__(self):
        self.cells = {}
        self.decay = {}
        self.pair_totals = defaultdict(Counter)
        self.absent = 0
        self.first_up = Counter()

    @staticmethod
    def distribution(out, prefix, values, boundary=None):
        """Type-7 empirical quantiles, sample SD and strict proximity thresholds."""
        xs = sorted(values)
        n = len(xs)
        out[prefix+"_n"] = n
        avg = math.fsum(xs)/n if n else NA
        out[prefix+"_mean"] = avg
        out[prefix+"_sd"] = (math.sqrt(math.fsum((x-avg)**2 for x in xs)/(n-1))
                              if n > 1 else NA)
        for p in (5, 25, 50, 75, 95):
            out[f"{prefix}_p{p:02d}"] = quantile(xs, p/100) if n else NA
        if boundary is not None:
            for k, count in enumerate(boundary):
                out[f"{prefix}_at_{k}"] = count/n if n else NA
        else:
            for k in (1, 5):
                # Proximities are descriptive at exported resolution, never
                # substitutes for the packet's recorded integer qualification.
                out[f"{prefix}_lt_0{k}"] = sum(x < k/100 for x in xs)/n if n else NA

    def region(self, m, ticks, r):
        z = {}
        h, sent, up = [], [], []
        boundary = [[0, 0] for _ in range(3)]
        protection, sampling = [], []
        potential, delivered = [], []
        by_direction = {"u": [], "d": []}
        interior_near = 0
        for t in ticks:
            # A physical region is the sensor/actuator endpoint, not necessarily
            # the facility owners along a path. Don't replace actual h by h_ch.
            level = t["hx"][r]
            numerator = t["hx_num"][r]
            edge = 0 if numerator == 0 else 1 if numerator == t["den"] else None
            h.append(level)
            if edge is not None:
                boundary[0][edge] += 1
            score = t["score"][r]
            protection.append(abs(score - .2))
            sampling.append(abs(score - .5))
            interior_near += edge is None and protection[-1] < .01
            for d, phase in (("u", 0.), ("d", .25)):
                packet = t["packets"].get((d, r))
                if packet is None:
                    continue
                tau, k, lost = packet
                gap = k - phase - tau
                if not 0 <= gap <= 1:
                    raise ValueError(f"Outside eligibility bin {m['run_id']} {t['n']} {d}{r}")
                potential.append(gap)
                by_direction[d].append(gap)
                if not lost and t["n"]+k < len(ticks):
                    delivered.append(gap)
                sent.append(level)
                if edge is not None:
                    boundary[1][edge] += 1
                if d == "u":
                    up.append(level)
                    if edge is not None:
                        boundary[2][edge] += 1
        for prefix, xs, bounds in zip(("h_all", "h_sent", "h_up"), (h, sent, up), boundary):
            self.distribution(z, prefix, xs, bounds)
        for prefix, xs in (("protect", protection), ("sample", sampling),
                           ("gap", potential), ("arrived_gap", delivered),
                           ("up_gap", by_direction["u"]), ("down_gap", by_direction["d"])):
            self.distribution(z, prefix, xs)
        z["interior_and_near_protect_01"] = interior_near / len(ticks)
        z["protect_ambiguous_n"] = sum(t["req"][r] == UN for t in ticks)
        z["arrived_gap_positive_lt_01"] = (sum(0 < g < .01 for g in delivered)/len(delivered)
                                             if delivered else NA)
        z["gap_printed_zero_n"] = potential.count(0.)
        z["sample_score_below_half"] = sum(t["score"][r] < .5 for t in ticks)/len(ticks)
        ident = meta(m)
        emit("diag1_facility_threshold_resolution.csv",
             dict(**ident, region=r, **z, raw_score=UN, raw_absolute_arrival=UN))
        ident.pop("rep")
        ident.pop("run_id")
        ident["region"] = r
        key = tuple(ident.values())
        _, used, totals, counts = self.cells.setdefault(key, (ident, set(), Counter(), Counter()))
        if m["rep"] in used:
            raise ValueError(f"Duplicate facility cell {key}")
        used.add(m["rep"])
        for k, v in z.items():
            if v != NA:
                totals[k] += v
                counts[k] += 1
            else:
                counts[k] += 0

    def compare(self, late_m, late, earlier):
        ident = {key:late_m[key] for key in ("mode", "arm", "pulse", "branch")}
        tag = tuple(ident.values())
        rep = late_m["rep"]
        if earlier is None:
            if late_m["branch"] != "packet":
                raise ValueError(f"Missing early run {tag} rep={rep}")
            self.absent += 1
            emit("diag1_unpaired_histories.csv", dict(**ident, rep=rep, late_run=late_m["run_id"],
                 early_run=UN, delta_h=UN, reason="NO_EARLY_PACKET_BRANCH"))
            return
        early_m, early = earlier
        totals = self.pair_totals[tag]
        totals["pairs"] += 1
        flags = set()
        for a, b in zip(early, late, strict=True):
            n = a["n"]
            if n != b["n"] or a["den"] != b["den"]:
                raise ValueError(f"Misaligned intervention histories {tag} rep={rep}")
            detail = dict(**ident, rep=rep, early_run=early_m["run_id"], late_run=late_m["run_id"], n=n)
            for r in range(4):
                dh = (b["hx_num"][r] - a["hx_num"][r]) / a["den"]
                data, count = self.decay.setdefault((tag, n, r), ([], Counter()))
                data.append(dh)
                detail[f"dh{r}"] = dh
                for d in ("u", "d"):
                    first, second = (x["packets"].get((d,r)) for x in (a,b))
                    if first is None or second is None:
                        count[d+"_send_diff"] += first != second
                        detail[f"dk_{d}{r}"] = "UNPAIRED_SEND" if first != second else "NO_SEND"
                        continue
                    dk = second[1] - first[1]
                    detail[f"dk_{d}{r}"] = dk
                    count[d+"_paired"] += 1
                    count[d+"_k_changed"] += dk != 0
                    count[d+"_loss_changed"] += first[2] != second[2]
                    if (n, r, d, late_m["branch"]) == (0, 2, "u", "endo"):
                        self.first_up["paired"] += 1
                        self.first_up["k_changed"] += dk != 0
                    if dk:
                        flags.add("k")
                p, q = a["req"][r], b["req"][r]
                if UN in (p, q):
                    count["unknown"] += 1
                    detail[f"du_req{r}"] = UN
                else:
                    detail[f"du_req{r}"] = q-p
                    count["protect"] += p != q
                    if p != q:
                        flags.add("protect")
                dp = ((b["score"][r]-a["score"][r])/2 if late_m["sampling"] == "adaptive" else 0.)
                db = b["requested"][r] - a["requested"][r]
                detail[f"dp_sample{r}"] = dp
                detail[f"db_req{r}"] = db
                count["sample"] += db != 0
                count["prob"] += dp != 0
                if db:
                    flags.add("sample")
                if dp:
                    flags.add("prob")
            emit("diag1_delta_h_by_rep.csv", detail)
        totals.update(flags)

    def process(self, batch):
        early = {}
        for m, ticks in batch:
            for r in range(4):
                self.region(m, ticks, r)
            if m["exp"] == "A" and m["timing"] == "early":
                early[m["pulse"],m["branch"]] = m, ticks
        for m, ticks in batch:
            if m["exp"] == "A" and m["timing"] == "late":
                self.compare(m, ticks, early.get((m["pulse"],m["branch"])))

    def finish(self):
        examples, ranges = {}, []
        for ident, used, totals, counts in self.cells.values():
            if used != set(range(32)):
                raise ValueError(f"Missing facility replicates {ident}")
            avg = {k:totals[k]/c if c else NA for k,c in counts.items()}
            emit("diag1_resolution_summary.csv", dict(**ident, reps=len(used), **avg,
                 arrived_gap_valid_reps=counts["arrived_gap_mean"], raw_score=UN, raw_absolute_arrival=UN))
            if ident["branch"] == "endo":
                ranges.append(avg)
                if (ident["arm"] == "CA" and ident["region"] == 2 and ident["stage"] == "II"
                        and ident["rho"] == "0"):
                    if ident["exp"] == "A" and ident["timing"] == "early":
                        examples["A "+ident["mode"]+(" 维护早" if ident["pulse"]=="maintenance" else " 负载早")] = avg
                    if ident["exp"] == "B":
                        examples["B I "+ident["env"]] = avg
        decay_view = defaultdict(dict)
        for (tag, n, r), (values, count) in sorted(self.decay.items()):
            mode, arm, pulse, branch = tag
            if len(values) != 32:
                raise ValueError(f"Missing facility pair {tag} t={n} r={r}")
            summary = stats(values)
            emit("diag1_delta_h.csv", dict(mode=mode, arm=arm, pulse=pulse, branch=branch, tick=n,
                 region=r, **summary, mean_abs=mean([abs(v) for v in values]),
                 positive=sum(v>0 for v in values), zero=values.count(0), negative=sum(v<0 for v in values),
                 **{f"{d}_{s}":count[f"{d}_{s}"] for d in ("u","d")
                    for s in ("paired","send_diff","k_changed","loss_changed")},
                 protect_changes=count["protect"], protect_unknown=count["unknown"],
                 sampling_changes=count["sample"], sampling_probability_changes_printed=count["prob"]))
            if mode=="I" and arm=="CA" and branch=="endo" and r==2:
                decay_view[n][pulse] = summary["mean"], summary["p50"]
        active = []
        for tag, c in sorted(self.pair_totals.items()):
            mode, arm, pulse, branch = tag
            emit("diag1_path_changes.csv", dict(mode=mode, arm=arm, pulse=pulse, branch=branch,
                 pairs=c["pairs"], potential_k=c["k"], protect_request=c["protect"],
                 sample_probability_printed=c["prob"], sample_request=c["sample"]))
            if branch=="endo":
                active.append((mode,arm,"维护" if pulse=="maintenance" else "负载",
                               c["k"],c["protect"],c["prob"] if arm[1]=="A" else NA,c["sample"]))
        def bounds(key):
            v = [row[key] for row in ranges]
            return f"{fmt(min(v))}–{fmt(max(v))}"
        scale = {k:abs(dh)/examples["A I "+k+"早"]["h_all_sd"] for k,dh in
                 (("维护",19/16000),("负载",-19/64000))}
        return "\n\n".join([
            "## 诊断 1　设施波动、策略阈值与时钟分辨率",
            "A/B 全部目标设置先按重复、区域计算线性插值分位数、样本标准差与占比，再对重复等权取均值。"
            "下表取中心自适应、独立核、自然支的区域 2。设施按传感端区域 r 取真实存量（上行源区、下行目的区），切边也保留物理值。"
            "全拍每拍一次，发包每个上下行各一次（含失包），上行另计以显示采样选择。边界按核账整数判断。",
            table(["设置","全拍 p05","p50","p95","SD","触 0","触 1","发包 p50","上行 p50"],
                  [(label, *(r[k] for k in ("h_all_p05","h_all_p50","h_all_p95","h_all_sd",
                     "h_all_at_0","h_all_at_1","h_sent_p50","h_up_p50"))) for label,r in sorted(examples.items())]),
            f"所有自然支设置与区域的全拍 SD 范围为 {bounds('h_all_sd')}，触 0 占比范围为 {bounds('h_all_at_0')}，"
            f"触 1 占比范围为 {bounds('h_all_at_1')}。上表 A 模式 I 的初始维护和负载残差绝对值分别只有"
            f"各自早史逐重复时序 SD 均值的 {100*scale['维护']:.3g}% 和 {100*scale['负载']:.3g}%。",
            table(["设置","距 0.2 中位","<0.01","<0.05","距 0.5 中位","<0.01","<0.05","到件余量中位秒","余量<0.01 秒","0<余量<0.01 秒","设施内点且距 0.2 <0.01"],
                  [(label, *(r[k] for k in ("protect_p50","protect_lt_01","protect_lt_05","sample_p50",
                      "sample_lt_01","sample_lt_05","arrived_gap_p50","arrived_gap_lt_01",
                      "arrived_gap_positive_lt_01","interior_and_near_protect_01")))
                   for label,r in sorted(examples.items())]),
            "分数由 12 位有效数字的估计重算。保护和采样平衡点距离均取绝对值。时间余量取 k−发送相位−τ，"
            "上行相位 0，下行 1/4。恰在栅格上余量为 0。表中到件排除丢失及窗外包，CSV 另列含失包的潜在余量。"
            "原始未舍入评分、绝对到达戳为 UNRECOVERABLE，是否跨拍以记录的 k 为准。",
            "### 实验 A 早晚配对",
            "下表为 CA 模式 I 自然支区域 2 的晚减早。后续维护、负载和控制均可分岔，不强制按纯折旧衰减。",
            table(["拍","维护均值","维护中位","负载均值","负载中位"],
                  [(n,*decay_view[n]["maintenance"],*decay_view[n]["load"]) for n in (0,1,2,5,10,20,32,64,127)]),
            "各自然支设置在全窗、任一区至少一次不同的配对数（每行 32 对）。潜在到期拍只比较同拍同区同向均发送的包。"
            "采样概率变化按可见精度计算，随机采样恒为 1/2。实际采样位比较第 4 步请求，未按事后成败筛选。",
            table(["模式","臂","工单","潜在 k","保护请求","自适应概率","采样请求"],active),
            f"自然支区域 2 首个上行包处理资格拍变化 {self.first_up['k_changed']}/{self.first_up['paired']}。"
            "预备段每拍供给 300 RU，工单只占指定拍 4 RU。非饱和与近阈值只提供核查窗口，分数依赖历史，"
            f"余量与当前设施同拍接近边界不能单独说明因果传导。未存早史单包分支的 {self.absent} 条晚史配对标为 UNRECOVERABLE。"
            "[逐重复分辨率](diag1_facility_threshold_resolution.csv) · [等权汇总](diag1_resolution_summary.csv) · "
            "[逐拍配对](diag1_delta_h_by_rep.csv) · [全窗衰减](diag1_delta_h.csv) · "
            "[整轨迹变化](diag1_path_changes.csv) · [缺失配对](diag1_unpaired_histories.csv)"
        ])


class Events:
    """§6.2. Align recorded sends by (direction, region, sending tick) within a pair."""
    stages = ("channel", "send_presence", "lost", "potential_k", "up_arrival",
              "down_arrival", "latest_sample", "timeout", "estimate", "sample_request", "protect_request",
              "accepted_seq", "accepted_protection", "positive_transfer", "transfer_RU", "loss")
    counts = ("timeouts", "new_requests", "already_requested", "ambiguous", "accepted",
              "executed", "new_executed", "lost", "superseded", "censored", "all_actions",
              "other_actions")
    group = ("exp", "stage", "env", "mode", "arm", "entry", "rho", "pulse", "timing")

    def __init__(self):
        self.pairs = self.alerts = self.post_alerts = 0
        self.rows, self.timeout_rows = [], []
        self.timeout_by_run = {}
        self.extra_checks = self.extra_alerts = 0

    @staticmethod
    def expired(ticks, n):
        """Which positive expectations reached their deadline without a valid send?"""
        seq = n - 4
        if seq < 0:
            return ()
        result = []
        for r in range(4):
            if seq >= 5 and not ticks[seq-5]["requested"][r]:
                continue
            signal = ticks[seq]["packets"].get(("u", r))
            if signal is None or signal[2] or signal[1] > 4:
                result.append(r)
        return tuple(result)

    def timeouts(self, m, ticks):
        """Invert only the recorded timeout correction, after processing valid arrivals."""
        totals = dict.fromkeys(self.counts, 0)
        totals["all_actions"] = int(m["actions"])
        for n, t in enumerate(ticks):
            expired = self.expired(ticks, n)
            if len(expired) != t["timeouts"]:
                raise ValueError(f"Timeout identity mismatch {m['run_id']} {n}")
            if not expired:
                continue
            e = t["estimates"]
            pre = tuple((4*v-1)/3 if i in expired else v for i, v in enumerate(e))
            seq = n-4
            for r in expired:
                pre_score = pre[r] if m["arm"][0] == "P" else .75*pre[r] + sum(pre)/16
                # Allow for 12 significant digits and inversion. Never decide an ambiguous tie.
                crossed = UN if abs(pre_score - .2) < 2e-12 else int(pre_score < .2)
                if not (-2e-12 <= pre[r] <= 1+2e-12) or t["req"][r] != 1:
                    raise ValueError(f"Unexpected mode II timeout {m['run_id']} {n}/{r}")
                signal = ticks[seq]["packets"].get(("u", r))
                _, k, lost = t["packets"]["d", r]
                due = n+k
                accepted = executed = 0
                amount = 0.
                if lost:
                    status = "lost"
                elif due >= len(ticks):
                    status = "censored"
                elif ticks[due]["accepted"][r] != n:
                    status = "superseded"
                else:
                    status = "accepted"
                    accepted = 1
                    amount = ticks[due]["transfer"][r]
                    executed = int(amount > 0)
                    if not ticks[due]["protections"][r]:
                        raise ValueError(f"Accepted protection mismatch {m['run_id']} {n}/{r}")
                totals["timeouts"] += 1
                totals["ambiguous" if crossed == UN else
                       "new_requests" if crossed else "already_requested"] += 1
                totals[status] += 1
                totals["executed"] += executed
                totals["new_executed"] += int(crossed == 1 and executed)
                emit("diag2_timeout_events.csv", dict(
                    **meta(m), region=r, sample_seq=seq, permit_seq=seq-5 if seq>=5 else "preload",
                    physical_reason="missing_permit" if signal is None else "uplink_loss",
                    command_seq=n, simultaneous=len(expired), e_before=pre[r], e_after=e[r],
                    score_before=pre_score, score_after=t["score"][r], new_request=crossed,
                    protect_request_rule=t["req"][r], protect_request_raw=UN,
                    down_lost=lost, potential_due=due, status=status, accepted_in_window=accepted,
                    positive_in_window=executed, execution_n=due if accepted else NA,
                    transfer_RU=amount, beyond_window=UN if status=="censored" else NA))
        if totals["timeouts"] != int(m["timeouts"]):
            raise ValueError(f"Path timeout mismatch {m['run_id']}")
        totals["other_actions"] = totals["all_actions"]-totals["accepted"]
        item = dict(**meta(m), **totals)
        emit("diag2_timeout_by_rep.csv", item)
        self.timeout_rows.append(item)
        self.timeout_by_run[m["run_id"]] = totals

    @staticmethod
    def check_boundary(m, a, other, b, fork):
        issues = []
        for key in ("prelude", "J_start", "f0", "h0"):
            if m[key] != other[key]:
                issues.append("meta."+key)
        for n in range(fork):
            different = [k for k, v in a[n]["raw"].items()
                         if k != "run_id" and v != b[n]["raw"][k]]
            if different:
                issues.append(f"{n}:" + ",".join(different))
        # At the split instant only the first three steps are complete. M and U
        # in the journal are final amounts. Use their recovered pre-action components.
        x, y = a[fork], b[fork]
        for field in ("h", "f", "v", "A", "task"):
            if x["raw"][field] != y["raw"][field]:
                issues.append("fork."+field)
        for field in ("initial", "base", "hx_num"):
            if x[field] != y[field]:
                issues.append("fork."+field)
        if any(x["after"][i]+x["transfer"][i] != y["after"][i]+y["transfer"][i]
               for i in range(4)):
            issues.append("fork.pre_replication")
        # A newly sent packet cannot be processed on the same tick.
        post = [k for k,v in x["raw"].items()
                if k not in ("run_id", "sends_tau_k_lost") and v != y["raw"][k]]
        return issues, post

    def first(self, m, a, other, b):
        fork = int(other["fork"])
        comparison = m["exp"] + "_" + other["branch"]
        key = dict(**meta(m), paired_run=other["run_id"], comparison=comparison, split=fork)
        issues, post = self.check_boundary(m, a, other, b, fork)
        extra = m["stage"] == "I"
        require(fork == (8 if extra else 32 if m["exp"]=="B" else 0), "Bad fork")
        if m["exp"]=="B":
            require(other["source_id"] == m["run_id"], "Branch join")
        if extra:
            self.extra_checks += 1
            self.extra_alerts += int(bool(issues or post))
            emit("diag2_stage_I_prefix.csv", dict(**key, prefix_ticks=fork,
                 prefix_or_boundary_issues=";".join(issues) or "NONE",
                 split_tick_other_issues=";".join(post) or "NONE", full_Xstar=UN))
            if issues or post:
                print("ALERT", key, issues, post, flush=True)
            return
        self.pairs += 1
        self.alerts += int(bool(issues))
        self.post_alerts += int(bool(post))
        if issues or post:
            alert = dict(**key, pre_fork=";".join(issues), same_tick=";".join(post))
            emit("diag2_alerts.csv", alert)
            print("ALERT", alert, flush=True)
        first = {}

        def mark(stage, n, identity):
            if stage not in first or n < first[stage][0]:
                first[stage] = n, identity

        trace = (m["mode"],m["arm"],m["pulse"],m["timing"],other["branch"]) == (
            "II","CA","maintenance","early","rescue")
        cumulative = Fraction(0)
        for n, (x, y) in enumerate(zip(a, b, strict=True)):
            # Audit legal receipts at the decision grid, not at potential eligibility
            # for a lost packet. A missing send is not reclassified as a loss.
            for direction, r in sorted(x["packets"].keys() | y["packets"].keys(),
                                       key=lambda p: (p[0]=="d", p[1])):
                left = x["packets"].get((direction,r))
                right = y["packets"].get((direction,r))
                identity = f"{direction}{r}@{n}"
                if left is None or right is None:
                    mark("send_presence", n, identity)
                else:
                    # Endo vs healthy-channel has different latent parameters if
                    # any used facility is below 1. Region r is always on path.
                    different = left[0] != right[0]
                    if n >= fork and other["branch"] == "rescue":
                        different |= x["hx_num"][r] != x["den"]
                        if m["arm"][0]=="C" and r==2:
                            different |= x["hx_num"][3] != x["den"]
                    if (n,direction,r)==(0,"u",2):
                        different |= any(m[k] != other[k] for k in ("first_p","first_sigma","first_tau"))
                    if different:
                        mark("channel", n, identity)
                    if left[2] != right[2]:
                        mark("lost", n, identity)
                    if left[1] != right[1]:
                        mark("potential_k", n, identity)
                due = [n+p[1] if p and not p[2] and p[1]<=4 and n+p[1]<len(a)
                       else len(a) for p in (left, right)]
                if due[0] != due[1]:
                    mark("up_arrival" if direction=="u" else "down_arrival", min(due), identity)
            for r in REGIONS:
                if x["ages"][r] != y["ages"][r]:
                    mark("latest_sample", n, f"u{r}@{n-x['ages'][r]}/{n-y['ages'][r]}")
            exp_a = self.expired(a, n) if x["timeouts"] else ()
            exp_b = self.expired(b, n) if y["timeouts"] else ()
            if exp_a != exp_b:
                mark("timeout", n, f"u{min(set(exp_a)^set(exp_b))}@{n-4}")
            for field, stage in (("estimates", "estimate"), ("requested","sample_request"),
                                 ("req","protect_request"), ("accepted","accepted_seq"),
                                 ("protections","accepted_protection"), ("transfer","transfer_RU")):
                if stage in first or x[field] == y[field]:
                    continue
                for r, (u,v) in enumerate(zip(x[field], y[field])):
                    if u != v:
                        ident = (f"d{r}@{x['accepted'][r]}/{y['accepted'][r]}" if field in
                                 ("accepted","protections","transfer") else f"r{r}@{n}")
                        mark(stage, n, ident)
                        break
            for r,(u,v) in enumerate(zip(x["transfer"], y["transfer"])):
                if (u>0) != (v>0):
                    mark("positive_transfer", n, f"d{r}@{x['accepted'][r]}/{y['accepted'][r]}")
            if x["loss"] != y["loss"]:
                mark("loss", n, "global")
            if trace:
                cumulative += x["loss"]-y["loss"]
                detail = dict(**key, n=n, D_gap=float(cumulative))
                for side, row, expired in (("natural",x,exp_a),("rescue",y,exp_b)):
                    for k in ("estimates","accepted","requested","protections","sends_tau_k_lost"):
                        detail[side+"_"+k] = row["raw"][k]
                    for k in ("score","req","transfer"):
                        detail[side+"_"+k] = "|".join(map(str,row[k]))
                    detail[side+"_timeout_regions"] = "|".join(map(str,expired)) or "NONE"
                    detail[side+"_dD"] = float(row["loss"])
                emit("diag2_CA_maintenance_early_trace.csv", detail)
        none = "NO_DIFFERENCE"
        earliest = min((n for n,_ in first.values()), default=none)
        row = dict(**key, prelude_tick_history=UN if fork==0 else NA, prefix_ticks=fork, prefix_status="ALERT" if issues else
                   "NO_PRELUDE_TICKS" if fork==0 else "MATCH",
                   prefix_or_boundary_issues=";".join(issues) or "NONE",
                   split_tick_other_issues=";".join(post) or "NONE", full_Xstar=UN,
                   raw_y=UN, raw_noise=UN, raw_protect_request=UN, raw_exact_arrival=UN,
                   first_n=earliest, first_types="|".join(k for k,v in first.items()
                                                          if v[0]==earliest) or none,
                   D_gap=float(Fraction(m["exact"].split("|")[0])-
                               Fraction(other["exact"].split("|")[0])))
        for k in self.stages:
            row[k+"_n"], row[k+"_id"] = first.get(k,(none,NA))
        for k in self.counts:
            row[k+"_gap"] = (self.timeout_by_run[m["run_id"]][k] -
                             self.timeout_by_run[other["run_id"]][k]) if m["mode"]=="II" else NA
        self.rows.append(row)

    def process(self, batch):
        links = {(m["pulse"],m["timing"],m["branch"]):(m,ticks) for m,ticks in batch}
        for m,ticks in batch:
            if m["mode"] == "II":
                self.timeouts(m,ticks)
        for m,ticks in batch:
            if m["branch"] in ("rescue","packet"):
                base, original = links[m["pulse"],m["timing"],"endo"]
                self.first(base, original, m, ticks)

    def finish(self):
        if self.pairs != 1792 or len(self.timeout_rows) != 2816:
            raise ValueError("Incomplete event coverage")
        ca = [r for r in self.rows if (r["mode"], r["arm"], r["pulse"], r["timing"]) ==
              ("II","CA","maintenance","early")]
        tails = {min(ca,key=lambda r:r["D_gap"])["rep"]:"MIN",
                 max(ca,key=lambda r:r["D_gap"])["rep"]:"MAX"}
        groups, panel = defaultdict(list), defaultdict(list)
        for r in self.rows:
            r["tail_CA_maintenance_early"] = tails.get(r["rep"],"OTHER") if r in ca else NA
            emit("diag2_first_divergence_and_timeout_chain.csv", r)
            groups[tuple(r[k] for k in self.group+("comparison",))].append(r)
            panel[r["comparison"],r["mode"]].append(r)
        for key, records in groups.items():
            for stage in self.stages:
                nums = [r[stage+"_n"] for r in records if isinstance(r[stage+"_n"],int)]
                emit("diag2_first_by_setting.csv", dict(**dict(zip(self.group+("comparison",),key)),
                     event=stage, n_pairs=len(records), no_difference=len(records)-len(nums),
                     **stats(nums)))
        by_arm = defaultdict(list)
        for r in self.timeout_rows:
            by_arm[tuple(r[k] for k in self.group+("branch",))].append(r)
        for key, records in by_arm.items():
            emit("diag2_timeout_by_setting.csv", dict(**dict(zip(self.group+("branch",),key)),
                 n=len(records), **{k:mean([r[k] for r in records]) for k in self.counts}))
        def summary(label,rows):
            fields = ("channel","lost","up_arrival","estimate","sample_request",
                      "protect_request","accepted_protection","positive_transfer","loss")
            return [label,len(rows),*(sum(isinstance(r[k+"_n"],int) for r in rows) for k in fields)]
        all_mode2 = [r for r in self.rows if r["comparison"]=="A_rescue" and r["mode"]=="II"]
        def gaps(rows):
            grouped = defaultdict(list)
            for r in rows:
                grouped[r["rep"]].append(r)
            return [mean([mean([r[k+"_gap"] for r in group]) for group in grouped.values()]) for k in
                    ("timeouts","new_requests","accepted","new_executed","other_actions","all_actions")]
        tail_lines = []
        for row in sorted(ca,key=lambda x:x["D_gap"]):
            if row["rep"] in tails:
                tail_lines.append([row[k] for k in ("rep","D_gap","timeouts_gap","all_actions_gap",
                    "channel_n","up_arrival_n","estimate_n","timeout_n","protect_request_n",
                    "accepted_protection_n","positive_transfer_n","loss_n")])
        evidence = sum(r["timeouts"] for r in self.timeout_rows)
        timeout_total = Counter({k:sum(r[k] for r in self.timeout_rows) for k in self.counts})
        return "\n\n".join([
            "## 诊断 2　分叉一致性与超时链",
            f"核查 {self.pairs} 对，可见前缀或界拍截至第 3 步异常 {self.alerts} 对，"
            f"界拍除发包记录外的其他变化 {self.post_alerts} 对。"
            "B 阶段 II 的 256 对逐列比较 n=0…31（仅排除 run_id）。A 在 n=0 分叉，负拍明细 UNRECOVERABLE，"
            "只比工单累计与起点。两实验均比界拍设施、服务、任务、占位及回算的基础维护和复制预留。"
            f"另核对 [B 阶段 I](diag2_stage_I_prefix.csv) 的 {self.extra_checks} 对第 8 拍分叉，"
            f"异常 {self.extra_alerts} 对，仅作前缀检查，不入下表。"
            "完整 X* 与随机地址 UNRECOVERABLE，逐列一致也不能排除隐藏差异。"
            + ("[优先查看告警](diag2_alerts.csv)" if self.alerts or self.post_alerts else ""),
            "下表为各阶段曾出现差异的配对条数，同一 rep 跨设置复用。按方向、区域、发包拍对齐，"
            "丢失位仅比较同发包，窗内合法到件按 ID 和资格拍比较，含被较新观测覆盖者。未发与丢失分开。另据 n−年龄标出最新有效观测序号首差，−1 表示从未更新。"
            "通道首差按连续延迟、首包参数或同路径健康输入与日志重算设施判定。"
            "估计首差限导出精度，保护请求为推导值。合法保护列比较实际保护位，含空命令的采纳序号差另列 accepted_seq。正额列比较是否正转移，金额差另列。"
            "累计 D 首差等于首个增量不等的拍。",
            table(["比较·模式","对数","通道","失包","上行到件","估计","采样请求","保护请求",
                   "合法保护","正额","D"],[summary(k+"·"+mode,v) for (k,mode),v in sorted(panel.items())]),
            f"模式 II 的 2,816 条路径共 {evidence:,} 次超时。按预装及正请求核对期待，将同拍所有区超时更新一并逆算，"
            "得到到件后、警报前的 e、s。每次超时后本区均请求保护。仅原评分低于 1/5 才记新增，"
            "近阈值 ±2×10⁻¹² 内留作 UNRECOVERABLE。以命令序号回查实际合法采纳、执行及转移。"
            f"其中新增请求 {timeout_total['new_requests']:,}，阈值不定 {timeout_total['ambiguous']:,}，"
            f"全部超时关联的保护获采纳 {timeout_total['accepted']:,}，"
            f"正额转移 {timeout_total['executed']:,}，其中新增请求产生正额 {timeout_total['new_executed']:,}。",
            "下表为每个重复的自然减救援计数差再取均值。超时采纳指同区超时当次发出的保护获采纳，"
            "含本来已过阈值者。其余采纳指该区当拍无超时。不能把分组差当成独立的中介效应。",
            table(["范围","超时","新增请求","超时采纳","新增正额","其余采纳","全部保护"],
                  [["A 模式 II 各设置等权",*gaps(all_mode2)],["CA 维护早",*gaps(ca)]]),
            "超时关联采纳差超过全部保护净差，其余采纳差反向抵消。两条尾部中保护请求首差均早于超时首差，"
            "通道也改变正常到件和估计，不能将全部变化归给警报。"
            f"CA 模式 II 维护早的 32 个重复中，Ψ 正 {sum(r['D_gap']>0 for r in ca)}、"
            f"负 {sum(r['D_gap']<0 for r in ca)}、零 {sum(r['D_gap']==0 for r in ca)}。"
            "下表标明两侧尾部。Δ 为自然减救援，其余事件列为首差拍，NO_DIFFERENCE 表示窗内无可见差。",
            table(["rep","ΔD","Δ超时","Δ保护","通道","上行到件","估计","超时","保护请求","采纳保护","正额","D"],
                  tail_lines),
            "[逐对首差](diag2_first_divergence_and_timeout_chain.csv) · [分设置首差](diag2_first_by_setting.csv) · "
            "[全部超时](diag2_timeout_events.csv) · [逐重复计数](diag2_timeout_by_rep.csv) · "
            "[分设置计数](diag2_timeout_by_setting.csv) · [CA 维护早全 32 对逐拍链](diag2_CA_maintenance_early_trace.csv)",
            "首差 ID 中 u、d 为上行和下行，@ 后为发送拍，采纳或转移列按自然/对照并列命令序号。"
            "r 表示区域决策拍。时间相同的多个同类事件只记首个见证。右删失仅说明窗内未执行。"])


class Resources:
    """Diagnostic 3. All quantities are accounting reductions of observed B-II paths."""

    periods = (("all", 0, 128), ("n_lt32", 0, 32), ("n_ge32", 32, 128))
    windows = ("lt32", "at32", "gt32", "ge32", "lt_tau", "at_tau", "gt_tau", "ge_tau")

    def __init__(self):
        self.paths = {}
        self.resources = defaultdict(list)
        self.rescues = defaultdict(list)

    @staticmethod
    def ratio(x, y):
        return float(x / y) if y else NA

    @staticmethod
    def ident(key):
        env, arm, rho, branch = key
        return dict(exp="B", stage="II", mode="I", env=env, arm=arm, rho=rho, branch=branch)

    def exit_path(self, m, ticks):
        # The step-3 signal at n=32 precedes intervention even though it is
        # included in the post-cut window by definition. Never reset the clock.
        losses = [t["loss"] for t in ticks]
        first = next((n for n, loss in enumerate(losses) if loss > 0), len(losses))
        did_exit = first < len(losses)
        total = sum(losses, Fraction(0))
        if (len(losses) != 128 or int(m["exit"]) != did_exit
                or float(m["tau"]) != (first if did_exit else math.inf)
                or Fraction(m["exact"].split("|")[0]) != total):
            raise ValueError("B-II logged loss/first-exit disagreement " + m["run_id"])
        before = sum(losses[:32], Fraction(0))
        at = losses[32]
        first_loss = losses[first] if did_exit else Fraction(0)
        pieces = (before, at, total-before-at, total-before, sum(losses[:first], Fraction(0)),
                  first_loss, total-first_loss, total)
        row = dict(**meta(m), tau_V=first if did_exit else "inf", exit=int(did_exit),
                   exit_lt32=int(first < 32), exit_at32=int(first == 32),
                   exit_le32=int(first <= 32), D=float(total))
        for label, x in zip(self.windows, pieces):
            row["D_" + label] = float(x)
            row["share_" + label] = self.ratio(x, total)
        row.update(trait_frequencies=UN, causal_D_composition_share=UN, causal_D_action_share=UN)
        emit("diag3_exit_by_rep.csv", row.copy())
        return row, total

    @staticmethod
    def resource_row(ticks, region):
        regions = range(4) if region == "ALL" else (region,)
        f = [t["f"][i] for t in ticks for i in regions]
        def tally(k):
            return sum(t[k][i] for t in ticks for i in regions)
        occupied, hops = tally("initial"), tally("hops")
        task, base, shift = tally("A"), tally("base"), tally("transfer")
        post, maintenance = tally("after"), tally("M")
        vacant = 8 * len(f) - occupied
        if (task + base + post + shift != 8 * occupied or base + shift != maintenance
                or tally("U") * 64 != task + post + hops):
            raise ValueError("B-II regional resource identity mismatch")
        return dict(ticks=len(ticks), occupied_slot_ticks=occupied, vacant_slot_ticks=vacant,
                    task=task, task_vacancy_term=-4*vacant, task_allocation_term=task-4*occupied,
                    basic_maintenance=base, basic_vacancy_term=-2*vacant,
                    basic_allocation_term=base-2*occupied, extra_maintenance=shift,
                    total_maintenance=maintenance, replication_before=post+shift,
                    replication_after=post, protection_actions=tally("protections"),
                    hops=hops, communication_load=hops/64, wear_before_clip=hops/640,
                    **{"f_" + k: v for k, v in stats(f).items()})

    def process(self, batch):
        if not batch or (batch[0][0]["exp"], batch[0][0]["stage"]) != ("B", "II"):
            return
        paired = {}
        for m, ticks in batch:
            key = (m["env"], m["arm"], m["rho"], m["branch"])
            row, total = self.exit_path(m, ticks)
            for period, left, right in self.periods:
                for region in (0, 1, 2, 3, "ALL"):
                    measures = self.resource_row(ticks[left:right], region)
                    self.resources[key, region, period].append(measures)
                    emit("diag3_trait_resource_exit_decomp.csv",
                         dict(**meta(m), region=region, period=period, **measures,
                              tau_V_global=row["tau_V"], exit_le32_global=row["exit_le32"],
                              raw_individual_traits=UN, causal_D_composition_share=UN,
                              causal_D_action_share=UN))
                    if region == "ALL" and period == "all":
                        row.update(measures)
            self.paths[key, m["rep"]] = row
            paired[m["branch"]] = (row, total)
        if "rescue" in paired:
            a, x = paired["endo"]
            b, y = paired["rescue"]
            pair = dict(env=a["env"], arm=a["arm"], rho=a["rho"], rep=a["rep"],
                        natural=a["run_id"], rescue=b["run_id"], tau_natural=a["tau_V"],
                        tau_rescue=b["tau_V"], natural_le32=a["exit_le32"],
                        rescue_le32=b["exit_le32"], exit_diff=a["exit"]-b["exit"],
                        D_diff=float(x-y), D_lt32_diff=a["D_lt32"]-b["D_lt32"],
                        D_at32_diff=a["D_at32"]-b["D_at32"],
                        D_gt32_diff=a["D_gt32"]-b["D_gt32"])
            emit("diag3_rescue_pairs.csv", pair)
            self.rescues[a["env"], a["arm"]].append(pair)

    def exit_summary(self, key, records):
        seen = [r["tau_V"] for r in records if r["exit"]]
        tau = stats(seen) if seen else dict.fromkeys(
            ("n", "p05", "p25", "p50", "p75", "p95", "mean", "sd"), NA)
        tau["n"] = len(seen)
        early = sum(r["exit_le32"] for r in records)
        mass = math.fsum(r["D"] for r in records)
        out = dict(**self.ident(key), status="OBSERVED", n=len(records), exits=len(seen),
                   no_exit=len(records)-len(seen), R_T=len(seen)/len(records),
                   lt32=sum(r["exit_lt32"] for r in records),
                   at32=sum(r["exit_at32"] for r in records), le32=early,
                   le32_all=early/len(records), le32_exits=self.ratio(early, len(seen)),
                   **{"tau_finite_" + k: v for k, v in tau.items()}, D_mean=mass/len(records))
        for w in self.windows:
            subtotal = math.fsum(r["D_" + w] for r in records)
            out["D_mean_" + w] = subtotal / len(records)
            out["D_weighted_share_" + w] = self.ratio(subtotal, mass)
            valid = [r["share_" + w] for r in records if r["D"]]
            out["mean_positive_D_share_" + w] = mean(valid) if valid else NA
        emit("diag3_exit_summary.csv", out)
        return out

    def kernels(self):
        # First pair within each replicate/setting; only then average over the grid.
        fields = ("task", "task_vacancy_term", "task_allocation_term", "total_maintenance",
                  "basic_maintenance", "basic_vacancy_term", "basic_allocation_term",
                  "extra_maintenance", "replication_before", "replication_after", "D", "exit")
        grid = []
        for hi, lo in (("3/4", "-3/4"), ("3/4", "0"), ("0", "-3/4")):
            reps = []
            for rep in range(32):
                deltas = []
                for env, arm in itertools.product(("e0", "e1"), ("CA", "CR", "PA", "PR")):
                    a = self.paths[(env, arm, hi, "endo"), rep]
                    b = self.paths[(env, arm, lo, "endo"), rep]
                    delta = {k: a[k] - b[k] for k in fields}
                    deltas.append(delta)
                    emit("diag3_kernel_pairs.csv",
                         dict(rho_a=hi, rho_b=lo, env=env, arm=arm, rep=rep,
                              run_a=a["run_id"], run_b=b["run_id"], **delta,
                              causal_D_composition_share=UN, causal_D_action_share=UN))
                reps.append({k: mean([d[k] for d in deltas]) for k in fields})
            pooled = {k: mean([r[k] for r in reps]) for k in fields}
            grid.append(dict(rho_a=hi, rho_b=lo, **pooled))
            emit("diag3_kernel_summary.csv", dict(**grid[-1], n_rep=32,
                 basic_share_of_net_M=self.ratio(pooled["basic_maintenance"], pooled["total_maintenance"]),
                 transfer_share_of_net_M=self.ratio(pooled["extra_maintenance"], pooled["total_maintenance"]),
                 causal_D_composition_share=UN, causal_D_action_share=UN))
        return grid

    def finish(self):
        cells = defaultdict(list)
        for (key, rep), row in sorted(self.paths.items()):
            cells[key].append(row)
        exits = {k: self.exit_summary(k, rows) for k, rows in cells.items()}
        for (key, region, period), rows in self.resources.items():
            reduced = {k: mean([r[k] for r in rows]) for k in rows[0]}
            emit("diag3_resource_summary.csv", dict(**self.ident(key), region=region,
                 period=period, n_rep=len(rows), **reduced))
        for key, summary in exits.items():
            env, arm, rho, branch = key
            if branch == "endo" and rho != "0":
                missing = dict.fromkeys(summary, UN)
                missing.update(self.ident((env, arm, rho, "rescue")), status=UN, n=0)
                emit("diag3_exit_summary.csv", missing)
        grid = self.kernels()
        high = grid[0]
        natural = [r for r in exits.values() if r["branch"] == "endo" and r["rho"] == "0"]
        early = sum(r["le32"] for r in natural)
        total = sum(r["exits"] for r in natural)
        n = sum(r["n"] for r in natural)
        timing_rows = []
        for rho in ("-3/4", "0", "3/4"):
            group = [r for r in exits.values() if r["branch"] == "endo" and r["rho"] == rho]
            hits, by32 = sum(r["exits"] for r in group), sum(r["le32"] for r in group)
            attempts = sum(r["n"] for r in group)
            loss = sum(r["D_mean"] for r in group)
            timing_rows.append((rho, attempts, hits, by32, by32/attempts, self.ratio(by32, hits),
                                *(self.ratio(sum(r["D_mean_"+w] for r in group), loss)
                                  for w in ("lt32", "ge32", "at_tau", "gt_tau"))))
        paired_rows = []
        for (env, arm), pairs in sorted(self.rescues.items()):
            a = exits[env, arm, "0", "endo"]
            b = exits[env, arm, "0", "rescue"]
            paired_rows.append((env, arm, a["lt32"], a["at32"], a["le32"], a["exits"],
                                a["tau_finite_p50"], a["le32_exits"], b["exits"],
                                mean([p["D_diff"] for p in pairs]), a["D_weighted_share_lt32"],
                                a["D_weighted_share_at_tau"]))
        basic = 100 * high["basic_maintenance"]/high["total_maintenance"]
        shift = 100 * high["extra_maintenance"]/high["total_maintenance"]
        pairs = [p for group in self.rescues.values() for p in group]
        both_late = [p for p in pairs if p["tau_natural"]!="inf" and p["tau_rescue"]!="inf"
                     and not p["natural_le32"] and not p["rescue_le32"]]
        weighted = mean([mean([p["D_diff"] for p in pairs if p["rep"]==i]) for i in range(32)])

        return "\n\n".join((
            "## 诊断 3　首越与资源分账",
            f"阶段 II 独立核自然支的 8 格 × 32 个配对编号中，{early}/{n}（{early/n:.2%}）在第 32 拍或更早首越。"
            f"限于窗内已越界者为 {early}/{total}（{early/total:.2%}）。这是路径计数，独立重复单位仍为 32 个编号。"
            "第 32 拍第 3 步的功能已结算，之后切边无法撤销已有首越，仍能改变后续累计损失。"
            "先列三核自然支，各核均为八格等权。损失占比按各分项总和除以累计损失总和计算。",
            table(["ρ","路径","首越","≤32","≤32 / 全部","≤32 / 首越","D 在 n<32","D 在 n≥32",
                   "D 在首越拍","D 在首越后"], timing_rows),
            "下表仅限独立核，每格 32 条路径，时间分位数限已越界者。D 差为自然减救援，末两列为自然支分项和除以该格损失总和。",
            table(["环境","臂","<32","=32","≤32","首越数","首越中位拍","≤32 / 已越界","救援首越数",
                   "D 差","D 在 n<32 占比","D 在首越拍占比"], paired_rows),
            f"自然减救援的 D 八格均值为 {weighted:+.6f}，各格均为正。自然越界而救援未越界 "
            f"{sum(p['exit_diff']==1 for p in pairs)} 对，反向 {sum(p['exit_diff']==-1 for p in pairs)} 对。"
            f"两支均在 32 后首次越界的 {len(both_late)} 对中，"
            f"{sum(p['D_diff']!=0 for p in both_late)} 对虽有 D 差却同记一次越界。"
            "早期失败只锁住小部分风险。e1 的 CA、CR 两支均全数越界，"
            "PA 的救援首越数还多 2 条。二元首越不计越界深度与持续损失，不能由 D 排序推出风险排序。",
            "全窗 D 拆为 n<32 与 n≥32，并单列 n=32。首越前按定义无损失，首越拍和严格之后分别记账。"
            "未越界保留 inf，分母为零的占比记 NOT_APPLICABLE。"
            "[逐重复分解](diag3_exit_by_rep.csv)与[分格分位数及两种占比](diag3_exit_summary.csv)同时保留损失加权占比和正损失路径占比的等权均值。"
            "[救援配对](diag3_rescue_pairs.csv)只覆盖 ρ=0。ρ=±3/4 的救援未运行，标为 UNRECOVERABLE。matched 是性状重置，单独列出。",
            "### 固定槽拨款下的会计分解",
            "逐区按真实路径重复计入通信跳数 H，磨损扣项为 H/640，取截断前的幅度。"
            "复制实耗为 64U−A−H，保护时同额转入维护，基础维护为 M 减转入。"
            "以基线每个占用槽 4 RU 任务和 2 RU 基础维护为参照，先对齐同格同 rep 的自然支，取表中前核减后核，再在每个 rep 内等权平均八格。"
            "空槽项由占用槽拍差乘基线单价得到，在位分配项为扣除该项后的投入差。以下费用均为全窗 RU。",
            table(["ρ 对比","任务差","其中空槽","其中在位分配","总维护差","基础维护差","其中空槽","其中在位分配","追加维护差","D 差"],
                  [(r["rho_a"]+" 对 "+r["rho_b"], r["task"], r["task_vacancy_term"],
                    r["task_allocation_term"], r["total_maintenance"], r["basic_maintenance"],
                    r["basic_vacancy_term"], r["basic_allocation_term"], r["extra_maintenance"], r["D"])
                   for r in grid]),
            f"从负核到正核，基础维护占总维护净变化的 {basic:.2f}%，动作追加占 {shift:.2f}%。"
            "这是带符号的资源份额，允许负值及超过 100%。当拍保护只转移复制预算，不能直接扣减当拍任务。"
            "**对 D 差的群体组成与动作因果百分比均为 UNRECOVERABLE。** 缺少个体性状和各型频率，"
            "在位分配只识别了合计投入。后续选择、空槽、设施反馈和功能阈值共同变化，不能把维护分账比例移作 D 的解释比例。",
            "[逐重复、区域、时段](diag3_trait_resource_exit_decomp.csv)中的 ALL 为全环，首越为全局量，不对区域加总。"
            "[资源组表](diag3_resource_summary.csv)按 rep 等权平均，包括各路径服务满足率分位数。"
            "[逐对核差](diag3_kernel_pairs.csv)与[八格等权差](diag3_kernel_summary.csv)保留组成、空槽和转移分项。"
        ))


SCHEMA = "SCHEMA_AUDIT.md"
REPORT = "W4_V01_LOG_DIAGNOSTICS_REPORT.md"
INDEX = "extraction_manifest.csv"


def overview(resolution, events, resources, runs, ticks):
    natural = [v for (key, _), v in resources.paths.items() if key[3] == "endo"]
    early = sum(r["exit_le32"] for r in natural)
    exits = sum(r["exit"] for r in natural)
    same = [v for k,v in resolution.pair_totals.items() if k[-1]=="endo"]
    packet = [r for r in events.rows if r["comparison"]=="A_packet"]
    alerts = events.alerts or events.post_alerts or events.extra_alerts
    prefix = ("**优先排查实现异常**。见诊断 2 告警，暂缓解释。"
              if alerts else "未见提前变化。A 缺逐拍预备段，所有分支均缺完整内存快照。")
    return "\n\n".join([
        MARK, "# W4 v0.1 既有日志诊断",
        "**W4 Diagnostic Extraction — Path 1 Design Gate; v0.4 NOT YET APPROVED; W5 & H3 LOCKED**",
        table(["设计门禁问题", "现有日志给出的边界"], [
            ("通道干预前有无状态或支出异常", prefix),
            ("是否有可分辨的传导窗口",
             f"有预算内的非饱和候选区间。A 自然支早晚史 {sum(c['pairs'] for c in same)} 对中，"
             f"全窗有 {sum(c['k'] for c in same)} 对同发包资格拍改变，"
             f"{sum(c['protect'] for c in same)} 对保护请求改变。"
             f"单包替换 {len(packet)} 对中仅 {sum(isinstance(r['estimate_n'],int) for r in packet)} 对估计出现可见差，"
             "保护与损失均未分岔。缺少将新工单尺度与可辨效果联系起来的依据。"),
            ("首越与遗传核差异能否归因",
             f"阶段 II 三核自然支共 {early}/{len(natural)}（{early/len(natural):.2%}）到第 32 拍已越界，"
             f"占已越界路径的 {early}/{exits}（{early/exits:.2%}）。早期首越不足以解释多数风险不变。"
             "可分解维护账，组成与动作各自造成的损失份额为 UNRECOVERABLE。")]),
        f"本次按[独立审计 §6](../../../00_GOVERNANCE/reviews/B1_W4_DIAGNOSTIC_AUDIT_2026-12-22.md)"
        f"读取 [v0.1 日志](../w4_exploration_v0.1/) 中 A/B 的 {runs:,} 条路径、{ticks:,} 拍。"
        "全程只读核账，逐条累计损失与原始精确分数相等，首越时刻一致。"
        "每格先按 rep 汇总再跨重复描述。32 个编号跨设置共享，保留零值、反向、尾部及未越界路径。"
        "未作新增检验。无特殊说明时比例取 0–1，D 为未除窗长的累计损失。"
        "记录缺口见[字段审计](SCHEMA_AUDIT.md)。",
    ])


def verify_output():
    with (OUT / INDEX).open(encoding="utf-8", newline="") as f:
        require(f.readline().rstrip() == MARK, INDEX)
        rows = list(csv.DictReader(f))
    expected = {p.name for p in OUT.iterdir()} - {INDEX}
    require({r["file"] for r in rows} == expected and len(rows)==len(expected), "Inventory")
    for r in rows:
        path = OUT / r["file"]
        require(path.stat().st_size == int(r["bytes"]) and digest(path)==r["sha256"], path)
        with path.open(encoding="utf-8", newline="") as f:
            require(f.readline().rstrip() == MARK, path)
            if path.suffix == ".csv":
                columns = csv.reader(f)
                width = len(next(columns))
                n = 0
                for row in columns:
                    require(len(row) == width, path)
                    n += 1
                require(n == int(r["data_rows"]), path)
    print(f"Source seal and {len(rows)} diagnostic artifacts verified.", flush=True)


def main():
    verify_source()
    require(not OUT.is_symlink() and OUT.parent.resolve()==SOURCE.parent, "Unsafe output")
    # A subsequent invocation only verifies the archive. Extraction in a clean
    # checkout requires the pre-written schema and no other files in OUT.
    if (OUT / INDEX).exists():
        verify_output()
        return
    require(list(OUT.iterdir()) == [OUT / SCHEMA], "Require schema-only diagnostic directory")
    resolution, events, resources = modules = (Resolution(), Events(), Resources())
    runs = ticks = 0
    with FILES:
        for i, batch in enumerate(batches(), 1):
            runs += len(batch)
            ticks += sum(len(path) for _, path in batch)
            for module in modules:
                module.process(batch)
            if i % 384 == 0:
                print(f"{i} job/rep blocks, {runs} paths, {ticks} ticks", flush=True)
        require((i,runs,ticks)==(2304,9984,1032192), "Incomplete extraction")
        require(len(resources.paths)==1792 and events.extra_checks==1280, "Missing branches")
        sections = [module.finish() for module in modules]
    verify_source()
    with (OUT / REPORT).open("x", encoding="utf-8") as f:
        f.write("\n\n".join([
            overview(resolution, events, resources, runs, ticks), *sections,
            "## 路径 1 的适用边界",
            "最强支持线索是持续救援下阶段 II 独立核八格的平均降损方向一致。"
            "最强限制是旧工单残差远小于设施的时序波动，单包替换没有传至保护或累计损失。"
            "首包、全历史和持续救援的干预对象不同。"
            "按[审计 §4.3、§5](../../../00_GOVERNANCE/reviews/B1_W4_DIAGNOSTIC_AUDIT_2026-12-22.md)，"
            "治理成本与制度比较已有 R07、R08 近邻，未通信的信息价值已有 C02 近邻。"
            "现有结果不足以分离中介路径或确立原创性。",
            "仅保留尺度论证资格。未解决的条件包括维护能力与折旧给出的尺度、"
            "截断和时钟下的可辨差异、外部尺度来源及预算内可达到的精度。若不能满足，应按工作流 §5 止损。"
            "[六条永久记录](../../V03_NEGATIVE_EXPLORATION_RECORD.md)继续生效。",
            "[只读抽提脚本](../../scripts/extract_w4_v01_diagnostics.py)使用 Python 3.12 标准库。"
            "抽提前后均按原清单核对 220 个文件。[输出校验表](extraction_manifest.csv)列文件字节数、数据行数及 SHA256。"
            "在已归档目录再次调用脚本只核验，不改写文件。"
        ]) + "\n")
    with (OUT / INDEX).open("x", encoding="utf-8", newline="") as f:
        f.write(MARK + "\n")
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["file","bytes","data_rows","sha256"])
        for name in sorted([SCHEMA, REPORT, *COUNTS]):
            file = OUT / name
            writer.writerow([name,file.stat().st_size,COUNTS.get(name,NA),digest(file)])
    verify_output()


if __name__ == "__main__":
    main()
