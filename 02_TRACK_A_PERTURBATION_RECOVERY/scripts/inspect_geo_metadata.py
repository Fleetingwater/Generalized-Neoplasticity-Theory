"""Inspect GEO sample annotations only. No expression, FASTQ or W4 analysis.

python3 inspect_geo_metadata.py --gse GSE222193 [--out DIR]
python3 inspect_geo_metadata.py --gse GSE224679 --local-file FILE [--local-file FILE ...]
--local-file accepts plain/gzip Series Matrix headers or GEO brief SOFT.
Repeat it for all platforms. Existing outputs are never replaced.
"""

import collections
import csv
import gzip
import io
import json
import pathlib
import urllib.request


TRACK = pathlib.Path(__file__).resolve().parents[1]
SERIES = ("GSE222193", "GSE224679")
# Only these small matrices were listed by NCBI FTP on 2026-12-22.
FTP_STEMS = {"GSE222193": ("GSE222193",),
             "GSE224679": ("GSE224679-GPL18573", "GSE224679-GPL19057")}
LIMIT = 2 * 1024 * 1024
FIELDS = ("Sample_geo_accession", "Sample_title", "Sample_source_name_ch1",
          "Sample_characteristics_ch1", "Sample_library_strategy", "Sample_type")
GSM, TITLE, SOURCE, CHARS, STRATEGY, TYPE = FIELDS
UNKNOWN = "未标注"


def options(argv):
    opts, files = {}, []
    if len(argv) % 2:
        raise ValueError("每个选项都需要一个值")
    for key, value in zip(argv[::2], argv[1::2]):
        if not value or value.startswith("--"):
            raise ValueError(f"{key} 缺少有效参数")
        if key == "--local-file":
            files.append(pathlib.Path(value).expanduser())
        elif key in ("--gse", "--out") and key not in opts:
            opts[key] = value
        else:
            raise ValueError(f"未知或重复选项 {key}")
    gse = opts.get("--gse", "").upper()
    if gse not in SERIES:
        raise ValueError("--gse 仅支持 GSE222193 或 GSE224679")
    out = pathlib.Path(opts.get("--out", TRACK / "outputs")).expanduser().resolve()
    if {".git", "01_frozen_data", "99_archive"} & {p.lower() for p in out.parts}:
        raise ValueError("输出目录位于受保护路径，请另选 --out")
    return gse, out, files


def brief_url(gse):
    return ("https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?"
            f"acc={gse}&targ=gsm&view=brief&form=text")


def matrix_dir(gse):
    return f"https://ftp.ncbi.nlm.nih.gov/geo/series/{gse[:-3]}nnn/{gse}/matrix/"


def fetch(url, limit=LIMIT):
    # Only call for the fixed GEO brief endpoint or whitelisted small matrix files.
    request = urllib.request.Request(url, headers={"Accept-Encoding": "identity"})
    with urllib.request.urlopen(request, timeout=20) as response:
        size = response.headers.get("Content-Length")
        if size and int(size) > limit:
            raise ValueError("服务器声明的文件过大，已停止")
        if url.startswith("https:") and url.endswith(".gz") and not size:
            raise ValueError("无法确认压缩文件大小，已跳过")
        data = response.read(limit + 1)
        if len(data) > limit or (size and len(data) != int(size)):
            raise ValueError("响应越限或不完整")
        return data


def matrix_urls(gse):
    # GEO may publish one Series Matrix per GPL. Do not follow arbitrary links.
    base = matrix_dir(gse)
    index = fetch(base, 65536).decode("utf-8")
    suffix = "_series_matrix.txt.gz"
    names = set()
    for part in index.split('href="')[1:]:
        name = part.split('"', 1)[0].rsplit("/", 1)[-1]
        if not name.endswith(suffix):
            continue
        stem = name[:-len(suffix)]
        if stem == gse or (stem.startswith(gse + "-GPL") and stem[len(gse) + 4:].isdigit()):
            names.add(name)
    if not names:
        raise ValueError("目录未列出可核对的 Series Matrix")
    if len(names) > 1:
        names.discard(gse + suffix)
    return [base + name for name in sorted(names)]


