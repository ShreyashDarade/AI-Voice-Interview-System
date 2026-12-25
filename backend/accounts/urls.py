from django.conf import settings
from django.urls import path

from . import views as v

urlpatterns = [
    path('me/', v.MeView.as_view()),
    path('organisations/', v.CreateOrganisationView.as_view()),
    path('organisation/', v.OrganisationView.as_view()),
    path('organisation/api-key/', v.ApiKeyView.as_view()),
    path('organisation/ai/', v.AiView.as_view()),
    path('organisation/ai/keys/', v.AiKeysView.as_view()),
    path('organisation/ai/keys/<str:provider>/', v.AiKeyView.as_view()),
    path('organisation/webhooks/', v.WebhookView.as_view()),
    path('organisation/members/', v.MembersView.as_view()),
    path('organisation/members/<int:pk>/', v.MemberView.as_view()),
    path('organisation/members/invites/<uuid:pk>/', v.MemberInviteView.as_view()),
    path('organisation/leave/', v.LeaveView.as_view()),
    path('account/', v.AccountView.as_view()),
    path('organisation/audit-log/', v.AuditLogView.as_view()),
    path('join/<str:token>/', v.JoinView.as_view()),
]

if settings.TEST_MAIL:
    from .test_mail import TestMailView
    urlpatterns.append(path('test-mail/', TestMailView.as_view()))
