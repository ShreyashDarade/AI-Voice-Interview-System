"""Answers of the API are about one person or one team: no browser, proxy or CDN may keep them, unless a view says otherwise."""
from django.utils.decorators import sync_and_async_middleware
from asgiref.sync import iscoroutinefunction


@sync_and_async_middleware
def private_responses(get_response):
    def mark(response):
        if not response.has_header('Cache-Control'):
            response['Cache-Control'] = 'private, no-store'
        return response

    if iscoroutinefunction(get_response):
        async def middleware(request):
            return mark(await get_response(request))
    else:
        def middleware(request):
            return mark(get_response(request))
    return middleware