def header_lines(raw):
    """Bound decompression as well as transport. Never parse an expression table."""
    compressed = raw.read(2) == b"\x1f\x8b"
    raw.seek(0)
    stream = gzip.GzipFile(fileobj=raw) if compressed else raw
    remaining = 8 * LIMIT
    while True:
        line = stream.readline(remaining + 1)
        if not line:
            break
        remaining -= len(line)
        if remaining < 0:
            raise ValueError("元数据头部过大")
        text = line.decode("utf-8-sig").rstrip("\r\n")
        if text.lower().startswith(("!sample_table_begin", "!platform_table_begin")):
            raise ValueError("SOFT 含数据表，不能保证完整样本覆盖，请使用 brief 或 Series Matrix")
        if text.lower().startswith(("!series_matrix_table_begin", '"id_ref"', "id_ref\t")):
            break
        if text.lstrip().startswith("<"):
            raise ValueError("收到网页，未取得 GEO 文本元数据")
        if text:
            yield text


def parse(raw, gse):
    """Transpose matrix columns or read one brief SOFT block per GSM."""
    columns, records, series = [], [], set()
    record = None
    for line in header_lines(raw):
        key, sep, value = line.partition(" = ")
        if sep and key.startswith("^"):
            record = None
            if key == "^SAMPLE":
                record = collections.defaultdict(list)
                record[GSM].append(value.strip())
                records.append(record)
            elif key == "^SERIES":
                series.add(value.strip())
        elif sep and key == "!Series_geo_accession":
            series.add(value.strip())
        elif record is not None and sep and key.startswith("!Sample_"):
            if key == "!Sample_geo_accession":
                if value.strip() != record[GSM][0]:
                    raise ValueError("SOFT 样本编号冲突")
            else:
                record[key[1:]].append(value.strip())
        elif line.startswith(("!Sample_", "!Series_geo_accession\t")) and "\t" in line:
            field, *values = next(csv.reader([line], delimiter="\t", strict=True))
            if field == "!Series_geo_accession":
                series.update(v.strip() for v in values if v.strip())
            else:
                columns.append((field[1:], values))

    if series and gse not in series:
        raise ValueError(f"文件内系列编号与 {gse} 不符")
    if columns:
        if records:
            raise ValueError("混合了 SOFT 和 Series Matrix 格式")
        width = len(columns[0][1])
        records = [collections.defaultdict(list) for _ in range(width)]
        for field, values in columns:
            if len(values) != width:
                raise ValueError(f"{field} 样本列数不一致，停止以防错位")
            for record, value in zip(records, values):
                record[field].append(value)
    if not records or not any(set(r) - {GSM} for r in records):
        raise ValueError("未找到样本元数据，检查文件格式与访问权限")
    for record in records:
        memberships = record.get("Sample_series_id", [])
        if memberships and gse not in memberships:
            raise ValueError(f"样本所属系列与 {gse} 不符")
    return records


def online(gse):
    url = brief_url(gse)
    brief, failures = [], []
    try:
        brief = parse(io.BytesIO(fetch(url)), gse)
        if any(any(map(present, r.get(CHARS, []))) for r in brief):
            return brief, [url]
        failures.append("brief 缺少样本特征")
    except Exception as error:
        failures.append(f"brief 接口 {error}")

    for scheme in ("https", "ftp"):
        try:
            if scheme == "https":
                urls = matrix_urls(gse)
                remaining = LIMIT
            else:
                # Anonymous FTP does not always announce a file size. Restrict
                # both the filenames and the aggregate bytes read on this path.
                base = matrix_dir(gse).replace("https:", "ftp:")
                urls = [base + stem + "_series_matrix.txt.gz" for stem in FTP_STEMS[gse]]
                remaining = 65536
            records = []
            for matrix in urls:
                data = fetch(matrix, remaining)
                remaining -= len(data)
                records.extend(parse(io.BytesIO(data), gse))
            if brief and {r[GSM][0] for r in brief} != {r[GSM][0] for r in records}:
                raise ValueError("brief 与分平台矩阵的样本集合不一致")
            return records, urls
        except Exception as error:
            failures.append(f"{scheme} 矩阵 {error}")
    details = "。".join(failures)
    if brief:
        return brief, [url, f"**样本特征缺失，矩阵补查未通过** {details}"]
    raise ValueError(
        f"GEO 元数据获取失败。{details}。\n"
        f"离线方式：从 {matrix_dir(gse)} 手动获取小型 *_series_matrix.txt.gz，"
        "多平台时逐个追加 --local-file。不要下载 RAW、表达矩阵或 FASTQ。\n"
        f'python3 "{__file__}" --gse {gse} --local-file <文件路径> --out <新目录>'
    )


