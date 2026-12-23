"""Lending idle computers of yours over a tailnet (lend.py): this computer as the host that gets help, and as the
idle computer that helps another. The GUI's "Lend computers" panel uses these."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ...network import NetworkError
from .. import lend, lend_pairing
from . import App


def register(app: App) -> None:
    net, mcp, guard, body, call, fail = app.net, app.mcp, app.guard, app.body, app.call, app.fail

    @mcp.custom_route("/api/lend", methods=["GET"])
    async def api_lend(request: Request) -> Response:
        if (bad := guard(request)):
            return bad
        return JSONResponse(await call(net.lend.status))

    @mcp.custom_route("/api/lend/peers", methods=["GET"])
    async def api_lend_peers(request: Request) -> Response:
        """Your other online computers on the tailnet, and which of them accept helpers (for the dropdown)."""
        if (bad := guard(request)):
            return bad
        return JSONResponse(await call(lend.peers))

    @mcp.custom_route("/api/lend/host", methods=["POST"])
    async def api_lend_host(request: Request) -> Response:
        """Start or stop the server lent computers pair with, or make a one-time pairing code for one."""
        if (bad := guard(request, write=True)):
            return bad
        action = str((await body(request)).get("action", ""))
        host = net.lend.host
        try:
            if action == "start":
                return JSONResponse(await call(host.start))
            if action == "stop":
                await call(host.stop)
                return JSONResponse(await call(host.status))
            if action == "code":
                return JSONResponse(await call(host.code))
        except NetworkError as error:
            return fail(error)
        return fail(ValueError("action is start, stop or code"))

    @mcp.custom_route("/api/lend/pair", methods=["POST"])
    async def api_lend_pair(request: Request) -> Response:
        """Pair this computer with a host (a computer of the host's own Tailscale account needs no code), and with `start`
        begin lending at once; or forget a pairing."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        try:
            if data.get("remove"):
                if net.lend.lender.server == lend_pairing.clean_server(str(data["remove"])):
                    await call(net.lend.lender.stop)
                await call(lend_pairing.unpair, net.lend.internal, str(data["remove"]))
            else:
                item = await call(lend_pairing.pair, net.lend.internal, str(data.get("server", "")),
                                  str(data.get("code", "")), str(data.get("name", "")))
                if data.get("start"):  # one step for the usual case: connect, then lend
                    await call(net.lend.lender.start, item["server"])
        except NetworkError as error:
            return fail(error)
        return JSONResponse(await call(net.lend.status))

    @mcp.custom_route("/api/lend/lending", methods=["POST"])
    async def api_lend_lending(request: Request) -> Response:
        """Start or stop lending this computer's idle processors to a host it is paired with."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        try:
            if data.get("action") == "stop":
                await call(net.lend.lender.stop)
            elif data.get("action") == "start":
                await call(net.lend.lender.start, str(data.get("server", "")))
            else:
                return fail(ValueError("action is start or stop"))
        except NetworkError as error:
            return fail(error)
        return JSONResponse(await call(net.lend.status))
