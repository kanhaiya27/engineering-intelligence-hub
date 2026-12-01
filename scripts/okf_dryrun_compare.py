"""Before/after numbers for the C50 dry runs, computed only from the recorded runs.

    python -m scripts.okf_dryrun_compare <dir> label1 label2 ...   -> <dir>/comparison.json + markdown table on stdout
"""
import json
import re
import statistics
import sys
from pathlib import Path

SRC = re.compile(r"\[src:([A-Za-z0-9_.\-]+)/([^\]#\s]+)#L(\d+)-L(\d+)\]")


def widths(text):
    return [int(b) - int(a) + 1 for _, _, a, b in SRC.findall(text or "")]


def dist(ws):
    if not ws:
        return {"n": 0}
    return {"n": len(ws), "min": min(ws), "median": statistics.median(ws), "max": max(ws),
            "over_40": sum(w > 40 for w in ws), "ge_100": sum(w >= 100 for w in ws)}


def analyse(path: Path):
    d = json.loads(path.read_text(encoding="utf-8"))
    rows, raw_w, acc_w = [], [], []
    kept = dropped = dropped_invalid = dropped_wide = dropped_nocite = 0
    tags_total = tags_invalid = 0
    wide_kind = {"module_source": 0, "doc_file": 0}
    status = {}
    tag_level = True
    overflow_provider = overflow_budget = trimmed = 0
    for c in d["concepts"]:
        rec = c["run"]["concepts"][0]
        ch = rec.get("check") or {}
        cite_calls = [x for x in c["calls"] if x.get("system", "").startswith("You add citations")]
        rw = [w for x in cite_calls for w in widths(x.get("text"))]
        aw = widths(" ".join(f"[src:{r}]" for r in ch.get("citations", [])))
        raw_w += rw
        acc_w += aw
        k = ch.get("kept_sentences", 0)
        dr = ch.get("dropped_sentences", [])
        inv = [x for x in dr if x["reason"].startswith("invalid citation")]
        wide = [x for x in inv if "too wide" in x["reason"]]
        kept += k
        dropped += len(dr)
        dropped_invalid += len(inv)
        dropped_wide += len(wide)
        dropped_nocite += sum(x["reason"] == "no citation" for x in dr)
        if "tags_total" in ch:
            tags_total += ch["tags_total"]
            tags_invalid += ch["tags_invalid"]
        elif ch:
            tag_level = False
        for w in c["run"].get("width_rejections", []):
            wide_kind["module_source" if w["ref"].split("#")[0].endswith(".py") else "doc_file"] += 1
        status[rec["status"]] = status.get(rec["status"], 0) + 1
        reason = rec.get("reason") or ""
        overflow_provider += "num_ctx" in reason and "over token budget" not in reason
        overflow_budget += reason.startswith("over token budget")
        b = (rec.get("budget") or {})
        trimmed += any((b.get(p) or {}).get("trimmed") for p in ("draft", "cite"))
        rows.append({"concept": rec["concept_id"].replace("code/fastapi/", ""), "attempt": c["attempt"],
                     "status": rec["status"], "reason": reason[:160],
                     "draft_prompt_tokens_ollama": rec["draft_input_tokens"],
                     "cite_prompt_tokens_ollama": rec["cite_input_tokens"],
                     "cite_prompt_tokens_counted": (b.get("cite") or {}).get("tokens_sent"),
                     "cite_prompt_tokens_full": (b.get("cite") or {}).get("tokens_full"),
                     "line_cap": (b.get("cite") or {}).get("line_cap"),
                     "draft_line_cap": (b.get("draft") or {}).get("line_cap"),
                     "kept": k, "dropped": len(dr), "dropped_invalid_citation": len(inv), "dropped_too_wide": len(wide),
                     "raw_tag_widths": dist(rw), "accepted_citation_widths": aw,
                     "peak_temp_c": c["peak_temp_c"], "thermal_slowdown": c["thermal_slowdown"],
                     "draft_ms": rec["draft_ms"], "cite_ms": rec["cite_ms"]})
    checked = kept + dropped
    strata = {}
    if d.get("concepts_file"):
        sample = json.loads(Path(d["concepts_file"]).read_text(encoding="utf-8"))
        where = {cid: st["stratum"] for st in sample["strata_detail"] for cid in st["picked"]}
        for c in d["concepts"]:
            rec = c["run"]["concepts"][0]
            ch = rec.get("check") or {}
            st = strata.setdefault(str(where.get(rec["concept_id"])), {"concepts": 0, "kept": 0, "checked": 0,
                                                                       "too_wide": 0, "status": {}})
            st["concepts"] += 1
            st["kept"] += ch.get("kept_sentences", 0)
            st["checked"] += ch.get("kept_sentences", 0) + len(ch.get("dropped_sentences", []))
            st["too_wide"] += ch.get("tags_too_wide", 0)
            st["status"][rec["status"]] = st["status"].get(rec["status"], 0) + 1
    return {"label": d["label"], "bundle": d.get("bundle", "eih"), "code": d.get("code"), "status": status,
            "too_wide_by_kind": wide_kind, "by_stratum": strata, "model_digests": sorted({c["run"]["model_digest"] for c in d["concepts"]
                                                          if c["run"]["model_digest"]}),
            "concepts": rows, "overflow_refused_by_provider": overflow_provider,
            "overflow_refused_by_budget": overflow_budget, "concepts_trimmed_to_budget": trimmed,
            "raw_tag_widths": dist(raw_w), "accepted_citation_widths": dist(acc_w),
            "sentences_checked": checked, "sentences_kept": kept, "sentences_dropped": dropped,
            "dropped_invalid_citation": dropped_invalid, "dropped_too_wide": dropped_wide,
            "dropped_no_citation": dropped_nocite,
            "invalid_citation_rate_sentences": round(dropped_invalid / checked, 4) if checked else None,
            "tags_total": tags_total if tag_level else None, "tags_invalid": tags_invalid if tag_level else None,
            "invalid_citation_rate_tags": round(tags_invalid / tags_total, 4) if tag_level and tags_total else None,
            "gpu": {k: d[k] for k in ("gpu_samples", "gpu_peak_c", "gpu_samples_above_85c", "thermal_slowdown_samples")},
            "events": d["events"]}


