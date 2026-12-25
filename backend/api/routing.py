from django.urls import path

from interview.consumers import InterviewConsumer
from proctoring.consumers import ProctorConsumer
from proctoring.side_camera import SideCameraConsumer

websocket_urlpatterns = [
    path('ws/interview/<uuid:interview_id>/', InterviewConsumer.as_asgi()),
    path('ws/side-camera/<uuid:session_id>/', SideCameraConsumer.as_asgi()),
    path('ws/proctor/<uuid:session_id>/', ProctorConsumer.as_asgi()),
]
