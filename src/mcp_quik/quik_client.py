"""
Минимальный клиент протокола QUIKSharp (то же соединение, что у QuikPy).
Требуется запущенный QUIK и активный Lua-скрипт QuikSharp.lua.
"""

from __future__ import annotations

import json
import logging
from json import JSONDecodeError, loads
from socket import AF_INET, SOCK_STREAM, socket
from threading import Event, Lock, Thread

logger = logging.getLogger(__name__)


class MinimalQuikSharp:
    """Синхронные запросы к QUIK через сокеты QUIKSharp (cmd / data / id / t)."""

    buffer_size = 1048576

    def __init__(
        self,
        host: str = "127.0.0.1",
        requests_port: int = 34130,
        callbacks_port: int = 34131,
    ) -> None:
        self.host = host
        self.requests_port = requests_port
        self.callbacks_port = callbacks_port
        self.socket_requests = socket(AF_INET, SOCK_STREAM)
        self.socket_requests.connect((self.host, self.requests_port))
        self.callback_exit_event = Event()
        self.callback_thread = Thread(target=self._callback_drainer, name="QuikCallbacks", daemon=True)
        self.callback_thread.start()
        self.lock = Lock()

    def _callback_drainer(self) -> None:
        """Читает поток колбэков QUIKSharp, чтобы буфер не забивался."""
        callbacks = socket(AF_INET, SOCK_STREAM)
        try:
            callbacks.connect((self.host, self.callbacks_port))
            while not self.callback_exit_event.is_set():
                callbacks.settimeout(0.5)
                try:
                    fragment = callbacks.recv(self.buffer_size)
                except TimeoutError:
                    continue
                if not fragment:
                    break
        except OSError as e:
            logger.debug("callback socket closed: %s", e)
        finally:
            try:
                callbacks.close()
            except OSError:
                pass

    def process_request(self, request: dict) -> dict:
        """Отправляет dict-запрос и возвращает разобранный JSON-ответ."""
        self.lock.acquire()
        try:
            raw = f"{request}\r\n".replace("'", '"').encode("cp1251")
            self.socket_requests.sendall(raw)
            fragments: list[str] = []
            while True:
                fragment = self.socket_requests.recv(self.buffer_size)
                fragments.append(fragment.decode("cp1251"))
                if len(fragment) < self.buffer_size:
                    data = "".join(fragments)
                    try:
                        return loads(data)
                    except JSONDecodeError:
                        pass
        finally:
            self.lock.release()

    def ping(self, trans_id: int = 0) -> dict:
        return self.process_request(
            {"data": "Ping", "id": trans_id, "cmd": "ping", "t": ""}
        )

    def get_trade_accounts(self, trans_id: int = 0) -> dict:
        return self.process_request(
            {"data": "", "id": trans_id, "cmd": "getTradeAccounts", "t": ""}
        )

    def get_money_limits(self, trans_id: int = 0) -> dict:
        return self.process_request(
            {"data": "", "id": trans_id, "cmd": "getMoneyLimits", "t": ""}
        )

    def get_all_depo_limits(self, trans_id: int = 0) -> dict:
        return self.process_request(
            {"data": "", "id": trans_id, "cmd": "get_depo_limits", "t": ""}
        )

    def get_all_orders(self, trans_id: int = 0) -> dict:
        return self.process_request(
            {"data": "", "id": trans_id, "cmd": "get_orders", "t": ""}
        )

    def get_stop_orders(self, class_sec: str = "", trans_id: int = 0) -> dict:
        """Таблица стоп-заявок. data: '' — все, или 'CLASSCODE|SECCODE' для фильтра."""
        return self.process_request(
            {"data": class_sec or "", "id": trans_id, "cmd": "get_stop_orders", "t": ""}
        )

    def get_trades(
        self, class_sec: str = "", trans_id: int = 0
    ) -> dict:
        """Таблица «Сделки» в QUIK. data: '' — все, или 'TQBR|SBER' по инструменту."""
        return self.process_request(
            {"data": class_sec, "id": trans_id, "cmd": "get_trades", "t": ""}
        )

    def get_all_trades(
        self, class_sec: str = "", trans_id: int = 0
    ) -> dict:
        """Обезличенные сделки all_trades. data: '' — все, или CLASS|SEC."""
        return self.process_request(
            {"data": class_sec, "id": trans_id, "cmd": "get_all_trades", "t": ""}
        )

    def get_trades_by_order_number(
        self, order_num: str, trans_id: int = 0
    ) -> dict:
        """Сделки по номеру заявки (строка/число в msg.data)."""
        return self.process_request(
            {"data": str(order_num), "id": trans_id, "cmd": "get_Trades_by_OrderNumber", "t": ""}
        )

    def get_futures_client_limits(self, trans_id: int = 0) -> dict:
        """Все строки таблицы futures_client_limits (касса/ГО по срочным счетам)."""
        return self.process_request(
            {"data": "", "id": trans_id, "cmd": "getFuturesClientLimits", "t": ""}
        )

    def get_futures_limit(
        self,
        firm_id: str,
        trdaccid: str,
        limit_type: int,
        curr_code: str = "",
        trans_id: int = 0,
    ) -> dict:
        """Лимит FORTS: data = firmId|trdaccid|limitType|currCode (см. qsfunctions.getFuturesLimit)."""
        return self.process_request(
            {
                "data": f"{firm_id}|{trdaccid}|{limit_type}|{curr_code}",
                "id": trans_id,
                "cmd": "getFuturesLimit",
                "t": "",
            }
        )

    def get_futures_client_holdings(self, trans_id: int = 0) -> dict:
        """Все позиции futures_client_holding."""
        return self.process_request(
            {"data": "", "id": trans_id, "cmd": "getFuturesClientHoldings", "t": ""}
        )

    def get_futures_holding(
        self,
        firm_id: str,
        trdaccid: str,
        sec_code: str,
        pos_type: int = 0,
        trans_id: int = 0,
    ) -> dict:
        """Позиция по инструменту: data = firmId|trdaccid|secCode|posType."""
        return self.process_request(
            {
                "data": f"{firm_id}|{trdaccid}|{sec_code}|{pos_type}",
                "id": trans_id,
                "cmd": "getFuturesHolding",
                "t": "",
            }
        )

    def get_security_info(self, class_code: str, sec_code: str, trans_id: int = 0) -> dict:
        return self.process_request(
            {
                "data": f"{class_code}|{sec_code}",
                "id": trans_id,
                "cmd": "getSecurityInfo",
                "t": "",
            }
        )

    def get_param_ex(
        self, class_code: str, sec_code: str, param_name: str, trans_id: int = 0
    ) -> dict:
        return self.process_request(
            {
                "data": f"{class_code}|{sec_code}|{param_name}",
                "id": trans_id,
                "cmd": "getParamEx",
                "t": "",
            }
        )

    def get_quote_level2(
        self, class_code: str, sec_code: str, trans_id: int = 0
    ) -> dict:
        """Стакан: cmd GetQuoteLevel2, data CLASS|SEC (см. qsfunctions.lua)."""
        return self.process_request(
            {
                "data": f"{class_code}|{sec_code}",
                "id": trans_id,
                "cmd": "GetQuoteLevel2",
                "t": "",
            }
        )

    def get_option_board(
        self, class_code: str, base_sec_code: str, trans_id: int = 0
    ) -> dict:
        """Доска опционов FORTS: cmd getOptionBoard, data CLASS|BASE (optionbase ⊆ base)."""
        return self.process_request(
            {
                "data": f"{class_code}|{base_sec_code}",
                "id": trans_id,
                "cmd": "getOptionBoard",
                "t": "",
            }
        )

    def send_transaction(
        self, transaction: dict, trans_id: int = 0
    ) -> dict:
        """См. QUIK: 3.11.1, поля — строки; для рыночной TQBR: TYPE=M, PRICE=0, QUANTITY=лоты."""
        return self.process_request(
            {"data": transaction, "id": trans_id, "cmd": "sendTransaction", "t": ""}
        )

    def close(self) -> None:
        self.callback_exit_event.set()
        try:
            self.socket_requests.close()
        except OSError:
            pass
        if self.callback_thread.is_alive():
            self.callback_thread.join(timeout=2.0)


def portfolio_payload(
    client: MinimalQuikSharp,
    *,
    include_orders: bool = False,
    include_stop_orders: bool = False,
) -> dict:
    """Собирает срез портфеля из ответов QUIK."""
    trade_accounts = client.get_trade_accounts()
    money_limits = client.get_money_limits()
    depo_limits = client.get_all_depo_limits()
    orders: dict | None = None
    if include_orders:
        orders = client.get_all_orders()
    stop_orders: dict | None = None
    if include_stop_orders:
        stop_orders = client.get_stop_orders("")
    return {
        "trade_accounts": trade_accounts,
        "money_limits": money_limits,
        "depo_limits": depo_limits,
        "orders": orders,
        "stop_orders": stop_orders,
    }


def portfolio_to_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)
