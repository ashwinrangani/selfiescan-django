from django.urls import path
from photoapp.api import views

urlpatterns = [
    path("test/", views.api_test, name="api_test"),
    path("auth/me/", views.AuthMeAPIView.as_view(), name="api_auth_me"),
    path("events/", views.EventsAPIView.as_view(), name="api_events"),
    path("events/<uuid:event_id>/",views.EventDetailAPIView.as_view(),name="api_event_details"),
    path("events/<uuid:event_id>/photos/", views.EventPhotosAPIView.as_view(), name="api_event_photos"),
    path("events/<uuid:event_id>/photos/<int:photo_id>/", views.EventPhotoDetailAPIView.as_view(), name="api_event_photo_detail"),
    path("events/<uuid:event_id>/subevents/", views.EventSubEventsAPIView.as_view(), name="event-subevents"),
    path("events/<uuid:event_id>/subevents/<int:subevent_id>/",views.EventSubEventDetailAPIView.as_view(),name="event-subevent-detail"),
    path("auth/me/profile-image/",views.ProfileImageUploadAPIView.as_view(),name="api_profile_image_upload"),
    path("events/<uuid:event_id>/cover/",views.EventCoverImageAPIView.as_view(),name="api_event_cover"),
]