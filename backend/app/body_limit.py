from starlette.responses import JSONResponse


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PATCH", "PUT"}:
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        maximum = (
            (25 if path.endswith(("/attachments", "/transcribe", "/analyze-image")) else 1)
            * 1024
            * 1024
        )
        messages = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            size += len(message.get("body", b""))
            if size > maximum:
                response = JSONResponse(
                    {"detail": "Request body is too large"},
                    status_code=413,
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
                )
                return await response(scope, receive, send)
            messages.append(message)
            if not message.get("more_body", False):
                break
        position = 0

        async def replay():
            nonlocal position
            if position < len(messages):
                value = messages[position]
                position += 1
                return value
            return await receive()

        await self.app(scope, replay, send)
