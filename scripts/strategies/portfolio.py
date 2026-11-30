"""포트폴리오 공통: 업종 비중 상한."""
import config as C


def sector_cap(weights: dict, sector_of: dict, cap: float = None) -> tuple[dict, list]:
    """업종별 (롱) 비중 합이 cap 을 넘으면 그 업종 종목들을 비례 축소, 남는 몫은 현금. 반환: (비중, 축소 내역)."""
    cap = C.SECTOR_CAP if cap is None else cap
    by = {}
    for t, w in weights.items():
        if w > 0:
            by.setdefault(sector_of.get(t) or "미분류", []).append(t)
    out, log = dict(weights), []
    for sec, ts in by.items():
        if sec == "미분류":
            continue
        tot = sum(weights[t] for t in ts)
        if tot > cap + 1e-9:
            f = cap / tot
            for t in ts:
                out[t] = weights[t] * f
            log.append({"sector": sec, "before": tot, "after": cap})
    return out, log
