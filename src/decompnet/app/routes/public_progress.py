"""The public progress page (public_progress.py): its settings, publishing a project and taking it down."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ...network import NetworkError
from .. import public_progress
from . import App


def register(app: App) -> None:
    mcp, guard, body, call, fail = app.mcp, app.guard, app.body, app.call, app.fail

    def view(slug: str) -> dict:
        job = app.jobs.active({"public-progress"}, slug)
        return {**public_progress.status(app.home, slug), "job": job["id"] if job else None}

    @mcp.custom_route("/api/public-progress", methods=["GET", "POST"])
    async def api_public_progress(request: Request) -> Response:
        if (bad := guard(request, write=request.method == "POST")):
            return bad
        try:
            data = await body(request) if request.method == "POST" else request.query_params
            slug = str(data.get("slug", ""))

            def act():
                app.net.project_row(slug, sync=False)  # no such project: say so
                action = data.get("action") if request.method == "POST" else None
                if action == "save":
                    public_progress.configure(app.home, slug,
                                              published=bool(data.get("published")),
                                              names=bool(data.get("names")))
                elif action == "signout":
                    public_progress.sign_out(app.home)
                elif action == "signin" and not app.jobs.active({"public-progress"}, slug):
                    app.jobs.start("public-progress", lambda log: public_progress.sign_in(app.home, log), project=slug,
                                   cancel_message="Sign-in stopped.")
                elif action == "publish-all" and not app.jobs.active({"public-progress"}, slug):
                    app.jobs.start("public-progress", lambda log: public_progress.publish_all(app.net, app.home, log),
                                   project=slug, cancel_message="Publishing stopped. What was sent stays on the page.")
                elif action == "adopt" and not app.jobs.active({"public-progress"}, slug):
                    app.jobs.start("public-progress", lambda log: public_progress.adopt(app.net, app.home, slug, log),
                                   project=slug, cancel_message="Stopped. What matched so far stays.")
                elif action == "review" and not app.jobs.active({"public-progress"}, slug):
                    app.jobs.start("public-progress", lambda log: public_progress.review(app.net, app.home, log),
                                   project=slug, cancel_message="Stopped. Verdicts sent so far stay.")
                elif action in ("publish", "remove") and not app.jobs.active({"public-progress"}, slug):
                    work = public_progress.publish if action == "publish" else public_progress.remove
                    app.jobs.start("public-progress", lambda log: work(app.net, app.home, slug, log)
                                   if action == "publish" else work(app.home, slug, log), project=slug,
                                   cancel_message="Publishing stopped. What was sent stays on the page.")
                return view(slug)

            return JSONResponse(await call(act))
        except (NetworkError, ValueError, OSError) as error:
            return fail(error)
