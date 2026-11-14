from rest_framework.response import Response
from rest_framework.decorators import api_view
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from ..models import Event, Photo, SubEvent
from .serializers import EventCreateSerializer, EventDetailSerializer, EventSerializer, EventUpdateSerializer, PhotoSerializer, SubEventSerializer
from django.shortcuts import get_object_or_404
from .pagination import PhotoPagination
from allauth.headless.contrib.rest_framework.authentication import (
    XSessionTokenAuthentication,
)


@api_view(["GET"])
def api_test(request):
    return Response({
        "message": "PhotoFlow API is working"
    })


class AuthMeAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            "id": request.user.id,
            "username": request.user.username,
            "email": request.user.email,
        })

class EventsAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        events = Event.objects.filter(
            photographer=request.user
        ).order_by("-date")

        serializer = EventSerializer(events, many=True)

        return Response(serializer.data)

    def post(self, request):
        serializer = EventCreateSerializer(data=request.data)

        if serializer.is_valid():
            event = serializer.save(
                photographer=request.user
            )

            return Response(
                EventSerializer(event).data,
                status=201
            )

        return Response(
            serializer.errors,
            status=400
        )
    
    def delete(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )   

    # Delete all photos and their S3 files
        photos = Photo.objects.filter(event=event)

        for photo in photos:
            if photo.image:
                photo.image.delete(save=False)

            if photo.thumb_image:
                photo.thumb_image.delete(save=False)

            if photo.medium_image:
                photo.medium_image.delete(save=False)

            if photo.large_image:
                photo.large_image.delete(save=False)

            if photo.branded_image:
                photo.branded_image.delete(save=False)

            photo.delete()

    # Delete event-level files
        if event.qr_code:
            event.qr_code.delete(save=False)

        if event.branding_image:
            event.branding_image.delete(save=False)

    # Delete the event and its related database records
        event.delete()

        return Response(status=204)
    
class EventDetailAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        serializer = EventDetailSerializer(
            event,
            context={"request": request},
        )

        return Response(serializer.data)

    def patch(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        serializer = EventUpdateSerializer(
            event,
            data=request.data,
            partial=True,
        )

        if serializer.is_valid():
            event = serializer.save()

            return Response(
                EventDetailSerializer(event).data
            )

        return Response(
            serializer.errors,
            status=400
        )

    def delete(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        photos = Photo.objects.filter(event=event)

        for photo in photos:
            if photo.image:
                photo.image.delete(save=False)

            if photo.thumb_image:
                photo.thumb_image.delete(save=False)

            if photo.medium_image:
                photo.medium_image.delete(save=False)

            if photo.large_image:
                photo.large_image.delete(save=False)

            if photo.branded_image:
                photo.branded_image.delete(save=False)

            photo.delete()

        if event.qr_code:
            event.qr_code.delete(save=False)

        if event.branding_image:
            event.branding_image.delete(save=False)

        event.delete()

        return Response(status=204)

class EventPhotosAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    
    def get(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        photos = Photo.objects.filter(
            event=event
        ).order_by("-display_number")

        subevent_id = request.query_params.get("subevent")

        if subevent_id == "none":
            photos = photos.filter(subevent__isnull=True)

        elif subevent_id:
            # Ensure the session belongs to this event.
            subevent = get_object_or_404(
                SubEvent,
                id=subevent_id,
                event=event,
            )

            photos = photos.filter(subevent=subevent)

        paginator = PhotoPagination()

        page = paginator.paginate_queryset(
            photos,
            request,
            view=self,
        )

        serializer = PhotoSerializer(
            page,
            many=True,
            context={"request": request},
        )

        return paginator.get_paginated_response(serializer.data)

    
    def delete(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        delete_all = request.data.get("delete_all", False)
        photo_ids = request.data.get("photo_ids", [])
        exclude_photo_ids = request.data.get("exclude_photo_ids", [])

        if delete_all:
            photos = Photo.objects.filter(event=event)

            if exclude_photo_ids:
                photos = photos.exclude(
                    id__in=exclude_photo_ids
                )

        elif photo_ids:
            photos = Photo.objects.filter(
                event=event,
                id__in=photo_ids,
            )

        else:
            return Response(
                {"detail": "No photos specified for deletion."},
                status=400,
            )

        for photo in photos:
            if photo.image:
                photo.image.delete(save=False)

            if photo.thumb_image:
                photo.thumb_image.delete(save=False)

            if photo.medium_image:
                photo.medium_image.delete(save=False)

            if photo.large_image:
                photo.large_image.delete(save=False)

            if photo.branded_image:
                photo.branded_image.delete(save=False)

        photos.delete()

        return Response(status=204)

class EventPhotoDetailAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def delete(self, request, event_id, photo_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        photo = get_object_or_404(
            Photo,
            id=photo_id,
            event=event,
        )

        if photo.image:
            photo.image.delete(save=False)

        if photo.thumb_image:
            photo.thumb_image.delete(save=False)

        if photo.medium_image:
            photo.medium_image.delete(save=False)

        if photo.large_image:
            photo.large_image.delete(save=False)

        if photo.branded_image:
            photo.branded_image.delete(save=False)

        photo.delete()

        return Response(status=204)

class EventSubEventsAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        subevents = event.subevents.all()

        serializer = SubEventSerializer(
            subevents,
            many=True,
        )

        return Response(serializer.data)

    def post(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        serializer = SubEventSerializer(
            data=request.data,
        )

        if serializer.is_valid():
            subevent = serializer.save(event=event)

            return Response(
                SubEventSerializer(subevent).data,
                status=201,
            )

        return Response(
            serializer.errors,
            status=400,
        )
class EventSubEventDetailAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id, subevent_id):
        subevent = get_object_or_404(
            SubEvent,
            id=subevent_id,
            event__event_id=event_id,
            event__photographer=request.user,
        )

        serializer = SubEventSerializer(subevent)

        return Response(serializer.data)

    def patch(self, request, event_id, subevent_id):
        subevent = get_object_or_404(
            SubEvent,
            id=subevent_id,
            event__event_id=event_id,
            event__photographer=request.user,
        )

        serializer = SubEventSerializer(
            subevent,
            data=request.data,
            partial=True,
        )

        if serializer.is_valid():
            serializer.save()

            return Response(
                SubEventSerializer(subevent).data
            )

        return Response(
            serializer.errors,
            status=400,
        )

    def delete(self, request, event_id, subevent_id):
        subevent = get_object_or_404(
            SubEvent,
            id=subevent_id,
            event__event_id=event_id,
            event__photographer=request.user,
        )

        subevent.delete()

        return Response(status=204)