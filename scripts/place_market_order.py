"""
Рыночная заявка MOEX (пример: SBER, TQBR). QUANTITY в QUIK — в лотах.
Переменные: QUIK_HOST, QUIK_REQUESTS_PORT, QUIK_CALLBACKS_PORT, QUIK_CLIENT_CODE, QUIK_ACCOUNT
"""
import os
import sys
import time

from mcp_quik.quik_client import MinimalQuikSharp, portfolio_to_json


def _int_lof(x) -> int:
    return int(float(x))


def main() -> int:
    if len(sys.argv) < 4:
        print(
            "Usage: place_market_order.py <CLASS> <SEC> <shares> <B|S>   (B=buy, S=sell)\n"
            "Example: place_market_order.py TQBR SBER 50 B"
        )
        return 2
    class_code = sys.argv[1]
    sec_code = sys.argv[2]
    try:
        shares = int(sys.argv[3])
    except ValueError:
        print("shares must be integer")
        return 2
    side = (sys.argv[4] if len(sys.argv) > 4 else "B").upper()
    if side not in ("B", "S"):
        print("side must be B or S")
        return 2

    host = os.environ.get("QUIK_HOST", "127.0.0.1")
    req = int(os.environ.get("QUIK_REQUESTS_PORT", "34130"))
    cb = int(os.environ.get("QUIK_CALLBACKS_PORT", "34131"))
    client = os.environ.get("QUIK_CLIENT_CODE", "").strip()
    account = os.environ.get("QUIK_ACCOUNT", "").strip()
    if not client or not account:
        print("Задайте QUIK_CLIENT_CODE и QUIK_ACCOUNT в окружении.")
        return 2

    c: MinimalQuikSharp | None = None
    try:
        c = MinimalQuikSharp(host=host, requests_port=req, callbacks_port=cb)
        si = c.get_security_info(class_code, sec_code)
        if "data" not in si or not si.get("data"):
            print(portfolio_to_json({"ok": False, "error": "getSecurityInfo", "raw": si}))
            return 3
        data = si["data"]
        lot_size = _int_lof(data.get("lot_size", 1) or 1)
        if lot_size < 1:
            lot_size = 1
        if shares % lot_size != 0:
            print(
                portfolio_to_json(
                    {
                        "ok": False,
                        "error": f"Кол-во акций {shares} не кратно лоту {lot_size} (лот = {lot_size} шт).",
                    }
                )
            )
            return 4
        lots = shares // lot_size
        trans_id = int(time.time() * 1000) % 1_000_000_000
        transaction = {
            "TRANS_ID": str(trans_id),
            "CLIENT_CODE": client,
            "ACCOUNT": account,
            "ACTION": "NEW_ORDER",
            "CLASSCODE": class_code,
            "SECCODE": sec_code,
            "OPERATION": side,
            "PRICE": "0",
            "QUANTITY": str(lots),
            "TYPE": "M",
        }
        res = c.send_transaction(transaction, trans_id=0)
        err_cmd = res.get("cmd")
        out = {
            "ok": err_cmd not in ("lua_error", "lua_transaction_error")
            and res.get("data") is True,
            "request": transaction,
            "response": res,
            "note": f"Указано {shares} шт = {lots} лот(а) по {lot_size} шт/лот",
        }
        if err_cmd in ("lua_error", "lua_transaction_error"):
            out["ok"] = False
        print(portfolio_to_json(out))
        return 0 if out["ok"] else 5
    except OSError as e:
        print(portfolio_to_json({"ok": False, "error": str(e)}))
        return 1
    finally:
        if c is not None:
            c.close()


if __name__ == "__main__":
    raise SystemExit(main())
