from django.urls import path

from . import views as v

urlpatterns = [
    path('', v.ProviderListView.as_view()),
    path('job-links/', v.JobLinkListView.as_view()),
    path('job-links/<uuid:pk>/', v.JobLinkDetailView.as_view()),
    path('job-links/<uuid:pk>/stages/', v.StagesView.as_view()),
    path('job-links/<uuid:pk>/preview/', v.CandidatePreviewView.as_view()),
    path('job-links/<uuid:pk>/import/', v.CandidateImportView.as_view()),
    path('candidates/', v.CandidateLinkListView.as_view()),
    path('candidates/<uuid:pk>/push/', v.ResultPushView.as_view()),
    path('webhooks/<uuid:connection_id>/', v.VendorWebhookView.as_view()),
    path('<slug:provider>/', v.ConnectionView.as_view()),
    path('<slug:provider>/jobs/', v.VendorJobsView.as_view()),
]
