from django.contrib import admin
from .models import Comment, Entry, JiraExportSnapshot, JiraParticipantCoefficient, Project


class CommentInline(admin.TabularInline):
    model = Comment
    extra = 0


@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = ("reference", "theme", "kind", "owner", "due_date", "status")
    list_filter = ("kind", "status", "theme")
    search_fields = ("reference", "measure", "owner")
    inlines = [CommentInline]


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name",)


@admin.register(JiraParticipantCoefficient)
class JiraParticipantCoefficientAdmin(admin.ModelAdmin):
    list_display = ("participant_name", "hours_per_day")
    search_fields = ("participant_name",)


@admin.register(JiraExportSnapshot)
class JiraExportSnapshotAdmin(admin.ModelAdmin):
    list_display = ("name", "project", "filter_name", "created_at")
    list_filter = ("project",)
    search_fields = ("name", "filter_name")
    readonly_fields = ("data",)
