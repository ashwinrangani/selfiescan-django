from rest_framework import serializers
from twisted.test import obj
from django.urls import reverse
from ..models import Event, Photo, SubEvent





class EventSerializer(serializers.ModelSerializer):
    photo_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Event
        fields = [
            "event_id",
            "name",
            "date",
            "location",
            "is_find_photos_enabled",
            "is_downloadable",
            "is_public_gallery_enabled",
            "photo_count",
           
        ]

    def get_photo_count(self, obj):
        return obj.photo_set.count()


class EventCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = [
            "name",
            "date",
            "location",
        ]
class EventDetailSerializer(serializers.ModelSerializer):
    photo_count = serializers.SerializerMethodField()
    public_url = serializers.SerializerMethodField()
    cover_image = serializers.ImageField(read_only=True)
    class Meta:
        model = Event
        fields = [
            "event_id",
            "name",
            "date",
            "location",
            "branding_enabled",
            "branding_text",
            "is_find_photos_enabled",
            "is_downloadable",
            "is_public_gallery_enabled",
            "is_public_gallery_downloadable",
            "studio_name",
            "photo_count",
            "public_url",
            "cover_image",
        ]

    def get_photo_count(self, obj):
        return obj.photo_set.count()

    def get_public_url(self, obj):
        if not obj.is_public_gallery_enabled:
            return None

        request = self.context.get("request")
        path = reverse(
            "public_gallery",
            args=[obj.event_id, obj.public_token],
        )

        if request:
            return request.build_absolute_uri(path)

        return path

class PhotoSerializer(serializers.ModelSerializer):
    thumb_url = serializers.SerializerMethodField()
    medium_url = serializers.SerializerMethodField()
    large_url = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = Photo
        fields = [
            "id",
            "display_number",
            "thumb_url",
            "medium_url",
            "large_url",
            "download_url",
            "is_processed",
            "is_branded",
            "uploaded_at",
        ]

    def get_thumb_url(self, obj):
        if obj.thumb_image:
            return obj.thumb_image.url
        return None

    def get_medium_url(self, obj):
        if obj.medium_image:
            return obj.medium_image.url
        return None

    def get_large_url(self, obj):
        if obj.large_image:
            return obj.large_image.url
        return None

    def get_download_url(self, obj):
        if obj.large_image:
            return obj.large_image.url

        if obj.image:
            return obj.image.url

        return None
class EventUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = [
            "name",
            "date",
            "location",
            "is_find_photos_enabled",
            "is_downloadable",
            "is_public_gallery_enabled",
            "is_public_gallery_downloadable",
        ]

class SubEventSerializer(serializers.ModelSerializer):
    photo_count = serializers.SerializerMethodField()

    class Meta:
        model = SubEvent
        fields = [
            "id",
            "name",
            "date",
            "order",
            "photo_count",
            "created_at",
        ]

    def get_photo_count(self, obj):
        return obj.photos.count()


class AuthMeUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=150,
    )
    last_name = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=150,
    )

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                "Provide at least one field to update."
            )

        return attrs

class ProfileImageUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()

    def validate_image(self, image):
        max_size = 5 * 1024 * 1024  # 5 MB

        if image.size > max_size:
            raise serializers.ValidationError(
                "Image size cannot exceed 5 MB."
            )

        return image

class EventCoverImageSerializer(serializers.Serializer):
    image = serializers.ImageField()
    type = serializers.ChoiceField(
        choices=["desktop", "mobile"],
        default="desktop",
    )

    def validate_image(self, image):
        max_size = 5 * 1024 * 1024  # 5 MB

        if image.size > max_size:
            raise serializers.ValidationError(
                "Cover image cannot exceed 5 MB."
            )

        return image