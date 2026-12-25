from django.contrib import admin

from .models import Interview, Resume, Scorecard


@admin.register(Resume)
class ResumeAdmin(admin.ModelAdmin):
    list_display = ['id', 'tenant', 'candidate_name', 'email', 'created_at']
    search_fields = ['candidate_name', 'email']


@admin.register(Interview)
class InterviewAdmin(admin.ModelAdmin):
    list_display = ['id', 'tenant', 'candidate_name', 'status', 'start_time', 'end_time']
    list_filter = ['status']
    search_fields = ['candidate_name', 'candidate_email']


admin.site.register(Scorecard)
