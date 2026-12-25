from django.urls import path
from rest_framework.routers import DefaultRouter

from hiring import practice_views as p
from hiring import views as h

from . import views as v

router = DefaultRouter(use_regex_path=False)
router.include_root_view = False
router.register('jobs', h.JobViewSet)
router.register('invites', h.InviteViewSet)
router.register('interviews', v.InterviewViewSet)
router.register('resumes', v.ResumeViewSet)

urlpatterns = [
    path('health/live/', v.LiveView.as_view()),
    path('health/ready/', v.ReadyView.as_view()),
    path('analytics/', v.AnalyticsView.as_view()),
    path('analytics/fairness/', v.FairnessView.as_view()),
    path('candidates/', v.CandidatesView.as_view()),
    path('candidates/profile/', v.CandidateProfileView.as_view()),
    path('interviews/<uuid:pk>/feedback-letter/', v.FeedbackLetterView.as_view()),
    path('recordings/<uuid:recording_id>/', v.RecordingView.as_view()),
    path('practice/', p.PracticeView.as_view()),
    path('practice/<uuid:pk>/', p.PracticeRoundView.as_view()),
    path('candidate/<str:token>/', h.CandidateInviteView.as_view()),
    path('candidate/<str:token>/resume/', h.CandidateResumeView.as_view()),
    path('candidate/<str:token>/calendar.ics', h.CandidateCalendarView.as_view()),
    path('candidate/<str:token>/begin/', h.CandidateBeginView.as_view()),
    path('candidate/<str:token>/feedback/', h.CandidateFeedbackView.as_view()),
    path('candidate/<str:token>/fairness/', h.CandidateFairnessView.as_view()),
    *router.urls,
]
