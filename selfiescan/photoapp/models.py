from django.db import models,transaction
from django.contrib.auth.models import User
import uuid,secrets
import qrcode
from io import BytesIO
from django.core.files.base import ContentFile
from django.db.models.signals import post_save
from django.dispatch import receiver

from .tasks import process_photo
from storages.backends.s3 import S3Storage

class EventCoverStorage(S3Storage):
    querystring_auth = False

    object_parameters = {
        "CacheControl": "public, max-age=86400",
    }

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    profile_img = models.ImageField(upload_to = 'profile_pics/', default='default.jpg')
    
    def __str__(self):
        return self.user.username

TEXT_STYLE_CHOICES = [
    ("box", "Frosted Box"),
    ("plain", "Plain Text"),
    ("diagonal", "Diagonal"),
]
POSITION_CHOICES = [
    ("bottom_right", "Bottom Right"),
    ("bottom_left", "Bottom Left"),
    ("bottom_center", "Bottom Center"),
    ("top_right", "Top Right"),
]
FONT_CHOICES = [
    ("elegant", "Elegant"),
    ("modern", "Modern"),
    ("classic", "Classic"),
    ("stylish", "Stylish"),
    ("luxury", "Luxury"),
    ("handwritten", "Handwritten"),
    ("ultra_modern", "Ultra Modern"),
]


class Event(models.Model):
    photographer = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True)
    name = models.CharField(max_length=255)
    date = models.DateField(null=True, blank=True)
    location = models.CharField(max_length=255, blank=True, null=True)
    cover_image = models.ImageField(upload_to='event_covers/',null=True,blank=True, storage=EventCoverStorage())
    mobile_cover_image = models.ImageField(upload_to="event_covers/", null=True,blank=True,storage=EventCoverStorage())
    event_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    qr_code = models.ImageField(upload_to='qrcodes/', blank=True)
    branding_enabled = models.BooleanField(default=False)
    branding_image = models.ImageField(upload_to='branding/', null=True, blank=True)
    branding_text = models.CharField(max_length=100, blank=True, null=True)
    is_find_photos_enabled = models.BooleanField(default=True)
    is_downloadable = models.BooleanField(null=True, default=False) #download control over find photos
    is_public_gallery_enabled = models.BooleanField(default=False)
    is_public_gallery_downloadable = models.BooleanField(null=True, default=False)
    public_token = models.CharField(max_length=32, unique=True)
    studio_name = models.CharField(max_length=50, blank=True, null=True, editable=True)
    branding_text_style = models.CharField(max_length=10, choices=TEXT_STYLE_CHOICES, default="box")
    branding_position = models.CharField(max_length=20, choices=POSITION_CHOICES, default="bottom_right")
    branding_font = models.CharField(max_length=20, choices=FONT_CHOICES, default="modern")
    branding_opacity = models.PositiveSmallIntegerField(default=78)
    branding_logo_scale = models.PositiveSmallIntegerField(default=100)
    branding_text_scale = models.PositiveSmallIntegerField(default=100)
    
    def save(self, *args, **kwargs):
        if not self.public_token:
            self.public_token = secrets.token_hex(16)

        if not self.qr_code:
            qr = qrcode.make(f"https://photoflow.in/find/photos/{self.event_id}/")
            qr_io = BytesIO()
            qr.save(qr_io, format='PNG')
            self.qr_code.save(f"{self.event_id}.png", ContentFile(qr_io.getvalue()), save=False)
        super().save(*args, **kwargs)
        
        
class SubEvent(models.Model):
    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="subevents"
    )
    name = models.CharField(max_length=255)
    date = models.DateField(null=True, blank=True)
    order = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "date", "created_at"]

    def __str__(self):
        return f"{self.event.name} - {self.name}"
        
        
