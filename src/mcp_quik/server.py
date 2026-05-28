"""
MCP stdio: инструменты для QUIK (QUIKSharp Lua).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import traceback
from typing import Any

from mcp.server.fastmcp import FastMCP

from mcp_quik.quik_client import MinimalQuikSharp, portfolio_payload, portfolio_to_json

logging.basicConfig(level=logging.WARNING)
_LOG = logging.getLogger("mcp_quik")


def _conn_params() -> tuple[str, int, int]:
    host = os.environ.get("QUIK_HOST", "127.0.0.1")
    req = int(os.environ.get("QUIK_REQUESTS_PORT", "34130"))
    cb = int(os.environ.get("QUIK_CALLBACKS_PORT", "34131"))
    return host, req, cb


def _tool_error(message: str, detail: str | None = None) -> str:
    err: dict[str, Any] = {"ok": False, "error": message}
    if detail:
        err["detail"] = detail
    return portfolio_to_json(err)


mcp = FastMCP(
    name="quik",
    instructions=(
        "QUIK через QUIKSharp (Lua): нужны QUIK и QuikSharp.lua. "
        "Заявки: quik_place_market_order (TYPE=M), quik_place_limit_order (TYPE=L); "
        "стоп-лимит (простой): quik_place_stop_limit_order (NEW_STOP_ORDER, STOPPRICE+PRICE); "
        "тэйк-профит: quik_place_take_profit_stop_order; тэйк-профит+стоп-лимит: quik_place_tp_sl_bracket_order; "
        "снятие: quik_kill_order, quik_kill_stop_order; "
        "списки: quik_get_portfolio (include_orders, include_stop_orders), quik_get_stop_orders; "
        "FORTS: quik_get_futures_limits (cbplimit по trdaccid, опц. getFuturesLimit), quik_get_futures_holdings; "
        "опционы/стакан (read-only): quik_get_option_board (SPBOPT|база фьючерса), quik_get_quote_level2, quik_get_param_ex; "
        "прочее: quik_send_transaction (сырая таблица транзакции QUIK); quik_move_orders (MOVE_ORDERS, в основном FORTS). "
        "QUANTITY в QUIK — в лотах; в place_* shares — штуки, кратно lot_size."
    ),
)


def _int_lof(x: Any) -> int:
    return int(float(x))


def _fmt_price(px: float) -> str:
    s = f"{float(px):.6f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _new_trans_id() -> int:
    return int(time.time() * 1000) % 1_000_000_000


def _tx_result(
    res: dict,
    request: dict[str, Any],
    note: str,
    host: str,
    req_p: int,
    cb_p: int,
) -> dict[str, Any]:
    err_cmd = res.get("cmd")
    ok = err_cmd not in ("lua_error", "lua_transaction_error") and res.get("data") is True
    out: dict[str, Any] = {
        "ok": ok,
        "request": request,
        "response": res,
        "note": note,
        "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
    }
    if err_cmd in ("lua_error", "lua_transaction_error"):
        out["ok"] = False
    return out


def _get_lots_or_err(
    client: MinimalQuikSharp,
    class_code: str,
    sec_code: str,
    shares: int,
) -> tuple[int, int] | dict[str, Any]:
    si = client.get_security_info(class_code, sec_code)
    if "data" not in si or not si.get("data"):
        return {"ok": False, "error": "getSecurityInfo", "raw": si}
    data = si["data"]
    lot_size = _int_lof(data.get("lot_size", 1) or 1)
    if lot_size < 1:
        lot_size = 1
    if shares % lot_size != 0:
        return {
            "ok": False,
            "error": f"Кол-во акций {shares} не кратно лоту {lot_size} (лот = {lot_size} шт).",
            "lot_size": lot_size,
            "sec_code": sec_code,
        }
    return (shares // lot_size, lot_size)


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _resolve_cc_acc(client_code: str | None, account: str | None) -> tuple[str, str]:
    cc = (client_code or _env("QUIK_CLIENT_CODE")).strip()
    acc = (account or _env("QUIK_ACCOUNT")).strip()
    if not cc or not acc:
        raise ValueError(
            "Укажите client_code и account в вызове инструмента "
            "или задайте QUIK_CLIENT_CODE и QUIK_ACCOUNT в окружении MCP."
        )
    return cc, acc


def _default_firmid() -> str:
    return _env("QUIK_FIRM_ID")


def _resolve_forts_trdaccid(trdaccid: str | None) -> str | None:
    """Пустая строка — без фильтра; None — из QUIK_FORTS_TRDACCID или все счета."""
    if trdaccid == "":
        return None
    if trdaccid is not None:
        tid = trdaccid.strip()
        return tid or None
    env_tid = _env("QUIK_FORTS_TRDACCID")
    return env_tid or None


def _float_field(row: dict[str, Any], key: str) -> float:
    try:
        return float(row.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def _futures_limits_payload(
    client: MinimalQuikSharp,
    *,
    trdaccid: str | None,
    firmid: str | None,
    include_limit_detail: bool,
    cbplimit_threshold_rub: float | None,
) -> dict[str, Any]:
    """Снимок FORTS-лимитов: getFuturesClientLimits + опционально getFuturesLimit по типам."""
    firm = (firmid or _default_firmid()).strip()
    acc_filter = _resolve_forts_trdaccid(trdaccid)

    raw = client.get_futures_client_limits()
    rows: list[dict[str, Any]] = []
    data = raw.get("data") if isinstance(raw, dict) else None
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                rows.append(item)

    if acc_filter:
        rows = [r for r in rows if str(r.get("trdaccid") or "") == acc_filter]

    limit_detail: dict[str, Any] = {}
    if include_limit_detail and rows:
        targets = {str(r.get("trdaccid") or ""): r for r in rows if r.get("trdaccid")}
        for acc_id, _row in targets.items():
            per_acc: dict[str, Any] = {}
            for lt in (0, 1, 2, 365):
                for cur in ("", "SUR", "RUB"):
                    key = f"{lt}|{cur or 'empty'}"
                    try:
                        r = client.get_futures_limit(firm, acc_id, lt, cur)
                        per_acc[key] = r.get("data")
                    except Exception as e:
                        per_acc[key] = {"error": str(e)}
            limit_detail[acc_id] = per_acc

    accounts_summary: list[dict[str, Any]] = []
    for row in rows:
        cbp = _float_field(row, "cbplimit")
        summary: dict[str, Any] = {
            "trdaccid": row.get("trdaccid"),
            "firmid": row.get("firmid") or firm,
            "cbplimit": cbp,
            "cbplplanned": _float_field(row, "cbplplanned"),
            "cbplused": _float_field(row, "cbplused"),
            "cbplused_for_orders": _float_field(row, "cbplused_for_orders"),
            "cbplused_for_positions": _float_field(row, "cbplused_for_positions"),
            "go_planned": _float_field(row, "go_planned"),
            "go_without_orders": _float_field(row, "go_without_orders"),
            "varmargin": _float_field(row, "varmargin"),
            "kgo": _float_field(row, "kgo"),
            "currcode": row.get("currcode"),
            "limit_type": row.get("limit_type"),
        }
        if cbplimit_threshold_rub is not None:
            summary["meets_cbplimit_threshold"] = cbp >= float(cbplimit_threshold_rub)
            summary["cbplimit_threshold_rub"] = float(cbplimit_threshold_rub)
        accounts_summary.append(summary)

    primary = accounts_summary[0] if len(accounts_summary) == 1 else None
    out: dict[str, Any] = {
        "firmid": firm,
        "trdaccid_filter": acc_filter,
        "futures_client_limits": rows,
        "accounts_summary": accounts_summary,
        "getFuturesLimit_detail": limit_detail if include_limit_detail else None,
        "raw_getFuturesClientLimits": raw,
    }
    if primary:
        out["cbplimit"] = primary["cbplimit"]
        out["cbplplanned"] = primary["cbplplanned"]
        if cbplimit_threshold_rub is not None:
            out["meets_cbplimit_threshold"] = primary.get("meets_cbplimit_threshold")
            out["cbplimit_threshold_rub"] = float(cbplimit_threshold_rub)
    elif acc_filter and not rows:
        out["warning"] = f"Счёт {acc_filter} не найден в futures_client_limits"
    return out


def _futures_limits_sync(
    trdaccid: str | None,
    firmid: str | None,
    include_limit_detail: bool,
    cbplimit_threshold_rub: float | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        body = _futures_limits_payload(
            client,
            trdaccid=trdaccid,
            firmid=firmid,
            include_limit_detail=include_limit_detail,
            cbplimit_threshold_rub=cbplimit_threshold_rub,
        )
        body["ok"] = True
        body["connection"] = {"host": host, "requests_port": req_p, "callbacks_port": cb_p}
        return portfolio_to_json(body)
    except OSError as e:
        return _tool_error(
            "Не удалось подключиться к QUIKSharp.",
            f"{type(e).__name__}: {e}",
        )
    except Exception as e:
        _LOG.exception("quik_get_futures_limits")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _futures_holdings_sync(
    trdaccid: str | None,
    firmid: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        raw = client.get_futures_client_holdings()
        rows: list[dict[str, Any]] = []
        data = raw.get("data") if isinstance(raw, dict) else None
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    rows.append(item)
        acc_filter = _resolve_forts_trdaccid(trdaccid)
        firm = (firmid or _default_firmid()).strip()
        if acc_filter:
            rows = [r for r in rows if str(r.get("trdaccid") or "") == acc_filter]
        body: dict[str, Any] = {
            "ok": True,
            "firmid": firm,
            "trdaccid_filter": acc_filter,
            "futures_client_holdings": rows,
            "raw_getFuturesClientHoldings": raw,
            "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
        }
        return portfolio_to_json(body)
    except OSError as e:
        return _tool_error(
            "Не удалось подключиться к QUIKSharp.",
            f"{type(e).__name__}: {e}",
        )
    except Exception as e:
        _LOG.exception("quik_get_futures_holdings")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _place_market_order_sync(
    class_code: str,
    sec_code: str,
    shares: int,
    side: str,
    client_code: str | None,
    account: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    """Рыночная заявка; shares — штуки акций, кратные лоту."""
    side_u = (side or "B").strip().upper()
    if side_u not in ("B", "S"):
        return _tool_error("side должен быть B (покупка) или S (продажа).", None)
    if shares <= 0:
        return _tool_error("shares должен быть положительным целым (штуки акций).", None)
    try:
        cc, acc = _resolve_cc_acc(client_code, account)
    except ValueError as e:
        return _tool_error(str(e), None)

    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        si = client.get_security_info(class_code, sec_code)
        if "data" not in si or not si.get("data"):
            return portfolio_to_json({"ok": False, "error": "getSecurityInfo", "raw": si})

        data = si["data"]
        lot_size = _int_lof(data.get("lot_size", 1) or 1)
        if lot_size < 1:
            lot_size = 1
        if shares % lot_size != 0:
            return portfolio_to_json(
                {
                    "ok": False,
                    "error": f"Кол-во акций {shares} не кратно лоту {lot_size} (лот = {lot_size} шт).",
                    "lot_size": lot_size,
                    "sec_code": sec_code,
                }
            )
        lots = shares // lot_size
        trans_id = int(time.time() * 1000) % 1_000_000_000
        transaction = {
            "TRANS_ID": str(trans_id),
            "CLIENT_CODE": cc,
            "ACCOUNT": acc,
            "ACTION": "NEW_ORDER",
            "CLASSCODE": class_code,
            "SECCODE": sec_code,
            "OPERATION": side_u,
            "PRICE": "0",
            "QUANTITY": str(lots),
            "TYPE": "M",
        }
        res = client.send_transaction(transaction, trans_id=0)
        err_cmd = res.get("cmd")
        ok = err_cmd not in ("lua_error", "lua_transaction_error") and res.get("data") is True
        out: dict[str, Any] = {
            "ok": ok,
            "request": transaction,
            "response": res,
            "note": f"Указано {shares} шт = {lots} лот(ов) по {lot_size} шт/лот",
            "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
        }
        if err_cmd in ("lua_error", "lua_transaction_error"):
            out["ok"] = False
        return portfolio_to_json(out)
    except OSError as e:
        return _tool_error(
            "Не удалось подключиться к QUIKSharp.",
            f"{type(e).__name__}: {e}",
        )
    except Exception as e:
        _LOG.exception("quik_place_market_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _place_limit_order_sync(
    class_code: str,
    sec_code: str,
    shares: int,
    side: str,
    price: float,
    client_code: str | None,
    account: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    """Лимитная заявка; shares — штуки, кратные лоту; price — абсолютная цена."""
    side_u = (side or "B").strip().upper()
    if side_u not in ("B", "S"):
        return _tool_error("side должен быть B (покупка) или S (продажа).", None)
    if shares <= 0:
        return _tool_error("shares должен быть положительным целым (штуки акций).", None)
    try:
        px = float(price)
    except (TypeError, ValueError):
        return _tool_error("price должен быть числом.", None)
    if px <= 0:
        return _tool_error("price должен быть > 0 для лимитной заявки.", None)

    try:
        cc, acc = _resolve_cc_acc(client_code, account)
    except ValueError as e:
        return _tool_error(str(e), None)

    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        si = client.get_security_info(class_code, sec_code)
        if "data" not in si or not si.get("data"):
            return portfolio_to_json({"ok": False, "error": "getSecurityInfo", "raw": si})

        data = si["data"]
        lot_size = _int_lof(data.get("lot_size", 1) or 1)
        if lot_size < 1:
            lot_size = 1
        if shares % lot_size != 0:
            return portfolio_to_json(
                {
                    "ok": False,
                    "error": f"Кол-во акций {shares} не кратно лоту {lot_size} (лот = {lot_size} шт).",
                    "lot_size": lot_size,
                    "sec_code": sec_code,
                }
            )
        lots = shares // lot_size
        trans_id = int(time.time() * 1000) % 1_000_000_000
        price_str = f"{px:.6f}".rstrip("0").rstrip(".")
        transaction = {
            "TRANS_ID": str(trans_id),
            "CLIENT_CODE": cc,
            "ACCOUNT": acc,
            "ACTION": "NEW_ORDER",
            "CLASSCODE": class_code,
            "SECCODE": sec_code,
            "OPERATION": side_u,
            "PRICE": price_str,
            "QUANTITY": str(lots),
            "TYPE": "L",
        }
        res = client.send_transaction(transaction, trans_id=0)
        err_cmd = res.get("cmd")
        ok = err_cmd not in ("lua_error", "lua_transaction_error") and res.get("data") is True
        out: dict[str, Any] = {
            "ok": ok,
            "request": transaction,
            "response": res,
            "note": f"Лимит {price_str}, {shares} шт = {lots} лот(ов) по {lot_size} шт/лот",
            "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
        }
        if err_cmd in ("lua_error", "lua_transaction_error"):
            out["ok"] = False
        return portfolio_to_json(out)
    except OSError as e:
        return _tool_error(
            "Не удалось подключиться к QUIKSharp.",
            f"{type(e).__name__}: {e}",
        )
    except Exception as e:
        _LOG.exception("quik_place_limit_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _kill_order_sync(
    order_key: str,
    sec_code: str | None,
    class_code: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        trans_id = _new_trans_id()
        transaction: dict[str, Any] = {
            "TRANS_ID": str(trans_id),
            "ACTION": "KILL_ORDER",
            "ORDER_KEY": str(order_key).strip(),
        }
        if sec_code and class_code:
            transaction["CLASSCODE"] = class_code.strip()
            transaction["SECCODE"] = sec_code.strip()
        res = client.send_transaction(transaction, trans_id=0)
        return portfolio_to_json(
            _tx_result(res, transaction, "KILL_ORDER", host, req_p, cb_p)
        )
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_kill_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _kill_stop_order_sync(
    stop_order_key: str,
    sec_code: str | None,
    class_code: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        trans_id = _new_trans_id()
        transaction: dict[str, Any] = {
            "TRANS_ID": str(trans_id),
            "ACTION": "KILL_STOP_ORDER",
            "STOP_ORDER_KEY": str(stop_order_key).strip(),
        }
        if sec_code and class_code:
            transaction["CLASSCODE"] = class_code.strip()
            transaction["SECCODE"] = sec_code.strip()
        res = client.send_transaction(transaction, trans_id=0)
        return portfolio_to_json(
            _tx_result(res, transaction, "KILL_STOP_ORDER", host, req_p, cb_p)
        )
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_kill_stop_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _get_stop_orders_sync(class_sec_filter: str, host: str, req_p: int, cb_p: int) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        raw = client.get_stop_orders(class_sec_filter.strip())
        return portfolio_to_json(
            {
                "ok": True,
                "stop_orders": raw,
                "filter": class_sec_filter or "(все)",
                "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
            }
        )
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_get_stop_orders")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _place_stop_limit_simple_sync(
    class_code: str,
    sec_code: str,
    shares: int,
    side: str,
    stop_price: float,
    limit_price: float,
    expiry_date: str,
    client_code: str | None,
    account: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    """Простая стоп-заявка: при достижении STOPPRICE выставляется лимит по PRICE (как QL.sendStop)."""
    side_u = (side or "B").strip().upper()
    if side_u not in ("B", "S"):
        return _tool_error("side должен быть B или S.", None)
    if shares <= 0:
        return _tool_error("shares должен быть > 0.", None)
    sp = float(stop_price)
    lp = float(limit_price)
    if sp <= 0 or lp <= 0:
        return _tool_error("stop_price и limit_price должны быть > 0.", None)

    cc, acc = _resolve_cc_acc(client_code, account)
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        lots_meta = _get_lots_or_err(client, class_code, sec_code, shares)
        if isinstance(lots_meta, dict):
            return portfolio_to_json(lots_meta)
        lots, lot_size = lots_meta
        trans_id = _new_trans_id()
        transaction: dict[str, Any] = {
            "TRANS_ID": str(trans_id),
            "ACTION": "NEW_STOP_ORDER",
            "CLASSCODE": class_code,
            "SECCODE": sec_code,
            "OPERATION": side_u,
            "QUANTITY": str(lots),
            "STOPPRICE": _fmt_price(sp),
            "PRICE": _fmt_price(lp),
            "ACCOUNT": acc,
            "CLIENT_CODE": cc,
            "EXPIRY_DATE": expiry_date.strip() if expiry_date else "GTC",
        }
        res = client.send_transaction(transaction, trans_id=0)
        note = f"Стоп-лимит: стоп {sp}, лимит {lp}, {shares} шт = {lots} лот(ов) × {lot_size} шт/лот"
        return portfolio_to_json(_tx_result(res, transaction, note, host, req_p, cb_p))
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_place_stop_limit_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _place_take_profit_stop_sync(
    class_code: str,
    sec_code: str,
    shares: int,
    side: str,
    stop_price: float,
    offset: float,
    spread: float,
    offset_units: str,
    spread_units: str,
    expiry_date: str,
    client_code: str | None,
    account: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    """TAKE_PROFIT_STOP_ORDER — тэйк-профит со смещением (см. QL.sendTake)."""
    side_u = (side or "B").strip().upper()
    if side_u not in ("B", "S"):
        return _tool_error("side должен быть B или S.", None)
    if shares <= 0:
        return _tool_error("shares должен быть > 0.", None)
    sp = float(stop_price)
    if sp <= 0:
        return _tool_error("stop_price должен быть > 0.", None)

    cc, acc = _resolve_cc_acc(client_code, account)
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        lots_meta = _get_lots_or_err(client, class_code, sec_code, shares)
        if isinstance(lots_meta, dict):
            return portfolio_to_json(lots_meta)
        lots, lot_size = lots_meta
        trans_id = _new_trans_id()
        transaction: dict[str, Any] = {
            "TRANS_ID": str(trans_id),
            "ACTION": "NEW_STOP_ORDER",
            "CLASSCODE": class_code,
            "SECCODE": sec_code,
            "STOP_ORDER_KIND": "TAKE_PROFIT_STOP_ORDER",
            "OPERATION": side_u,
            "QUANTITY": str(lots),
            "STOPPRICE": _fmt_price(sp),
            "OFFSET": str(offset),
            "SPREAD": str(spread),
            "OFFSET_UNITS": offset_units.strip() or "PRICE_UNITS",
            "SPREAD_UNITS": spread_units.strip() or "PRICE_UNITS",
            "ACCOUNT": acc,
            "CLIENT_CODE": cc,
            "EXPIRY_DATE": expiry_date.strip() if expiry_date else "GTC",
        }
        res = client.send_transaction(transaction, trans_id=0)
        note = f"Тэйк-профит STOPPRICE={sp}, OFFSET={offset}, {lots} лот(ов), лот {lot_size} шт"
        return portfolio_to_json(_tx_result(res, transaction, note, host, req_p, cb_p))
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_place_take_profit_stop_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _place_tp_sl_bracket_sync(
    class_code: str,
    sec_code: str,
    shares: int,
    side: str,
    price: float,
    stopprice_tp: float,
    stopprice_sl: float,
    offset: float,
    spread: float,
    offset_units: str,
    spread_units: str,
    market_take_profit: str,
    market_stop_limit: str,
    expiry_date: str,
    client_code: str | None,
    account: str | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    """TAKE_PROFIT_AND_STOP_LIMIT_ORDER — «тэйк-профит и стоп-лимит» (см. QL.sendTakeProfitAndStopLimit)."""
    side_u = (side or "B").strip().upper()
    if side_u not in ("B", "S"):
        return _tool_error("side должен быть B или S.", None)
    if shares <= 0:
        return _tool_error("shares должен быть > 0.", None)
    for name, v in (
        ("price", price),
        ("stopprice_tp", stopprice_tp),
        ("stopprice_sl", stopprice_sl),
    ):
        if float(v) <= 0:
            return _tool_error(f"{name} должен быть > 0.", None)

    cc, acc = _resolve_cc_acc(client_code, account)
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        lots_meta = _get_lots_or_err(client, class_code, sec_code, shares)
        if isinstance(lots_meta, dict):
            return portfolio_to_json(lots_meta)
        lots, lot_size = lots_meta
        trans_id = _new_trans_id()
        mtp = (market_take_profit or "NO").strip().upper()
        msl = (market_stop_limit or "NO").strip().upper()
        if mtp not in ("YES", "NO"):
            mtp = "NO"
        if msl not in ("YES", "NO"):
            msl = "NO"
        transaction: dict[str, Any] = {
            "TRANS_ID": str(trans_id),
            "ACTION": "NEW_STOP_ORDER",
            "CLASSCODE": class_code,
            "SECCODE": sec_code,
            "STOP_ORDER_KIND": "TAKE_PROFIT_AND_STOP_LIMIT_ORDER",
            "OPERATION": side_u,
            "QUANTITY": str(lots),
            "PRICE": _fmt_price(float(price)),
            "STOPPRICE": _fmt_price(float(stopprice_tp)),
            "STOPPRICE2": _fmt_price(float(stopprice_sl)),
            "OFFSET": str(offset),
            "SPREAD": str(spread),
            "OFFSET_UNITS": offset_units.strip() or "PRICE_UNITS",
            "SPREAD_UNITS": spread_units.strip() or "PRICE_UNITS",
            "MARKET_TAKE_PROFIT": mtp,
            "MARKET_STOP_LIMIT": msl,
            "ACCOUNT": acc,
            "CLIENT_CODE": cc,
            "EXPIRY_DATE": expiry_date.strip() if expiry_date else "GTC",
        }
        res = client.send_transaction(transaction, trans_id=0)
        note = f"TP+SL bracket: lots={lots}, lot_size={lot_size}"
        return portfolio_to_json(_tx_result(res, transaction, note, host, req_p, cb_p))
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_place_tp_sl_bracket_order")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _send_transaction_json_sync(payload: str, host: str, req_p: int, cb_p: int) -> str:
    """Произвольная транзакция: JSON-объект с полями QUIK (все значения — строки)."""
    try:
        obj = json.loads(payload)
    except json.JSONDecodeError as e:
        return _tool_error("Невалидный JSON.", str(e))
    if not isinstance(obj, dict):
        return _tool_error("Ожидается JSON-объект {...}.", None)

    tx: dict[str, Any] = {}
    for k, v in obj.items():
        if v is None:
            continue
        if isinstance(v, str) and v.strip() == "":
            continue
        key = str(k).strip()
        if isinstance(v, (dict, list)):
            return _tool_error(f"Поле {key}: допускаются только скаляры.", None)
        tx[key] = str(v).strip() if str(v).strip() != "" else str(v)

    if not any(str(k).upper() == "TRANS_ID" for k in tx):
        tx["TRANS_ID"] = str(_new_trans_id())

    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        res = client.send_transaction(tx, trans_id=0)
        return portfolio_to_json(
            _tx_result(res, tx, "Произвольная sendTransaction", host, req_p, cb_p)
        )
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_send_transaction")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _move_orders_sync(
    mode: int,
    class_code: str,
    sec_code: str,
    first_order_number: str,
    first_new_price: float,
    first_new_quantity: int,
    second_order_number: str | None,
    second_new_price: float | None,
    second_new_quantity: int | None,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    """MOVE_ORDERS — на срочном рынке; на споте MOEX часто не поддерживается."""
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        trans_id = _new_trans_id()
        transaction: dict[str, Any] = {
            "TRANS_ID": str(trans_id),
            "ACTION": "MOVE_ORDERS",
            "CLASSCODE": class_code.strip(),
            "SECCODE": sec_code.strip(),
            "MODE": str(mode),
            "FIRST_ORDER_NUMBER": str(first_order_number).strip(),
            "FIRST_ORDER_NEW_PRICE": _fmt_price(float(first_new_price)),
            "FIRST_ORDER_NEW_QUANTITY": str(int(first_new_quantity)),
        }
        if second_order_number and second_new_price is not None:
            transaction["SECOND_ORDER_NUMBER"] = str(second_order_number).strip()
            transaction["SECOND_ORDER_NEW_PRICE"] = _fmt_price(float(second_new_price))
            transaction["SECOND_ORDER_NEW_QUANTITY"] = (
                str(int(second_new_quantity)) if second_new_quantity is not None else "0"
            )
        res = client.send_transaction(transaction, trans_id=0)
        return portfolio_to_json(
            _tx_result(res, transaction, "MOVE_ORDERS (часто только FORTS)", host, req_p, cb_p)
        )
    except OSError as e:
        return _tool_error("Не удалось подключиться к QUIKSharp.", f"{type(e).__name__}: {e}")
    except Exception as e:
        _LOG.exception("quik_move_orders")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


@mcp.tool()
async def quik_ping() -> str:
    """Проверить связь с QUIK (команда ping/pong через QUIKSharp)."""
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        client: MinimalQuikSharp | None = None
        try:
            client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
            result = client.ping()
            return portfolio_to_json({"ok": True, "ping": result, "host": host, "ports": {"requests": req_p, "callbacks": cb_p}})
        except OSError as e:
            return _tool_error(
                "Не удалось подключиться к сокетам QUIKSharp.",
                f"{type(e).__name__}: {e}; убедитесь, что QUIK запущен и скрипт QuikSharp.lua активен ({host}:{req_p}/{cb_p}).",
            )
        except Exception as e:
            _LOG.exception("quik_ping")
            return _tool_error(str(e), traceback.format_exc())
        finally:
            if client:
                client.close()

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_get_portfolio(
    include_orders: bool = False,
    include_stop_orders: bool = False,
) -> str:
    """
    Получить состояние портфеля: торговые счета, денежные лимиты, лимиты по бумагам (депозит).

    Args:
        include_orders: Если True — добавить таблицу всех заявок (может быть объёмной).
        include_stop_orders: Если True — таблица стоп-заявок (get_stop_orders).
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        client: MinimalQuikSharp | None = None
        try:
            client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
            body = portfolio_payload(
                client,
                include_orders=include_orders,
                include_stop_orders=include_stop_orders,
            )
            body["ok"] = True
            body["connection"] = {"host": host, "requests_port": req_p, "callbacks_port": cb_p}
            return portfolio_to_json(body)
        except OSError as e:
            return _tool_error(
                "Не удалось подключиться к QUIKSharp.",
                f"{type(e).__name__}: {e}",
            )
        except Exception as e:
            _LOG.exception("quik_get_portfolio")
            return _tool_error(str(e), traceback.format_exc())
        finally:
            if client:
                client.close()

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_get_futures_limits(
    trdaccid: str | None = None,
    firmid: str | None = None,
    include_limit_detail: bool = False,
    cbplimit_threshold_rub: float | None = None,
) -> str:
    """
    Лимиты срочного рынка FORTS: таблица futures_client_limits (cbplimit, ГО, вар. маржа).

    trdaccid: если не передан — фильтр из QUIK_FORTS_TRDACCID; если env пуст — все счета FORTS.
    firmid: из параметра или QUIK_FIRM_ID.
    include_limit_detail=True — дополнительно опрос getFuturesLimit по типам 0/1/2/365 (медленнее).
    cbplimit_threshold_rub — если задан, в accounts_summary будет meets_cbplimit_threshold
    (для gate перед постановкой stop_limit, напр. 100000).
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _futures_limits_sync(
            trdaccid.strip() if trdaccid else None,
            firmid.strip() if firmid else None,
            include_limit_detail,
            cbplimit_threshold_rub,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_get_futures_holdings(
    trdaccid: str | None = None,
    firmid: str | None = None,
) -> str:
    """
    Открытые фьючерсные позиции (futures_client_holding). Фильтр trdaccid — опционально.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _futures_holdings_sync(
            trdaccid.strip() if trdaccid else None,
            firmid.strip() if firmid else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_place_market_order(
    sec_code: str,
    shares: int,
    side: str,
    class_code: str = "TQBR",
    client_code: str | None = None,
    account: str | None = None,
) -> str:
    """
    Отправить рыночную заявку в QUIK (MOEX). QUANTITY в терминале задаётся в лотах;
    здесь указывают штуки акций — они переводятся в лоты по lot_size из getSecurityInfo.

    Args:
        sec_code: Код бумаги (SBER, GAZP, …).
        shares: Количество акций в штуках, кратное размеру лота.
        side: B — покупка, S — продажа.
        class_code: Класс инструмента (по умолчанию TQBR).
        client_code: Код клиента (иначе QUIK_CLIENT_CODE / значение по умолчанию).
        account: Торговый счёт (иначе QUIK_ACCOUNT / значение по умолчанию).

    Внимание: успешный ответ — принятие транзакции контуром QUIK, не факт исполнения.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _place_market_order_sync(
            class_code.strip(),
            sec_code.strip(),
            int(shares),
            side,
            client_code.strip() if client_code else None,
            account.strip() if account else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_place_limit_order(
    sec_code: str,
    shares: int,
    side: str,
    price: float,
    class_code: str = "TQBR",
    client_code: str | None = None,
    account: str | None = None,
) -> str:
    """
    Отправить лимитную заявку в QUIK (MOEX). QUANTITY в терминале — в лотах; shares — в штуках (кратно лоту).

    Args:
        sec_code: Код бумаги.
        shares: Количество акций в штуках.
        side: B — покупка, S — продажа.
        price: Цена лимитной заявки (> 0).
        class_code: Класс инструмента (по умолчанию TQBR).
        client_code: Код клиента.
        account: Торговый счёт.

    Успешный ответ — принятие транзакции контуром QUIK, не факт исполнения в стакане.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _place_limit_order_sync(
            class_code.strip(),
            sec_code.strip(),
            int(shares),
            side,
            float(price),
            client_code.strip() if client_code else None,
            account.strip() if account else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_get_stop_orders(class_sec_filter: str = "") -> str:
    """
    Список стоп-заявок из таблицы QUIK.

    Args:
        class_sec_filter: Пустая строка — все заявки, или «CLASSCODE|SECCODE» (например TQBR|SBER).
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _get_stop_orders_sync(class_sec_filter, host, req_p, cb_p)

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_kill_order(
    order_key: str,
    sec_code: str | None = None,
    class_code: str | None = None,
) -> str:
    """
    Снять лимитную/рыночную заявку (ACTION=KILL_ORDER). ORDER_KEY — номер заявки из таблицы orders.

    На некоторых площадках нужны CLASSCODE и SECCODE вместе с ORDER_KEY.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _kill_order_sync(
            order_key,
            sec_code.strip() if sec_code else None,
            class_code.strip() if class_code else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_kill_stop_order(
    stop_order_key: str,
    sec_code: str | None = None,
    class_code: str | None = None,
) -> str:
    """Снять стоп-заявку (ACTION=KILL_STOP_ORDER)."""
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _kill_stop_order_sync(
            stop_order_key,
            sec_code.strip() if sec_code else None,
            class_code.strip() if class_code else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_place_stop_limit_order(
    sec_code: str,
    shares: int,
    side: str,
    stop_price: float,
    limit_price: float,
    class_code: str = "TQBR",
    expiry_date: str = "GTC",
    client_code: str | None = None,
    account: str | None = None,
) -> str:
    """
    Простая стоп-заявка: при срабатывании стоп-цены выставляется лимит (NEW_STOP_ORDER, как QL.sendStop).
    stop_price — активация, limit_price — цена дочерней лимитной заявки.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _place_stop_limit_simple_sync(
            class_code.strip(),
            sec_code.strip(),
            int(shares),
            side,
            float(stop_price),
            float(limit_price),
            expiry_date,
            client_code.strip() if client_code else None,
            account.strip() if account else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_place_take_profit_stop_order(
    sec_code: str,
    shares: int,
    side: str,
    stop_price: float,
    offset: float,
    spread: float,
    class_code: str = "TQBR",
    offset_units: str = "PRICE_UNITS",
    spread_units: str = "PRICE_UNITS",
    expiry_date: str = "GTC",
    client_code: str | None = None,
    account: str | None = None,
) -> str:
    """
    Стоп-заявка типа «тэйк-профит» (TAKE_PROFIT_STOP_ORDER). OFFSET/SPREAD — в единицах offset_units/spread_units
    (PRICE_UNITS или PERCENTS — зависит от настроек QUIK/рынка).
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _place_take_profit_stop_sync(
            class_code.strip(),
            sec_code.strip(),
            int(shares),
            side,
            float(stop_price),
            float(offset),
            float(spread),
            offset_units,
            spread_units,
            expiry_date,
            client_code.strip() if client_code else None,
            account.strip() if account else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_place_tp_sl_bracket_order(
    sec_code: str,
    shares: int,
    side: str,
    price: float,
    take_profit_stop_price: float,
    stop_limit_price: float,
    offset: float = 0.0,
    spread: float = 0.0,
    class_code: str = "TQBR",
    offset_units: str = "PRICE_UNITS",
    spread_units: str = "PRICE_UNITS",
    market_take_profit: str = "NO",
    market_stop_limit: str = "NO",
    expiry_date: str = "GTC",
    client_code: str | None = None,
    account: str | None = None,
) -> str:
    """
    «Тэйк-профит и стоп-лимит» (TAKE_PROFIT_AND_STOP_LIMIT_ORDER).
    take_profit_stop_price — уровень тэйк-профита (STOPPRICE), stop_limit_price — стоп-лимит (STOPPRICE2).
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _place_tp_sl_bracket_sync(
            class_code.strip(),
            sec_code.strip(),
            int(shares),
            side,
            float(price),
            float(take_profit_stop_price),
            float(stop_limit_price),
            float(offset),
            float(spread),
            offset_units,
            spread_units,
            market_take_profit,
            market_stop_limit,
            expiry_date,
            client_code.strip() if client_code else None,
            account.strip() if account else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_send_transaction(transaction_json: str) -> str:
    """
    Отправить произвольную транзакцию QUIK (sendTransaction). Аргумент — JSON-объект с полями,
    как в руководстве QUIK (ACTION, CLASSCODE, …). Все значения приводятся к строкам.
    Если нет TRANS_ID — будет сгенерирован. Для редких типов: ICEBERG, WITH_LINKED_LIMIT_ORDER,
    CONDITION_PRICE_BY_OTHER_SEC и т.д.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _send_transaction_json_sync(transaction_json, host, req_p, cb_p)

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_move_orders(
    mode: int,
    class_code: str,
    sec_code: str,
    first_order_number: str,
    first_new_price: float,
    first_new_quantity: int = 0,
    second_order_number: str | None = None,
    second_new_price: float | None = None,
    second_new_quantity: int | None = None,
) -> str:
    """
    Перестановка заявок MOVE_ORDERS (в основном срочный рынок FORTS). На фондовом рынке MOEXspot
    часто не поддерживается — используйте kill + новая заявка.
    mode: 0/1/2 — см. документацию QUIK по FIRST_ORDER_NEW_QUANTITY.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _move_orders_sync(
            int(mode),
            class_code,
            sec_code,
            first_order_number,
            float(first_new_price),
            int(first_new_quantity),
            second_order_number,
            float(second_new_price) if second_new_price is not None else None,
            int(second_new_quantity) if second_new_quantity is not None else None,
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


def _option_board_sync(
    class_code: str,
    base_sec_code: str,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        raw = client.get_option_board(class_code, base_sec_code)
        rows = raw.get("data") if isinstance(raw, dict) else None
        if rows is None:
            ok = raw.get("cmd") not in ("lua_error",) if isinstance(raw, dict) else False
            return portfolio_to_json(
                {
                    "ok": ok,
                    "class_code": class_code,
                    "base_sec_code": base_sec_code,
                    "options": [],
                    "count": 0,
                    "raw": raw,
                    "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
                }
            )
        if not isinstance(rows, list):
            rows = []
        return portfolio_to_json(
            {
                "ok": True,
                "class_code": class_code,
                "base_sec_code": base_sec_code,
                "options": rows,
                "count": len(rows),
                "raw": raw,
                "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
            }
        )
    except Exception as e:
        _LOG.exception("quik_get_option_board")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _quote_level2_sync(
    class_code: str,
    sec_code: str,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        raw = client.get_quote_level2(class_code, sec_code)
        book = raw.get("data") if isinstance(raw, dict) else None
        ok = isinstance(book, dict) and raw.get("cmd") not in ("lua_error",)
        return portfolio_to_json(
            {
                "ok": ok,
                "class_code": class_code,
                "sec_code": sec_code,
                "order_book": book,
                "raw": raw,
                "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
            }
        )
    except Exception as e:
        _LOG.exception("quik_get_quote_level2")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


def _param_ex_sync(
    class_code: str,
    sec_code: str,
    param_name: str,
    host: str,
    req_p: int,
    cb_p: int,
) -> str:
    client: MinimalQuikSharp | None = None
    try:
        client = MinimalQuikSharp(host=host, requests_port=req_p, callbacks_port=cb_p)
        raw = client.get_param_ex(class_code, sec_code, param_name)
        return portfolio_to_json(
            {
                "ok": raw.get("cmd") not in ("lua_error",) if isinstance(raw, dict) else False,
                "class_code": class_code,
                "sec_code": sec_code,
                "param_name": param_name,
                "result": raw,
                "connection": {"host": host, "requests_port": req_p, "callbacks_port": cb_p},
            }
        )
    except Exception as e:
        _LOG.exception("quik_get_param_ex")
        return _tool_error(str(e), traceback.format_exc())
    finally:
        if client:
            client.close()


@mcp.tool()
async def quik_get_option_board(
    base_sec_code: str,
    class_code: str = "SPBOPT",
) -> str:
    """
    Доска опционов MOEX FORTS (QUIK getOptionBoard).

    base_sec_code — код базового фьючерса/серии (например RIM6, SiM6, GDM6, EuM6);
    в доску попадают опционы, у которых optionbase входит в эту подстроку.
    class_code по умолчанию SPBOPT.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _option_board_sync(
            class_code.strip(),
            base_sec_code.strip(),
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_get_quote_level2(
    sec_code: str,
    class_code: str = "SPBOPT",
) -> str:
    """
    Стакан по инструменту (GetQuoteLevel2): bid/offer, bid_count/offer_count, server_time.
    Для опциона укажите class_code=SPBOPT и код серии опциона.
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _quote_level2_sync(
            class_code.strip(),
            sec_code.strip(),
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


@mcp.tool()
async def quik_get_param_ex(
    sec_code: str,
    param_name: str,
    class_code: str = "SPBFUT",
) -> str:
    """
    Параметр инструмента getParamEx (LAST, BID, OFFER, VOLATILITY, optionbase и т.д.).
    """
    host, req_p, cb_p = _conn_params()

    def _run() -> str:
        return _param_ex_sync(
            class_code.strip(),
            sec_code.strip(),
            param_name.strip(),
            host,
            req_p,
            cb_p,
        )

    return await asyncio.to_thread(_run)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
