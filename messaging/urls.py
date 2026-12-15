from django.urls import path

from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("<int:conversation_id>/", views.conversation_detail, name="conversation_detail"),
    path("new/<str:username>/", views.new_conversation, name="new_conversation"),
    path("<int:conversation_id>/archive/", views.archive_conversation, name="archive_conversation"),
    path("api/unread-count/", views.unread_count_api, name="unread_count_api"),
]
