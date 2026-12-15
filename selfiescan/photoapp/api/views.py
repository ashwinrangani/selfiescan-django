from rest_framework.response import Response
from rest_framework.decorators import api_view
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from ..models import Event, Photo, SubEvent, Profile
from .serializers import (EventCreateSerializer, EventDetailSerializer, 
                          EventSerializer, EventUpdateSerializer, 
                          PhotoSerializer, SubEventSerializer, 
                          AuthMeUpdateSerializer,EventCoverImageSerializer)
from .serializers import ProfileImageUploadSerializer
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework import status
from django.shortcuts import get_object_or_404
from .pagination import PhotoPagination
from allauth.headless.contrib.rest_framework.authentication import (
    XSessionTokenAuthentication,
)
from rest_framework.authentication import SessionAuthentication
from django.db import transaction
from ..models import Photo, Subscription

@api_view(["GET"])
def api_test(request):
    return Response({
        "message": "PhotoFlow API is working"
    })


class AuthMeAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        profile = getattr(user, 'profile', None)

        profile_img_url = None

        if profile and profile.profile_img:
            profile_img_url = request.build_absolute_uri(
                profile.profile_img.url
            )

        display_name = f"{user.first_name} {user.last_name}".strip()

        # Fall back to username if no first/last name is available.
        if not display_name:
            display_name = user.username

        return Response({
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "display_name": display_name,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "profile_img": profile_img_url,
        })
    def patch(self, request):
        
        serializer = AuthMeUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user

        for field, value in serializer.validated_data.items():
            setattr(user, field, value.strip())

        user.save(
            update_fields=list(serializer.validated_data.keys())
        )

        # Return the same complete user data as GET.
        return self.get(request)

class ProfileImageUploadAPIView(APIView):
    authentication_classes = [XSessionTokenAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        serializer = ProfileImageUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        profile, created = Profile.objects.get_or_create(
            user=request.user
        )

        profile.profile_img = serializer.validated_data['image']
        profile.save(update_fields=['profile_img'])

        return Response({
            "message": "Profile image updated successfully.",
            "profile_img": request.build_absolute_uri(
                profile.profile_img.url
            ),
        }, status=status.HTTP_200_OK)        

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

        # Delete associated photos and restore FREE quota.
        deleted_count = delete_photos_and_restore_quota(
            Photo.objects.filter(event=event),
            request.user
        )

        if event.qr_code:
            event.qr_code.delete(save=False)

        if event.branding_image:
            event.branding_image.delete(save=False)

        event.delete()

        return Response(status=204)




def delete_photos_and_restore_quota(photos_queryset, photographer):
    """
    Delete photos and restore the photographer's FREE upload allowance.
    """

    with transaction.atomic():

        # Lock the subscription to prevent conflicts with concurrent uploads.
        subscription = (
            Subscription.objects.select_for_update()
            .filter(photographer=photographer)
            .first()
        )

        # Get the actual photos being deleted.
        photos = list(photos_queryset)

        if not photos:
            return 0

        photo_ids = [photo.id for photo in photos]
        deleted_count = len(photo_ids)

        # Delete all associated storage files.
        for photo in photos:
            for field_name in (
                "image",
                "thumb_image",
                "medium_image",
                "large_image",
                "branded_image",
            ):
                file_field = getattr(photo, field_name)

                if file_field:
                    file_field.delete(save=False)

        # Delete database records.
        Photo.objects.filter(id__in=photo_ids).delete()

        # Restore the free upload allowance.
        if subscription and subscription.subscription_type == "FREE":
            subscription.photo_count = max(
                0,
                subscription.photo_count - deleted_count
            )

            subscription.save(update_fields=["photo_count"])

        return deleted_count

    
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

        deleted_count = delete_photos_and_restore_quota(
            photos,
            request.user
        )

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

        deleted_count = delete_photos_and_restore_quota(
            Photo.objects.filter(
                id=photo.id,
                event=event
            ),
            request.user
        )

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

from PIL import Image
from io import BytesIO
from django.core.files.base import ContentFile

MAX_DIMENSION = 2000

def process_cover_image(uploaded_image):
    with Image.open(uploaded_image) as img:

        # Preserve transparency with a white background
        if img.mode in ("RGBA", "LA") or "transparency" in img.info:
            img = img.convert("RGBA")
            background = Image.new("RGB", img.size, "white")
            background.paste(img, mask=img.getchannel("A"))
            img = background
        else:
            img = img.convert("RGB")

        # Resize only if either dimension exceeds 2000px
        if max(img.size) > MAX_DIMENSION:
            img.thumbnail(
                (MAX_DIMENSION, MAX_DIMENSION),
                Image.Resampling.LANCZOS
            )

        output = BytesIO()

        img.save(
            output,
            format="JPEG",
            quality=82,
            optimize=True,
            progressive=True,
        )

        output.seek(0)

        return ContentFile(output.read(), name="cover.jpg")
    

class EventCoverImageAPIView(APIView):
    authentication_classes = [
        XSessionTokenAuthentication,
        SessionAuthentication,
    ]
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        serializer = EventCoverImageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        image_type = serializer.validated_data["type"]

        # Select the appropriate model field
        field_name = (
            "mobile_cover_image"
            if image_type == "mobile"
            else "cover_image"
        )

        old_image = getattr(event, field_name)
        old_image_name = old_image.name if old_image else None

        processed_image = process_cover_image(
            serializer.validated_data["image"]
        )

        new_image_name = None
        image_field = getattr(event, field_name)

        try:
            image_field.save(
                f"{event.name}_{image_type}_cover.jpg",
                processed_image,
                save=False,
            )

            new_image_name = image_field.name

            event.save(update_fields=[field_name])

        except Exception:
            if new_image_name:
                image_field.storage.delete(new_image_name)
            raise

        # Delete previous S3 image after successful replacement
        if old_image_name and old_image_name != new_image_name:
            image_field.storage.delete(old_image_name)

        return Response({
            "message": f"{image_type.capitalize()} cover image updated successfully.",
            "type": image_type,
            "cover_image": request.build_absolute_uri(
                image_field.url
            ),
        }, status=status.HTTP_200_OK)

    def delete(self, request, event_id):
        event = get_object_or_404(
            Event,
            event_id=event_id,
            photographer=request.user,
        )

        image_type = request.query_params.get("type", "desktop")

        if image_type not in ["desktop", "mobile"]:
            return Response(
                {"detail": "Invalid cover image type."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        field_name = (
            "mobile_cover_image"
            if image_type == "mobile"
            else "cover_image"
        )

        image_field = getattr(event, field_name)

        if image_field:
            old_image_name = image_field.name

            setattr(event, field_name, None)
            event.save(update_fields=[field_name])

            image_field.storage.delete(old_image_name)

        return Response(status=status.HTTP_204_NO_CONTENT)
