# mcp-quik

[MCP](https://modelcontextprotocol.io/) server for the **QUIK** terminal (MOEX / FORTS) via [QUIKSharp](https://github.com/finsight/QUIKSharp): portfolio readout, orders, stop orders, futures limits, option board, order book.

Works with **Cursor**, Claude Desktop, and any MCP client over **stdio**.

## Requirements

1. **QUIK** (Windows) with broker connection.
2. **QUIKSharp** Lua scripts in the QUIK `lua` folder — copy from [QUIKSharp/lua](https://github.com/finsight/QUIKSharp/tree/master/src/QuikSharp/lua).
3. In QUIK: **Services → Lua scripts** → add **QuikSharp.lua** → **Run**. Message like *QUIK# is waiting for client connection...*
4. Default TCP ports: requests **34130**, callbacks **34131** (QUIKSharp defaults).

## Install

```powershell
git clone https://github.com/SergeyGvozdev/mcp-quik.git
cd mcp-quik
py -3.11 -m venv .venv
.venv\Scripts\pip install -e .
```

Check connection (QUIK must be running):

```powershell
.venv\Scripts\python.exe scripts\test_quik_connection.py
```

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `QUIK_HOST` | `127.0.0.1` | QUIKSharp host |
| `QUIK_REQUESTS_PORT` | `34130` | Request socket |
| `QUIK_CALLBACKS_PORT` | `34131` | Callback socket |
| `QUIK_CLIENT_CODE` | — | Client code for **trading** tools |
| `QUIK_ACCOUNT` | — | Account for **trading** tools |
| `QUIK_FIRM_ID` | — | Firm id (FORTS / some filters) |
| `QUIK_FORTS_TRDACCID` | — | Optional FORTS account filter |

Read-only tools (`quik_ping`, `quik_get_portfolio`, …) do not require account env vars. Order placement requires `QUIK_CLIENT_CODE` and `QUIK_ACCOUNT` (or explicit tool parameters).

## Cursor

Copy and edit [`examples/cursor-mcp.json`](examples/cursor-mcp.json) into your Cursor MCP config (user or project `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "quik": {
      "command": "C:\\path\\to\\mcp-quik\\.venv\\Scripts\\python.exe",
      "args": ["-m", "mcp_quik.server"],
      "cwd": "C:\\path\\to\\mcp-quik",
      "env": {
        "QUIK_CLIENT_CODE": "YOUR_CLIENT_CODE",
        "QUIK_ACCOUNT": "YOUR_ACCOUNT"
      }
    }
  }
}
```

Restart MCP / Cursor after changes.

## MCP tools

| Tool | Description |
|------|-------------|
| `quik_ping` | Connection check |
| `quik_get_portfolio` | Accounts, cash, depo; optional orders / stop orders |
| `quik_get_futures_limits` | FORTS limits (`cbplimit`, margin, GO) |
| `quik_get_futures_holdings` | FORTS open positions |
| `quik_get_stop_orders` | Stop orders list |
| `quik_place_market_order` | Market order (`shares` in units, multiple of lot) |
| `quik_place_limit_order` | Limit order |
| `quik_place_stop_limit_order` | Stop-limit |
| `quik_place_take_profit_stop_order` | Take-profit stop |
| `quik_place_tp_sl_bracket_order` | TP + stop-limit bracket |
| `quik_kill_order` | Cancel order |
| `quik_kill_stop_order` | Cancel stop order |
| `quik_move_orders` | `MOVE_ORDERS` (mainly FORTS) |
| `quik_send_transaction` | Raw QUIK transaction JSON |
| `quik_get_option_board` | FORTS option board (`SPBOPT`) |
| `quik_get_quote_level2` | Order book |
| `quik_get_param_ex` | Instrument parameter (`LAST`, `BID`, …) |

**Note:** In QUIK transactions, `QUANTITY` for MOEX stocks is in **lots**; this server accepts `shares` in units and converts using `getSecurityInfo` lot size.

Terminal encoding is **Windows-1251**; MCP responses are **UTF-8** JSON.

## CLI examples

```powershell
# Market order (requires env QUIK_CLIENT_CODE / QUIK_ACCOUNT)
.venv\Scripts\python.exe scripts\place_market_order.py TQBR SBER 10 B
```

## Disclaimer

Trading via API is at your own risk. This software is not affiliated with ARQA Technologies / QUIK. Test on a demo account first.

## License

MIT — see [LICENSE](LICENSE).

## Publish to GitHub

See [PUBLISH.md](PUBLISH.md).
