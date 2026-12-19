#!/usr/bin/env python3
"""Fetch recent Mark Six draw numbers into a tiny static JSON feed ($0 hosting)."""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import pathlib
import sys
import urllib.request

HKJC_GRAPHQL_URL = "https://info.cld.hkjc.com/graphql/base/"
HKJC_QUERY = """fragment lotteryDrawsFragment on LotteryDraw {
    id
    year
    no
    openDate
    closeDate
    drawDate
    status
    snowballCode
    snowballName_en
    snowballName_ch
    lotteryPool {
      sell
      status
      totalInvestment
      jackpot
      unitBet
      estimatedPrize
      derivedFirstPrizeDiv
      lotteryPrizes {
        type
        winningUnit
        dividend
      }
    }
    drawResult {
      drawnNo
      xDrawnNo
    }
  }
        query marksixResult($lastNDraw: Int, $startDate: String, $endDate: String, $drawType: LotteryDrawType) {
            lotteryDraws(lastNDraw: $lastNDraw, startDate: $startDate, endDate: $endDate, drawType: $drawType) {
              ...lotteryDrawsFragment
            }
        }"""


def parse_draw_date(raw: str) -> str:
    cleaned = raw.split("+")[0].split("T")[0].strip()
    if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
        return cleaned
    if "/" in cleaned:
        parts = cleaned.split("/")
        if len(parts) == 3 and len(parts[2]) == 4:
            return f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
    raise ValueError(f"Unsupported drawDate format: {raw!r}")


def fetch_latest_draws(limit: int = 20) -> list[dict]:
    payload = json.dumps(
        {
            "operationName": "marksixResult",
            "variables": {
                "lastNDraw": limit,
                "startDate": None,
                "endDate": None,
                "drawType": "All",
            },
            "query": HKJC_QUERY,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        HKJC_GRAPHQL_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": "https://bet.hkjc.com",
            "Referer": "https://bet.hkjc.com/",
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Unexpected HTTP status {resp.status}")
        raw_bytes = resp.read()
        if raw_bytes[:2] == b"\x1f\x8b":
            raw_bytes = gzip.decompress(raw_bytes)
        data = json.loads(raw_bytes.decode("utf-8"))

    if data.get("errors"):
        raise RuntimeError(f"GraphQL errors: {data['errors']}")

    raw_draws = (data.get("data") or {}).get("lotteryDraws") or []
    results: list[dict] = []
    for item in raw_draws:
        draw_result = item.get("drawResult") or {}
        raw_mains = draw_result.get("drawnNo") or []
        extra_raw = draw_result.get("xDrawnNo")
        if len(raw_mains) != 6 or extra_raw in (None, ""):
            continue
        try:
            mains = [int(n) for n in raw_mains]
            extra = int(extra_raw)
            date_str = parse_draw_date(str(item.get("drawDate") or ""))
        except (ValueError, TypeError):
            continue
        if len(set(mains)) != 6 or any(n < 1 or n > 49 for n in mains):
            continue
        if extra < 1 or extra > 49 or extra in mains:
            continue
        year = str(item.get("year") or "").strip()
        no = str(item.get("no") or "").strip()
        short_year = year[-2:] if len(year) >= 2 else year
        draw_id = f"{short_year}/{no.zfill(3)}" if short_year and no else str(item.get("id") or "").strip()
        results.append(
            {
                "id": draw_id,
                "date": date_str,
                "numbers": sorted(mains),
                "extra": extra,
            }
        )

    if not results:
        raise RuntimeError("No valid draws returned by upstream endpoint")
    results.sort(key=lambda d: (d["date"], d["id"]), reverse=True)
    return results[:limit]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="docs/draws.json")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    draws = fetch_latest_draws(limit=args.limit)
    hk_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    feed = {
        "updatedAt": hk_now.strftime("%Y-%m-%d %H:%M HKT"),
        "draws": draws,
    }
    output_path = pathlib.Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(feed, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(output_path)
    print(f"Wrote {len(draws)} draws to {output_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"sync_draws failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
