"""Online-Kalkulation pro Verkaufseinheit, unabhängig vom Ladenpreis."""
import math
from decimal import Decimal, ROUND_HALF_UP


def _format(value, digits=2):
    return f"{value:.{digits}f}".replace(".", ",")


def recommend(floor, market, discount):
    if not floor > 0 or not market > 0 or not 0 <= discount < 100:
        return None
    target = Decimal(str(market)) * (1 - Decimal(str(discount)) / 100)
    return max(floor, float(target.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))


def labor_cost(cfg):
    if not cfg.get("include_work"):
        return 0.0
    return cfg["pack_minutes"] * cfg["hourly_cost"] / 60


def _calc_floor_vk(ek_net, qty, cfg):
    """Mindest-Brutto-VK für eBay, der Ziel-DB % UND Mindest-DB € einhält."""
    if ek_net <= 0 or qty < 1:
        return 0.0
    vat = 1.0 + cfg["vat_pct"] / 100.0
    ship_net = cfg["ebay_ship_gross"] / vat + labor_cost(cfg)
    fee_pct = cfg["ebay_fee_pct"] / 100.0
    fee_fix = cfg["ebay_fee_fix"]
    target_pct = cfg["ebay_target_db_pct"] / 100.0
    min_db_eur = cfg["ebay_min_db_eur"]

    fixed_sum = qty * ek_net + ship_net + fee_fix
    d_abs = (1.0 / vat) - fee_pct
    d_pct = ((1.0 - target_pct) / vat) - fee_pct
    if d_abs <= 0 or d_pct <= 0:
        return 0.0
    p1 = (fixed_sum + min_db_eur) / d_abs
    p2 = fixed_sum / d_pct
    return round(math.ceil(max(p1, p2) * 100.0 - 1e-9) / 100.0, 2)


def _calc_offer_margin(ek_net, qty, vk_gross, konk_unit, cfg):
    vat = 1.0 + cfg["vat_pct"] / 100.0
    ship_net = cfg["ebay_ship_gross"] / vat + labor_cost(cfg)
    fee_pct = cfg["ebay_fee_pct"] / 100.0
    fee_fix = cfg["ebay_fee_fix"]
    floor_vk = _calc_floor_vk(ek_net, qty, cfg)

    min_qty = 0
    if ek_net > 0 and konk_unit > 0:
        p_target = konk_unit * (1.0 - cfg["ebay_undercut_pct"] / 100.0)
        denom_pct = (p_target * (1.0 - cfg["ebay_target_db_pct"] / 100.0)) / vat - p_target * fee_pct - ek_net
        denom_abs = (p_target / vat) - p_target * fee_pct - ek_net
        if denom_pct > 0 and denom_abs > 0:
            n1 = math.ceil((ship_net + fee_fix) / denom_pct)
            n2 = math.ceil((ship_net + fee_fix + cfg["ebay_min_db_eur"]) / denom_abs)
            min_qty = max(1, n1, n2)
        else:
            min_qty = -1

    if ek_net <= 0 or vk_gross <= 0:
        return {
            "floor_vk": floor_vk,
            "min_qty": min_qty,
            "unit_vk": 0.0,
            "ebay_fee": 0.0,
            "db": 0.0,
            "db_pct": 0.0,
            "margin_ok": False,
            "above_market": False,
            "margin_state": "missing",
            "margin_msg": "EK/VK fehlt",
        }

    rev_net = vk_gross / vat
    ebay_fee = round(vk_gross * fee_pct + fee_fix, 2)
    db = round(rev_net - qty * ek_net - ship_net - ebay_fee, 2)
    db_pct = round((db / rev_net) * 100.0, 1) if rev_net > 0 else 0.0
    unit_vk = round(vk_gross / qty, 4)
    above_market = konk_unit > 0 and round(vk_gross, 2) > round(konk_unit * qty, 2)

    if db <= 0:
        state = "bad"
        msg = f"Verlust: {_format(db)} €" if db < 0 else "Kein Deckungsbeitrag"
    elif floor_vk > 0 and vk_gross >= floor_vk and db >= cfg["ebay_min_db_eur"] and db_pct >= cfg["ebay_target_db_pct"]:
        state = "ok"
        msg = f"{_format(db)} € ({_format(db_pct, 1)} %)"
    else:
        state = "warn"
        msg = f"Knapp: {_format(db)} € ({_format(db_pct, 1)} %)"

    return {
        "floor_vk": floor_vk,
        "min_qty": min_qty,
        "unit_vk": unit_vk,
        "ebay_fee": ebay_fee,
        "db": db,
        "db_pct": db_pct,
        "margin_ok": state == "ok",
        "above_market": above_market,
        "margin_state": state,
        "margin_msg": msg,
    }
