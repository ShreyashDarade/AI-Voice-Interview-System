"""OpenAPI for views that answer with plain JSON instead of a serializer: list them as well, with their description."""
from drf_spectacular.openapi import AutoSchema
from drf_spectacular.types import OpenApiTypes


class ListedSchema(AutoSchema):
    def _get_serializer(self):
        view = self.view
        if hasattr(view, 'get_serializer') or hasattr(view, 'get_serializer_class') or getattr(view, 'serializer_class', None):
            return super()._get_serializer()
        return OpenApiTypes.OBJECT