class EventShare(models.Model):
    event = models.ForeignKey(Event,on_delete=models.CASCADE,related_name = 'shares')
    token = models.UUIDField(default=uuid.uuid4, editable=False,unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"Share for {self.event.name} (Token: {self.token})"

# LEGACY: required for old migrations – do not remove
def event_photo_path(instance, filename):
    photographer_name = instance.event.photographer.username
    safe_event_name = "".join(c if c.isalnum() or c in " _-" else "_" for c in instance.event.name)
    return f"photos/{photographer_name}/{safe_event_name}/{filename}"

# LEGACY: required for old migrations – do not remove
def event_photo_branded_path(instance, filename):
    photographer_name = instance.event.photographer.username
    safe_event_name = "".join(c if c.isalnum() or c in " _-" else "_" for c in instance.event.name)
    return f"photos/{photographer_name}/{safe_event_name}_branded/{filename}"

def photo_upload_path(instance, filename, variant):
    photographer_id = instance.event.photographer.id
    event_id = instance.event.event_id
    return f"photos/photographer_{photographer_id}/event_{event_id}/{variant}/{filename}"

def original_path(instance, filename):
    return photo_upload_path(instance, filename, "originals")

def thumb_path(instance, filename):
    return photo_upload_path(instance, filename, "thumb")

def medium_path(instance, filename):
    return photo_upload_path(instance, filename, "medium")

def large_path(instance, filename):
    return photo_upload_path(instance, filename, "large")

def branded_path(instance, filename):
    return photo_upload_path(instance, filename, "branded")


class Photo(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE)
    image = models.ImageField(upload_to=original_path,max_length=500)
    thumb_image = models.ImageField(upload_to=thumb_path, null=True, blank=True,max_length=500)
    medium_image = models.ImageField(upload_to=medium_path, null=True, blank=True,max_length=500)
    large_image = models.ImageField(upload_to=large_path, null=True, blank=True,max_length=500)
    branded_image = models.ImageField(upload_to=branded_path, null=True, blank=True,max_length=500)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_processed = models.BooleanField(default=False)
    is_branded = models.BooleanField(default=False) 
    customer_selected = models.BooleanField(default=False)
    display_number = models.PositiveIntegerField(null=True, blank=True)
    subevent = models.ForeignKey(
        SubEvent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="photos"
    )

    

    def save(self, *args, **kwargs):
        if self.display_number is None:
            with transaction.atomic():
                max_number = (
                    Photo.objects
                    .select_for_update()
                    .filter(event=self.event)
                    .aggregate(models.Max('display_number'))['display_number__max']
                )
                self.display_number = (max_number or 0) + 1

        super().save(*args, **kwargs)


    def __str__(self):
        return f"Photo {self.id} for Event {self.event.name} and Photo {self.display_number} for {self.event.name}"

class FaceEncoding(models.Model):
    photo = models.ForeignKey(Photo, on_delete=models.CASCADE, related_name="encodings")
    encoding = models.BinaryField(null=True,blank=True)


@receiver(post_save, sender=Photo)
def run_face_encoding_task(sender, instance, created, **kwargs):
    if created:
        transaction.on_commit(
            lambda: process_photo.delay(instance.id)
        )


class Subscription(models.Model):
    SUBSCRIPTION_TYPES = (
        ('FREE','Free'),('PER_EVENT','Per Event'),('MONTHLY','Monthly'),('YEARLY','Yearly'),
    )
    photographer = models.ForeignKey(User,on_delete=models.CASCADE)
    subscription_type = models.CharField(max_length=20,choices=SUBSCRIPTION_TYPES,default="FREE")
    photo_count = models.IntegerField(default=0)
    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)
    last_notified = models.DateTimeField(null=True, blank=True)
    unsubscribed = models.BooleanField(default=False) #unsubscribe from email reminders
    

    def __str__(self):
        return f"{self.photographer.username} - {self.subscription_type}"

# class EventSubscription(models.Model):
#     event = models.ForeignKey(Event, on_delete=models.CASCADE)
#     photographer = models.ForeignKey(User,on_delete=models.CASCADE)
#     is_paid = models.BooleanField(default=False)

#     def __str__(self):
#         return f"Event {self.event.name} - Pain: {self.is_paid}"


class Payment(models.Model):
    PAYMENT_TYPES = (
        ('PER_EVENT', 'Per Event'),('YEARLY', 'Yearly'),('MONTHLY','Monthly')
    )
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),('COMPLETED', 'Completed'),('FAILED', 'Failed'),
    )
    photographer = models.ForeignKey(User, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=10,decimal_places=2)
    payment_type = models.CharField(max_length=20, choices=PAYMENT_TYPES)
    payment_id = models.CharField(max_length=200, null=True, blank=True)  # Razorpay payment_id
    order_id = models.CharField(max_length=200, null=True, blank=True)  # Razorpay order_id
    status = models.CharField(max_length=20, choices=STATUS_CHOICES,default="PENDING")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payment {self.id} - {self.photographer.username} - {self.status}"


class SiteStats(models.Model):
    photographer = models.OneToOneField(User, on_delete=models.CASCADE)
    total_face_search_queries = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Stats for {self.photographer.username}"
