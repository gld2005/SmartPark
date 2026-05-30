from datetime import datetime

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.utils import timezone

from .models import ParkingLot, ParkingSpace, Reservation, SpaceType, UserProfile, Vehicle


def half_hour_choices():
    return [(f"{hour:02d}:{minute:02d}", f"{hour:02d}:{minute:02d}") for hour in range(24) for minute in (0, 30)]


def combine_date_and_slot(date_value, slot_value):
    if not date_value or not slot_value:
        return None
    hour, minute = [int(part) for part in slot_value.split(":")]
    naive = datetime.combine(date_value, datetime.min.time()).replace(
        hour=hour, minute=minute)
    return timezone.make_aware(naive, timezone.get_current_timezone())


class BootstrapFormMixin:
    def _apply_bootstrap(self):
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "form-check-input")
            else:
                field.widget.attrs.setdefault("class", "form-control")


class RegisterForm(BootstrapFormMixin, UserCreationForm):
    phone = forms.CharField(max_length=30, label="Phone number")

    class Meta:
        model = User
        fields = ["phone", "password1", "password2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
        self.fields["phone"].help_text = "Use a reachable phone number. Administrators may use it for violation or refund notices."

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if User.objects.filter(username=phone).exists():
            raise forms.ValidationError(
                "An account with this phone number already exists.")
        return phone

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = self.cleaned_data["phone"]
        user.email = ""
        if commit:
            user.save()
            UserProfile.objects.create(
                user=user, role=UserProfile.Role.DRIVER, phone=self.cleaned_data["phone"])
        return user


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    username = forms.CharField(label="Phone number")
    error_messages = {
        "invalid_login": "Please enter a correct phone number and password. Note that both fields may be case-sensitive.",
        "inactive": "This account is inactive.",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()
        self.fields["username"].widget.attrs.setdefault(
            "placeholder", "e.g. 13800000001")

    def clean(self):
        identifier = (self.cleaned_data.get("username") or "").strip()
        if identifier:
            user = User.objects.filter(username=identifier).first()
            if user is None:
                profile = UserProfile.objects.select_related(
                    "user").filter(phone=identifier).first()
                if profile:
                    user = profile.user
            if user is not None:
                self.cleaned_data["username"] = user.get_username()
        return super().clean()


class VehicleForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ["plate_no", "brand", "model", "color"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class ParkingLotForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ParkingLot
        fields = ["name", "district", "address", "total_spaces", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class ParkingSpaceForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ParkingSpace
        fields = ["lot", "space_type", "space_code", "supports_ev", "status"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_bootstrap()


class HalfHourWindowMixin:
    def _install_half_hour_window_fields(self, required=False):
        self.fields["start_date"] = forms.DateField(
            required=required,
            widget=forms.DateInput(
                attrs={"type": "date", "placeholder": "YYYY/MM/DD", "lang": "en"}),
            label="Start date",
        )
        self.fields["start_time_slot"] = forms.ChoiceField(
            required=required,
            choices=half_hour_choices(),
            label="Start time",
        )
        self.fields["end_date"] = forms.DateField(
            required=required,
            widget=forms.DateInput(
                attrs={"type": "date", "placeholder": "YYYY/MM/DD", "lang": "en"}),
            label="End date",
        )
        self.fields["end_time_slot"] = forms.ChoiceField(
            required=required,
            choices=half_hour_choices(),
            label="End time",
        )
        for name in ["start_date", "start_time_slot", "end_date", "end_time_slot"]:
            if name in self.initial:
                self.fields[name].initial = self.initial[name]

    def _clean_window(self, require_window=False):
        start_date = self.cleaned_data.get("start_date")
        start_slot = self.cleaned_data.get("start_time_slot")
        end_date = self.cleaned_data.get("end_date")
        end_slot = self.cleaned_data.get("end_time_slot")
        start_time = combine_date_and_slot(start_date, start_slot)
        end_time = combine_date_and_slot(end_date, end_slot)

        if require_window and not start_time:
            self.add_error("start_date", "Select a start date and start time.")
        if require_window and not end_time:
            self.add_error("end_date", "Select an end date and end time.")
        if start_time and end_time and end_time <= start_time:
            self.add_error("end_date", "End time must be after start time.")

        self.cleaned_data["start_time"] = start_time
        self.cleaned_data["end_time"] = end_time
        return start_time, end_time


class ParkingSearchForm(BootstrapFormMixin, HalfHourWindowMixin, forms.Form):
    district = forms.CharField(required=False)
    space_type = forms.ModelChoiceField(
        queryset=SpaceType.objects.all(), required=False)
    ev_support = forms.BooleanField(
        required=False, label="EV support required")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._install_half_hour_window_fields(required=False)
        self._apply_bootstrap()
        # Attach a datalist by id to the district input for minimal client-side autocomplete
        try:
            self.fields["district"].widget.attrs.setdefault(
                "list", "districts")
        except Exception:
            pass

    def clean(self):
        cleaned_data = super().clean()
        self._clean_window(require_window=False)
        return cleaned_data


class ReservationForm(BootstrapFormMixin, HalfHourWindowMixin, forms.ModelForm):
    class Meta:
        model = Reservation
        fields = ["vehicle", "space"]

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._install_half_hour_window_fields(required=True)
        self.user = user
        if user is not None:
            self.fields["vehicle"].queryset = Vehicle.objects.filter(
                owner=user).order_by("plate_no")
        self.fields["space"].queryset = ParkingSpace.objects.select_related("lot", "space_type").exclude(
            status__in=[ParkingSpace.Status.MAINTENANCE,
                        ParkingSpace.Status.DISABLED]
        )
        self._apply_bootstrap()

    def clean(self):
        cleaned_data = super().clean()
        vehicle = cleaned_data.get("vehicle")
        space = cleaned_data.get("space")
        start_time, end_time = self._clean_window(require_window=True)

        if self.user and vehicle and vehicle.owner_id != self.user.id:
            self.add_error("vehicle", "Select one of your own vehicles.")

        if space and space.status in [ParkingSpace.Status.MAINTENANCE, ParkingSpace.Status.DISABLED]:
            self.add_error("space", "This parking space cannot be reserved.")

        if space and start_time and end_time and end_time > start_time:
            from datetime import timedelta
            has_conflict = Reservation.objects.filter(
                space=space,
                status__in=[Reservation.Status.PENDING,
                            Reservation.Status.CONFIRMED],
                start_time__lt=end_time,
                end_time__gt=start_time - timedelta(minutes=30),
            ).exists()
            if has_conflict:
                self.add_error(
                    "space", "This space is blocked by another booking or its 30-minute release buffer.")

        return cleaned_data

    def save(self, commit=True):
        reservation = super().save(commit=False)
        reservation.start_time = self.cleaned_data["start_time"]
        reservation.end_time = self.cleaned_data["end_time"]
        if commit:
            reservation.save()
        return reservation
