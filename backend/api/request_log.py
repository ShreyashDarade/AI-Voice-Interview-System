"""The request log without what people typed: the part of an address after "?" can hold a name or an e-mail address."""
from django_structlog.middlewares import RequestMiddleware


class RequestLog(RequestMiddleware):
    def format_request(self, request) -> str:
        return f'{request.method} {request.path}'