def present(text):
    return text.strip().casefold() not in ("", "na", "n/a", "none", "null", "not provided")


def assay(row):
    """Keep the submitted library strategy separate from assay hints."""
    candidates = []
    for field in (TITLE, CHARS, STRATEGY, "Sample_library_source", SOURCE):
        text = row.get(field, "").casefold()
        compact = "".join(c for c in text if c.isalnum())
        if "scrnaseq" in compact or ("singlecell" in compact and
                                    ("rna" in compact or "rna" in row[STRATEGY].lower())):
            return "scRNA-seq", field
        candidates.append((field, compact))
    for field, compact in candidates:
        for token, label in (("cutrun", "CUT&RUN"), ("cutandrun", "CUT&RUN"),
                             ("cuttag", "CUT&Tag"), ("atacseq", "ATAC-seq"),
                             ("chipseq", "ChIP-seq"), ("rnaseq", "RNA-seq"),
                             ("wgs", "WGS"), ("gdna", "gDNA")):
            if token in compact:
                return label, field
    if present(row[STRATEGY]):
        return row[STRATEGY], STRATEGY
    return UNKNOWN, ""


def condition(features, title):
    keys = ("treatment", "condition", "perturb", "recovery", "withdraw", "washout",
            "time", "duration", "genotype", "exposure", "group", "disease", "stage",
            "induction", "stimulus", "intervention", "temperature", "phenotype")
    labels, treatments, times = [], [], []
    for feature in features:
        key, sep, val = feature.partition(":")
        if not sep:
            key, sep, val = feature.partition("=")
        if sep and present(val) and any(k in key.casefold() for k in keys):
            labels.append(feature.strip())
            if any(k in key.casefold() for k in ("time", "duration", "recovery", "washout")):
                times.append(feature.strip())
            if any(k in key.casefold() for k in ("treatment", "condition", "perturb", "intervention")):
                treatments.append(feature.strip())
    words = "".join(c if c.isalnum() else " " for c in title.casefold()).split()
    hits = [w for w in ("control", "untreated", "baseline", "treated", "treatment",
                        "perturbation", "transient", "constant", "continuous", "recovery",
                        "recovered", "withdrawal", "washout", "rescue", "wt") if w in words]
    return {"condition_hint": " / ".join(sorted(set(labels))) or UNKNOWN,
            "title_hint": " / ".join(hits),
            "treatment_label": " / ".join(treatments),
            "time_label": " / ".join(times)}


def inventory(records, gse):
    seen, rows = set(), []
    for record in records:
        ids = record.get(GSM, [])
        if len(ids) != 1 or not ids[0].startswith("GSM") or not ids[0][3:].isdigit():
            raise ValueError("缺失或无效的 GSM 编号")
        if ids[0] in seen:
            raise ValueError(f"重复 GSM {ids[0]}，请核查平台或输入文件")
        seen.add(ids[0])
        row = dict.fromkeys(FIELDS, "")
        for field, values in record.items():
            if field.startswith("Sample_contact_"):
                continue
            # Preserve repeated fields in source order. Empty cells retain their position.
            row[field] = (json.dumps(values, ensure_ascii=False)
                          if field == CHARS or len(values) > 1 else values[0])
        row["series"] = gse
        row["assay_hint"], row["assay_source"] = assay(row)
        row.update(condition(record.get(CHARS, []), row[TITLE]))
        row["condition_source"] = CHARS if row["condition_hint"] != UNKNOWN else ""
        if not row["condition_source"] and row["title_hint"]:
            row["condition_hint"] = "标题线索 " + row["title_hint"]
            row["condition_source"] = TITLE
        row["missing_fields"] = ", ".join(
            field for field in FIELDS if not any(map(present, record.get(field, []))))
        rows.append(row)
    return rows


