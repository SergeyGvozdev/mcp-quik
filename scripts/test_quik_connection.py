"""Проверка подключения к QUIK (QUIKSharp). Лог: задать QUIK_TEST_LOG."""
import os
import sys
import traceback

log_path = os.environ.get("QUIK_TEST_LOG", "")

def main() -> int:
    lines: list[str] = []
    try:
        from mcp_quik.quik_client import MinimalQuikSharp, portfolio_to_json
    except ImportError as e:
        lines.append(f"ImportError: {e}")
        lines.append("Установите пакет: pip install -e mcp-quik (из venv).")
        return 1
    host = os.environ.get("QUIK_HOST", "127.0.0.1")
    req = int(os.environ.get("QUIK_REQUESTS_PORT", "34130"))
    cb = int(os.environ.get("QUIK_CALLBACKS_PORT", "34131"))
    client = None
    try:
        lines.append(f"Подключение {host} req={req} cb={cb} ...")
        client = MinimalQuikSharp(host=host, requests_port=req, callbacks_port=cb)
        ping = client.ping()
        lines.append("OK: сокеты открыты, ping выполнен.")
        lines.append(portfolio_to_json({"ok": True, "ping": ping, "host": host}))
    except OSError as e:
        lines.append(f"Нет подключения: {type(e).__name__}: {e}")
        lines.append("Проверьте: QUIK запущен, QuikSharp.lua в списке Lua и нажат «Запустить».")
        return 2
    except Exception as e:
        lines.append(f"Ошибка: {e}\n{traceback.format_exc()}")
        return 3
    finally:
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
    out = "\n".join(lines) + "\n"
    if log_path:
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(out)
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