def main():
    out = Path(sys.argv[1])
    res = [analyse(out / f"dryrun_{lab}.json") for lab in sys.argv[2:]]
    (out / "comparison.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    for r in res:
        print(f"\n== {r['label']}  digest {r['model_digests']}")
        for c in r["concepts"]:
            print(f"  {c['concept'][:58]:58} {c['status']:12} cite_tok(ollama)={c['cite_prompt_tokens_ollama']:>6} "
                  f"counted={c['cite_prompt_tokens_counted']} full={c['cite_prompt_tokens_full']} cap={c['line_cap']} "
                  f"kept={c['kept']} drop={c['dropped']} inv={c['dropped_invalid_citation']} wide={c['dropped_too_wide']} "
                  f"acc_w={c['accepted_citation_widths']} peak={c['peak_temp_c']}")
            if c["reason"] and c["status"] == "failed":
                print("     reason:", c["reason"])
        for k in ("bundle", "code", "status", "too_wide_by_kind", "by_stratum", "overflow_refused_by_provider", "overflow_refused_by_budget", "concepts_trimmed_to_budget",
                  "raw_tag_widths", "accepted_citation_widths", "sentences_checked", "sentences_kept",
                  "dropped_invalid_citation", "dropped_too_wide", "dropped_no_citation",
                  "invalid_citation_rate_sentences", "tags_total", "tags_invalid", "invalid_citation_rate_tags",
                  "gpu", "events"):
            print(f"  {k}: {r[k]}")


if __name__ == "__main__":
    main()