def summary(gse, rows, sources):
    lines = [f"# {gse} 样本元数据核查", "", "**W2 PENDING**",
             f"总样本数为 {len(rows)} 个唯一 GSM（本次输入的 assay sample）。",
             "计数不能直接用作独立个体、生物学重复或真实纵向随访数。", "",
             "## 输入", ""]
    lines.extend(f"- {source}" for source in sources)
    lines.extend(["", "请与 GEO 目录、全部平台和原文样本表核对覆盖范围。"])
    if gse == "GSE222193":
        lines.append("台账目录参考为 126 个 assay sample。" +
                     ("数量一致仍需核对样本身份。" if len(rows) == 126 else
                      "**与参考数不同，请检查平台缺失、输入范围或目录更新。**"))
    lines += ["", "## 计数口径", "",
              "策略和类型保留提交者标注。组学线索来自标题、特征、策略、文库或样本来源的关键词，"
              "处理与恢复条件优先采用特征中的处理、时间、基因型等标签组合。"
              "标题线索和未标注项须人工复核，不能据此确认撤除、恢复或稳态。",
              "CSV 中特征及多值字段以 JSON 数组保留顺序。缺失提示针对原始字段，分组线索不补填原值。"]
    for field, name in (("assay_hint", "组学线索"), (STRATEGY, "文库策略"),
                        (TYPE, "样本类型"), ("treatment_label", "明确的处理标签"),
                        ("time_label", "时间与恢复标签（保留原单位）"),
                        ("condition_hint", "处理与恢复条件"),
                        ("title_hint", "标题中的处理与恢复线索（单列复核）"),
                        ("Sample_platform_id", "平台")):
        counts = collections.Counter(row.get(field, "") if present(row.get(field, ""))
                                     else UNKNOWN for row in rows)
        lines += ["", f"## {name}", "", "| 分类 | GSM 数 |", "| --- | ---: |"]
        for label, count in counts.most_common():
            label = " ".join(label.split()).replace("|", r"\|")
            lines.append(f"| {label} | {count} |")
    cross = collections.Counter((r["time_label"], r["assay_hint"]) for r in rows if r["time_label"])
    if cross:
        lines += ["", "## 时间与组学覆盖", "", "仅列有时间标签的记录。发育时间与撤除后时间分开解释。",
                  "", "| 时间标签 | 组学线索 | GSM 数 |", "| --- | --- | ---: |"]
        for (time, hint), count in sorted(cross.items()):
            time, hint = time.replace("|", r"\|"), hint.replace("|", r"\|")
            lines.append(f"| {time} | {hint} | {count} |")
    lines += ["", "## 缺失字段提示", "", "| 字段 | 缺失 GSM 数 |", "| --- | ---: |"]
    for field in FIELDS:
        n = sum(field in r["missing_fields"].split(", ") for r in rows)
        lines.append(f"| {field} | {n} |")
    return "\n".join(lines) + "\n"


def main(argv):
    if argv in (["--help"], ["-h"]):
        print(__doc__)
        return
    gse, out, files = options(argv)
    table = out / f"{gse}_sample_inventory.csv"
    report = out / f"{gse}_identifiability_summary.md"
    if any(p.exists() or p.is_symlink() for p in (table, report)):
        raise FileExistsError("目标文件已存在，请用 --out 指定新目录，禁止覆盖")
    if files:
        records = []
        for path in files:
            with path.open("rb") as raw:
                records.extend(parse(raw, gse))
        sources = [p.name for p in files]
    else:
        records, sources = online(gse)
    rows = inventory(records, gse)
    markdown = summary(gse, rows, sources)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    out.mkdir(parents=True, exist_ok=True)
    with table.open("x", encoding="utf-8", newline="") as dest:
        writer = csv.DictWriter(dest, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with report.open("x", encoding="utf-8") as dest:
        dest.write(markdown)
    print(f"{len(rows)} GSM\n{table}\n{report}")


if __name__ == "__main__":
    try:
        # CPython's urllib.request already exposes sys. Keep the seven-import
        # constraint isolated here. Library callers can supply main(argv) directly.
        main(urllib.request.sys.argv[1:])
    except Exception as error:
        raise SystemExit(f"核查失败：{error}") from None
