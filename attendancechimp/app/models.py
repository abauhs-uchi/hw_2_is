"""
See ERD in app/docs/my-data-model.png
"""

import datetime
import zoneinfo

from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone

from PIL import Image, ImageOps
from pyzbar.pyzbar import decode as zbar_decode, ZBarSymbol

CHICAGO = zoneinfo.ZoneInfo("America/Chicago")


class InstructorProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    instructor_name = models.CharField(max_length=200)


class StudentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    student_name = models.CharField(max_length=200)


class Course(models.Model):
    # course_name holds the unique course-number string, e.g. "DATA13600"
    course_name = models.CharField(max_length=200, unique=True)
    instructor = models.ForeignKey(InstructorProfile, on_delete=models.CASCADE)
    # Human-readable summary kept from HW5, e.g. "Mon,Wed 10:00-11:20"
    meeting_schedule = models.CharField(max_length=200, blank=True, default="")

    # HW6: one boolean per weekday
    mon = models.BooleanField(default=False)
    tue = models.BooleanField(default=False)
    wed = models.BooleanField(default=False)
    thu = models.BooleanField(default=False)
    fri = models.BooleanField(default=False)

    # HW6: class start/end as time-of-day (Chicago local time)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)

    def meets_on_day(self, weekday):
        """weekday follows Python's datetime.weekday(): Mon=0 ... Sun=6."""
        days = [self.mon, self.tue, self.wed, self.thu, self.fri]
        return 0 <= weekday < len(days) and days[weekday]


class Enrollment(models.Model):
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    course = models.ForeignKey(Course, on_delete=models.CASCADE)

    class Meta:
        unique_together = ('student', 'course')


class Lecture(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE)
    date = models.DateTimeField()
    qr_identifier = models.CharField(max_length=32, unique=True)


class QRCodeUpload(models.Model):
    student = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    lecture = models.ForeignKey(Lecture, null=True, blank=True,
                                on_delete=models.SET_NULL)
    image = models.FileField(upload_to='qr_uploads/')
    upload_time = models.DateTimeField(auto_now_add=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def is_instructor(user):
    return (user.is_authenticated
            and InstructorProfile.objects.filter(user=user).exists())


def is_student(user):
    return (user.is_authenticated
            and StudentProfile.objects.filter(user=user).exists())


def getUploadsForCourse(course):
    """
    Return a list of QRCodeUpload objects for the course number `course`
    that were made on a meeting day, between start_time and end_time
    (inclusive), judged in Chicago local time.

    Returns [] if the course does not exist.
    """
    course_obj = Course.objects.filter(course_name=course).first()
    if course_obj is None:
        return []
    if course_obj.start_time is None or course_obj.end_time is None:
        return []

    # Upload -> Lecture -> Course
    uploads = (QRCodeUpload.objects
               .filter(lecture__course=course_obj)
               .select_related('student__user')
               .order_by('upload_time'))

    valid = []
    for upload in uploads:
        t = upload.upload_time
        if timezone.is_naive(t):
            t = timezone.make_aware(t, datetime.timezone.utc)
        local = t.astimezone(CHICAGO)   # stored in UTC -> convert first

        if not course_obj.meets_on_day(local.weekday()):
            continue
        if course_obj.start_time <= local.time() <= course_obj.end_time:
            valid.append(upload)
    return valid



def decodeQR(image):
    """
    Return the text encoded in the image's QR code, or None if the image
    has no readable QR code (or isn't an image at all). Never raises.
    """
    try:
        if hasattr(image, "seek"):
            image.seek(0)
        img = Image.open(image)
        img.load()                              # force full decode now

        # Try the plain image first, then a few cleanups that help with
        # the medium/poor quality test images.
        gray = img.convert("L")
        attempts = [
            img,
            gray,
            ImageOps.autocontrast(gray),
            gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS),
            gray.point(lambda p: 255 if p > 128 else 0),   # hard threshold
        ]
        for candidate in attempts:
            codes = zbar_decode(candidate, symbols=[ZBarSymbol.QRCODE])
            if codes:
                return codes[0].data.decode("utf-8")
        return None
    except Exception:
        return None
    finally:
        # Rewind so the caller can still save the file afterwards
        try:
            image.seek(0)
        except Exception:
            pass