from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.views import LoginView
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone

from .forms import (
    LoginForm,
    ParkingLotForm,
    ParkingSearchForm,
    ParkingSpaceForm,
    RegisterForm,
    ReservationForm,
    VehicleForm,
    combine_date_and_slot,
    half_hour_choices,
)
from .models import Payment, ParkingLot, ParkingSpace, PricingRule, Reservation, UserProfile, Vehicle

ACTIVE_RESERVATION_STATUSES = [
    Reservation.Status.PENDING, Reservation.Status.CONFIRMED]
RELEASE_BUFFER = timedelta(minutes=30)
OVERTIME_GRACE_MINUTES = 10

BASE_DEPOSITS = {
    "compact": Decimal("150.00"),
    "standard": Decimal("200.00"),
    "ev": Decimal("260.00"),
    "accessible": Decimal("160.00"),
}
DISTRICT_DEPOSIT_ADJUSTMENTS = {
    "tianhe": Decimal("80.00"),
    "yuexiu": Decimal("60.00"),
    "haizhu": Decimal("50.00"),
    "panyu": Decimal("40.00"),
    "baiyun": Decimal("30.00"),
}


def is_admin_user(user):
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    return getattr(getattr(user, "userprofile", None), "role", None) == UserProfile.Role.ADMIN


def template_context(request):
    return {"is_admin": is_admin_user(request.user)}


def driver_required(view_func):
    @login_required
    def wrapper(request, *args, **kwargs):
        if is_admin_user(request.user):
            return redirect("parking:admin_dashboard")
        return view_func(request, *args, **kwargs)

    return wrapper


def get_hourly_rate(space):
    rule = PricingRule.objects.filter(
        lot=space.lot, space_type=space.space_type, is_active=True).first()
    return rule.hourly_rate if rule else Decimal("0.00")


def get_deposit_amount(space):
    type_key = space.space_type.name.lower()
    base = BASE_DEPOSITS.get(type_key, Decimal("200.00"))
    district_key = (space.lot.district or "").lower()
    return base + DISTRICT_DEPOSIT_ADJUSTMENTS.get(district_key, Decimal("30.00"))


def next_space_code_for_lot(lot):
    numeric_codes = []
    width = 3
    for code in lot.spaces.values_list("space_code", flat=True):
        if code and code.isdigit():
            numeric_codes.append(int(code))
            width = max(width, len(code))
    next_number = (max(numeric_codes) + 1) if numeric_codes else 1
    return str(next_number).zfill(width)


def sync_lot_space_count(lot):
    if lot:
        ParkingLot.objects.filter(pk=lot.pk).update(
            total_spaces=lot.spaces.count())


def calculate_amounts(space, start_time, end_time):
    if not space or not start_time or not end_time or end_time <= start_time:
        return {
            "duration_hours": Decimal("0.0"),
            "hourly_rate": Decimal("0.00"),
            "parking_fee": Decimal("0.00"),
            "deposit_amount": Decimal("0.00"),
            "amount_due": Decimal("0.00"),
        }
    minutes = Decimal(int((end_time - start_time).total_seconds() // 60))
    duration_hours = minutes / Decimal("60")
    hourly_rate = get_hourly_rate(space)
    parking_fee = (hourly_rate * duration_hours).quantize(Decimal("0.01"))
    deposit_amount = get_deposit_amount(space)
    return {
        "duration_hours": duration_hours,
        "hourly_rate": hourly_rate,
        "parking_fee": parking_fee,
        "deposit_amount": deposit_amount,
        "amount_due": parking_fee + deposit_amount,
    }


def reservation_blocks_window(space, start_time, end_time):
    return Reservation.objects.filter(
        space=space,
        status__in=ACTIVE_RESERVATION_STATUSES,
        start_time__lt=end_time,
        end_time__gt=start_time - RELEASE_BUFFER,
    ).exists()


def space_window_state(space, start_time, end_time):
    if not start_time or not end_time or end_time <= start_time:
        return {"label": "--", "class": "muted", "is_available": False}
    if space.status in [ParkingSpace.Status.MAINTENANCE, ParkingSpace.Status.DISABLED]:
        return {"label": space.get_status_display(), "class": "disabled", "is_available": False}
    if space.status != ParkingSpace.Status.AVAILABLE:
        return {"label": space.get_status_display(), "class": space.status, "is_available": False}

    reservations = Reservation.objects.filter(
        space=space,
        status__in=ACTIVE_RESERVATION_STATUSES,
        start_time__lt=end_time,
        end_time__gt=start_time - RELEASE_BUFFER,
    )
    for reservation in reservations:
        if reservation.start_time < end_time and reservation.end_time > start_time:
            return {"label": "Booked", "class": "reserved", "is_available": False}
        if reservation.end_time < end_time and reservation.end_time + RELEASE_BUFFER > start_time:
            return {"label": "Release buffer", "class": "held", "is_available": False}

    return {"label": "Available", "class": "available", "is_available": True}


def parse_window_from_query(querydict):
    start_time = None
    end_time = None
    try:
        start_date = querydict.get("start_date")
        start_slot = querydict.get("start_time_slot")
        end_date = querydict.get("end_date")
        end_slot = querydict.get("end_time_slot")
        if start_date and start_slot:
            start_time = combine_date_and_slot(datetime.strptime(
                start_date, "%Y-%m-%d").date(), start_slot)
        if end_date and end_slot:
            end_time = combine_date_and_slot(
                datetime.strptime(end_date, "%Y-%m-%d").date(), end_slot)
    except (TypeError, ValueError):
        start_time = None
        end_time = None
    return start_time, end_time


def window_query_params(start_time, end_time):
    if not start_time or not end_time:
        return ""
    return (
        f"start_date={start_time.date().isoformat()}&start_time_slot={start_time.strftime('%H:%M')}"
        f"&end_date={end_time.date().isoformat()}&end_time_slot={end_time.strftime('%H:%M')}"
    )


def build_reserve_url(space, start_time=None, end_time=None):
    url = f"{reverse('parking:reservation_create')}?space={space.pk}"
    query = window_query_params(start_time, end_time)
    return f"{url}&{query}" if query else url


def build_space_slots(space, selected_start=None, selected_end=None):
    target_date = (selected_start or timezone.now()).date()
    day_start = timezone.make_aware(datetime.combine(
        target_date, datetime.min.time()), timezone.get_current_timezone())
    day_end = day_start + timedelta(days=1)
    relevant_reservations = list(
        Reservation.objects.filter(
            space=space,
            status__in=ACTIVE_RESERVATION_STATUSES,
            start_time__lt=day_end + RELEASE_BUFFER,
            end_time__gt=day_start - RELEASE_BUFFER,
        ).order_by("start_time")
    )

    slots = []
    for index in range(48):
        slot_start = day_start + timedelta(minutes=30 * index)
        slot_end = slot_start + timedelta(minutes=30)
        state = "available"
        label = "Available"

        if slot_end <= timezone.now():
            state = "unavailable"
            label = "Past"
        else:
            for reservation in relevant_reservations:
                if reservation.start_time < slot_end and reservation.end_time > slot_start:
                    state = "unavailable"
                    label = "Booked"
                    break
                if reservation.end_time <= slot_start < reservation.end_time + RELEASE_BUFFER:
                    state = "buffer"
                    label = "Release buffer"
                    break

        slots.append(
            {
                "start": slot_start,
                "end": slot_end,
                "state": state,
                "label": label,
                "available": state == "available",
            }
        )
    return slots


def home(request):
    if request.user.is_authenticated:
        if is_admin_user(request.user):
            return admin_dashboard(request)
        return driver_dashboard(request)
    return render(request, "parking/home.html", template_context(request))


def dashboard_redirect(request):
    if request.user.is_authenticated:
        if is_admin_user(request.user):
            return redirect("parking:admin_dashboard")
        return redirect("parking:driver_dashboard")
    return redirect("parking:login")


def register_view(request):
    if request.user.is_authenticated:
        return dashboard_redirect(request)

    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect("parking:driver_dashboard")

    context = template_context(request)
    context["form"] = form
    return render(request, "parking/register.html", context)


class SmartParkLoginView(LoginView):
    authentication_form = LoginForm
    template_name = "parking/login.html"

    def get_success_url(self):
        if is_admin_user(self.request.user):
            return reverse_lazy("parking:admin_dashboard")
        return reverse_lazy("parking:driver_dashboard")


def logout_view(request):
    logout(request)
    return redirect("parking:login")


@login_required
def driver_dashboard(request):
    if is_admin_user(request.user):
        return redirect("parking:admin_dashboard")
    context = template_context(request)
    context["upcoming_reservations"] = (
        Reservation.objects.select_related("space__lot", "vehicle", "payment")
        .filter(user=request.user, status__in=ACTIVE_RESERVATION_STATUSES, end_time__gte=timezone.now())
        .order_by("start_time")[:5]
    )
    context["vehicle_count"] = Vehicle.objects.filter(
        owner=request.user).count()
    context["reservation_count"] = Reservation.objects.filter(
        user=request.user).count()
    return render(request, "parking/driver_dashboard.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_dashboard(request):
    top_lots = (
        ParkingLot.objects.annotate(
            reservation_count=Count("spaces__reservations"))
        .order_by("-reservation_count", "name")[:5]
    )

    context = template_context(request)
    context["metrics"] = {
        "total_users": User.objects.count(),
        "total_lots": ParkingLot.objects.count(),
        "total_spaces": ParkingSpace.objects.count(),
        "total_reservations": Reservation.objects.count(),
        "confirmed_reservations": Reservation.objects.filter(status=Reservation.Status.CONFIRMED).count(),
        "cancelled_reservations": Reservation.objects.filter(status=Reservation.Status.CANCELLED).count(),
        "total_paid_revenue": Payment.objects.filter(status=Payment.Status.PAID).aggregate(total=Sum("amount"))["total"] or 0,
    }
    context["top_lots"] = top_lots
    context["recent_reservations"] = (
        Reservation.objects.select_related(
            "user__userprofile", "vehicle", "space__lot")
        .order_by("-created_at")[:8]
    )
    return render(request, "parking/admin_dashboard.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_user_list(request):
    users = (
        User.objects.select_related("userprofile")
        .annotate(
            vehicle_count=Count("vehicles", distinct=True),
            reservation_count=Count("reservations", distinct=True),
        )
        .order_by("username")
    )
    context = template_context(request)
    context["users"] = users
    return render(request, "parking/admin_user_list.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_lot_list(request):
    context = template_context(request)
    context["lots"] = (
        ParkingLot.objects.annotate(
            actual_space_count=Count("spaces", distinct=True),
            active_reservation_count=Count(
                "spaces__reservations",
                filter=Q(
                    spaces__reservations__status__in=ACTIVE_RESERVATION_STATUSES),
                distinct=True,
            ),
        )
        .order_by("name")
    )
    return render(request, "parking/admin_lot_list.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_lot_detail(request, pk):
    lot = get_object_or_404(ParkingLot, pk=pk)
    spaces = list(lot.spaces.select_related(
        "space_type").order_by("space_code"))
    form = ParkingSearchForm(request.GET or None)
    start_time = None
    end_time = None
    if form.is_valid():
        start_time = form.cleaned_data.get("start_time")
        end_time = form.cleaned_data.get("end_time")

    has_time_window = bool(start_time and end_time and end_time > start_time)
    normalized_window_query = query_string_for_window(start_time, end_time)

    for space in spaces:
        state = space_window_state(space, start_time, end_time) if has_time_window else {
            "label": "--", "class": "muted", "is_available": False}
        space.window_label = state["label"]
        space.window_class = state["class"]
        space.window_available = state["is_available"]
        space.detail_url = reverse(
            "parking:parking_space_detail", args=[space.pk])
        if normalized_window_query:
            space.detail_url = f"{space.detail_url}?{normalized_window_query}"

    reservations = (
        Reservation.objects.select_related(
            "user__userprofile", "vehicle", "space", "payment")
        .filter(space__lot=lot)
        .order_by("-start_time")[:30]
    )
    context = template_context(request)
    context.update({
        "lot": lot,
        "spaces": spaces,
        "reservations": reservations,
        "form": form,
        "start_time": start_time,
        "end_time": end_time,
        "has_time_window": has_time_window,
        "window_query": normalized_window_query,
    })
    return render(request, "parking/admin_lot_detail.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_lot_create(request):
    form = ParkingLotForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("parking:admin_lot_list")

    context = template_context(request)
    context["form"] = form
    context["title"] = "Add Parking Lot"
    return render(request, "parking/admin_lot_form.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_lot_update(request, pk):
    lot = get_object_or_404(ParkingLot, pk=pk)
    form = ParkingLotForm(request.POST or None, instance=lot)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("parking:admin_lot_list")

    context = template_context(request)
    context["form"] = form
    context["title"] = "Edit Parking Lot"
    return render(request, "parking/admin_lot_form.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_lot_delete(request, pk):
    lot = get_object_or_404(ParkingLot, pk=pk)
    space_count = lot.spaces.count()
    reservation_count = Reservation.objects.filter(space__lot=lot).count()

    if request.method == "POST":
        if space_count or reservation_count:
            lot.is_active = False
            lot.save(update_fields=["is_active"])
            messages.warning(
                request,
                f"{lot.name} has related spaces or reservations, so it was safely deactivated instead of deleted.",
            )
        else:
            lot_name = lot.name
            lot.delete()
            messages.success(request, f"{lot_name} was deleted.")
        return redirect("parking:admin_lot_list")

    context = template_context(request)
    context.update({
        "object": lot,
        "object_type": "parking lot",
        "cancel_url": reverse("parking:admin_lot_list"),
        "delete_url": reverse("parking:admin_lot_delete", args=[lot.pk]),
        "warning": (
            "This lot has related spaces or reservations. Confirming will deactivate it safely instead of deleting rows."
            if space_count or reservation_count
            else "This empty lot can be deleted permanently."
        ),
    })
    return render(request, "parking/admin_delete_confirm.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_space_list(request):
    context = template_context(request)
    context["lots"] = ParkingLot.objects.annotate(
        space_count=Count("spaces")).order_by("name")
    context["spaces"] = (
        ParkingSpace.objects.select_related("lot", "space_type")
        .order_by("lot__name", "space_code")
    )
    return render(request, "parking/admin_space_list.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_space_create(request):
    selected_lot = None
    lot_id = request.GET.get("lot") or request.POST.get("lot")
    if lot_id:
        selected_lot = get_object_or_404(ParkingLot, pk=lot_id)

    initial = {}
    if selected_lot and request.method != "POST":
        initial = {
            "lot": selected_lot,
            "space_code": next_space_code_for_lot(selected_lot),
        }

    form = ParkingSpaceForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        space = form.save()
        sync_lot_space_count(space.lot)
        if selected_lot:
            return redirect("parking:admin_lot_detail", pk=selected_lot.pk)
        return redirect("parking:admin_space_list")

    context = template_context(request)
    context["form"] = form
    context["title"] = "Add Parking Space"
    context["selected_lot"] = selected_lot
    context["cancel_url"] = reverse("parking:admin_lot_detail", args=[
                                    selected_lot.pk]) if selected_lot else reverse("parking:admin_space_list")
    return render(request, "parking/admin_space_form.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_space_update(request, pk):
    space = get_object_or_404(
        ParkingSpace.objects.select_related("lot"), pk=pk)
    old_lot = space.lot
    form = ParkingSpaceForm(request.POST or None, instance=space)
    if request.method == "POST" and form.is_valid():
        space = form.save()
        sync_lot_space_count(old_lot)
        sync_lot_space_count(space.lot)
        return redirect("parking:admin_lot_detail", pk=space.lot.pk)

    context = template_context(request)
    context["form"] = form
    context["title"] = "Edit Parking Space"
    context["selected_lot"] = None
    context["cancel_url"] = reverse(
        "parking:admin_lot_detail", args=[space.lot.pk])
    return render(request, "parking/admin_space_form.html", context)


@login_required
@user_passes_test(is_admin_user, login_url=reverse_lazy("parking:login"))
def admin_space_delete(request, pk):
    space = get_object_or_404(
        ParkingSpace.objects.select_related("lot", "space_type"), pk=pk)
    now = timezone.now()
    active_future_reservations = Reservation.objects.filter(
        space=space,
        status__in=ACTIVE_RESERVATION_STATUSES,
        end_time__gte=now,
    ).exists()
    has_reservation_history = Reservation.objects.filter(space=space).exists()

    if request.method == "POST":
        if active_future_reservations:
            messages.error(
                request,
                f"Space {space.space_code} cannot be deleted because it has active or future reservations.",
            )
        elif has_reservation_history:
            space.status = ParkingSpace.Status.DISABLED
            space.save(update_fields=["status"])
            messages.warning(
                request,
                f"Space {space.space_code} has reservation history, so it was safely disabled instead of deleted.",
            )
        else:
            lot = space.lot
            space_code = space.space_code
            try:
                space.delete()
                sync_lot_space_count(lot)
                messages.success(request, f"Space {space_code} was deleted.")
            except ProtectedError:
                space.status = ParkingSpace.Status.DISABLED
                space.save(update_fields=["status"])
                messages.warning(
                    request,
                    f"Space {space_code} is referenced by other records, so it was safely disabled instead of deleted.",
                )
        next_url = request.POST.get("next") or reverse("parking:admin_space_list")
        return redirect(next_url)

    back_url = request.GET.get("next") or reverse(
        "parking:admin_lot_detail", args=[space.lot.pk])
    context = template_context(request)
    context.update({
        "object": space,
        "object_type": "parking space",
        "cancel_url": back_url,
        "delete_url": reverse("parking:admin_space_delete", args=[space.pk]),
        "next_url": back_url,
        "warning": (
            "This space has active or future reservations and cannot be deleted."
            if active_future_reservations
            else "This space has reservation history. Confirming will disable it safely instead of deleting rows."
            if has_reservation_history
            else "This space can be deleted permanently."
        ),
        "disable_submit": active_future_reservations,
    })
    return render(request, "parking/admin_delete_confirm.html", context)


def query_string_for_window(start_time, end_time):
    return window_query_params(start_time, end_time)


def parking_search(request):
    form = ParkingSearchForm(request.GET or None)
    matching_spaces = ParkingSpace.objects.select_related("lot", "space_type").filter(
        lot__is_active=True,
        status=ParkingSpace.Status.AVAILABLE,
    )
    start_time = None
    end_time = None

    if form.is_valid():
        district = form.cleaned_data.get("district")
        space_type = form.cleaned_data.get("space_type")
        ev_support = form.cleaned_data.get("ev_support")
        start_time = form.cleaned_data.get("start_time")
        end_time = form.cleaned_data.get("end_time")

        if district:
            matching_spaces = matching_spaces.filter(
                lot__district__icontains=district)
        if space_type:
            matching_spaces = matching_spaces.filter(space_type=space_type)
        if ev_support:
            matching_spaces = matching_spaces.filter(supports_ev=True)
        if start_time and end_time:
            blocked_space_ids = Reservation.objects.filter(
                status__in=ACTIVE_RESERVATION_STATUSES,
                start_time__lt=end_time,
                end_time__gt=start_time - RELEASE_BUFFER,
            ).values("space_id")
            matching_spaces = matching_spaces.exclude(pk__in=blocked_space_ids)

    has_time_window = bool(start_time and end_time)

    if has_time_window:
        lot_available_counts = {
            row["lot_id"]: row["count"]
            for row in matching_spaces.values("lot_id").annotate(count=Count("id"))
        }
        lots = ParkingLot.objects.filter(
            pk__in=matching_spaces.values("lot_id"), is_active=True)
    else:
        lot_available_counts = {}
        lots = ParkingLot.objects.filter(is_active=True)
        if form.is_valid():
            district = form.cleaned_data.get("district")
            space_type = form.cleaned_data.get("space_type")
            ev_support = form.cleaned_data.get("ev_support")
            if district:
                lots = lots.filter(district__icontains=district)
            if space_type:
                lots = lots.filter(spaces__space_type=space_type)
            if ev_support:
                lots = lots.filter(spaces__supports_ev=True)

    lots = (
        lots.annotate(
            ev_space_count=Count(
                "spaces",
                filter=Q(spaces__status=ParkingSpace.Status.AVAILABLE,
                         spaces__supports_ev=True),
                distinct=True,
            )
        )
        .distinct()
        .order_by("name")
    )

    normalized_window_query = query_string_for_window(start_time, end_time)
    for lot in lots:
        lot.has_time_window = has_time_window
        lot.available_count = lot_available_counts.get(
            lot.pk) if has_time_window else None
        lot.total_count = lot.total_spaces or lot.spaces.count()
        lot.query_string = normalized_window_query

    # Prepare district autocomplete options (distinct, non-empty)
    districts_qs = ParkingLot.objects.values_list("district", flat=True).distinct(
    ).exclude(district__isnull=True).exclude(district__exact="").order_by("district")
    districts = [d for d in districts_qs if d]

    context = template_context(request)
    context.update({
        "form": form,
        "lots": lots,
        "start_time": start_time,
        "end_time": end_time,
        "has_time_window": has_time_window,
        "districts": districts,
    })
    return render(request, "parking/parking_search.html", context)


def parking_lot_detail(request, pk):
    lot = get_object_or_404(ParkingLot, pk=pk, is_active=True)
    spaces = lot.spaces.select_related("space_type").order_by("space_code")
    pricing_rules = PricingRule.objects.select_related(
        "space_type").filter(lot=lot, is_active=True)
    start_time, end_time = parse_window_from_query(request.GET)
    has_time_window = bool(start_time and end_time)
    normalized_window_query = query_string_for_window(start_time, end_time)

    for space in spaces:
        space.reserve_url = build_reserve_url(space, start_time, end_time)
        space.detail_url = reverse(
            "parking:parking_space_detail", args=[space.pk])
        if normalized_window_query:
            space.detail_url = f"{space.detail_url}?{normalized_window_query}"
        space.is_blocked = reservation_blocks_window(
            space, start_time, end_time) if has_time_window else False

    context = template_context(request)
    context.update({
        "lot": lot,
        "spaces": spaces,
        "pricing_rules": pricing_rules,
        "start_time": start_time,
        "end_time": end_time,
        "has_time_window": has_time_window,
        "window_query": normalized_window_query,
    })
    return render(request, "parking/parking_lot_detail.html", context)


def parking_space_detail(request, pk):
    space = get_object_or_404(ParkingSpace.objects.select_related(
        "lot", "space_type"), pk=pk, lot__is_active=True)
    start_time, end_time = parse_window_from_query(request.GET)
    slot_date_raw = request.GET.get("slot_date") or (
        start_time.date().isoformat() if start_time else None)
    selected_slot_date = None
    if slot_date_raw:
        try:
            selected_slot_date = datetime.strptime(
                slot_date_raw, "%Y-%m-%d").date()
        except ValueError:
            selected_slot_date = None
    if selected_slot_date is None:
        selected_slot_date = timezone.now().date()

    day_anchor = timezone.make_aware(datetime.combine(
        selected_slot_date, datetime.min.time()), timezone.get_current_timezone())
    pricing = calculate_amounts(space, start_time, end_time)
    slots = build_space_slots(space, day_anchor, end_time)
    back_query = query_string_for_window(start_time, end_time)
    reserve_url = build_reserve_url(
        space, start_time, end_time) if start_time and end_time and end_time > start_time else ""

    context = template_context(request)
    context.update({
        "space": space,
        "start_time": start_time,
        "end_time": end_time,
        "pricing": pricing,
        "slots": slots,
        "slot_date": selected_slot_date,
        "window_query": back_query,
        "reserve_url": reserve_url,
        "time_choices": half_hour_choices(),
        "can_reserve": not is_admin_user(request.user),
    })
    return render(request, "parking/parking_space_detail.html", context)


@driver_required
def reservation_create(request):
    initial = {}
    space = None
    space_id = request.GET.get("space") or request.POST.get("space")
    if space_id:
        space = get_object_or_404(ParkingSpace.objects.select_related(
            "lot", "space_type"), pk=space_id)
        initial["space"] = space_id
    for key in ["start_date", "start_time_slot", "end_date", "end_time_slot"]:
        if request.GET.get(key):
            initial[key] = request.GET.get(key)

    form = ReservationForm(request.POST or None,
                           user=request.user, initial=initial)
    preview_source = request.POST if request.method == "POST" else request.GET
    preview_start_time, preview_end_time = parse_window_from_query(
        preview_source)
    pricing = calculate_amounts(space, preview_start_time, preview_end_time)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            space = ParkingSpace.objects.select_for_update().select_related(
                "lot", "space_type").get(pk=form.cleaned_data["space"].pk)
            start_time = form.cleaned_data["start_time"]
            end_time = form.cleaned_data["end_time"]
            has_conflict = Reservation.objects.select_for_update().filter(
                space=space,
                status__in=ACTIVE_RESERVATION_STATUSES,
                start_time__lt=end_time,
                end_time__gt=start_time - RELEASE_BUFFER,
            ).exists()
            if has_conflict:
                form.add_error(
                    "space", "This space is blocked by another booking or its 30-minute release buffer.")
            elif space.status in [ParkingSpace.Status.MAINTENANCE, ParkingSpace.Status.DISABLED]:
                form.add_error(
                    "space", "This parking space cannot be reserved.")
            else:
                pricing = calculate_amounts(space, start_time, end_time)
                reservation = form.save(commit=False)
                reservation.user = request.user
                reservation.status = Reservation.Status.PENDING
                reservation.parking_fee = pricing["parking_fee"]
                reservation.deposit_amount = pricing["deposit_amount"]
                reservation.deposit_status = Reservation.DepositStatus.HELD
                reservation.total_amount = pricing["amount_due"]
                reservation.save()
                Payment.objects.update_or_create(
                    reservation=reservation,
                    defaults={"amount": reservation.total_amount,
                              "status": Payment.Status.UNPAID},
                )
                return redirect("parking:reservation_list")
    elif space:
        start_time, end_time = parse_window_from_query(request.GET)
        pricing = calculate_amounts(space, start_time, end_time)

    context = template_context(request)
    context.update({
        "form": form,
        "selected_space": space,
        "pricing": pricing,
        "grace_minutes": OVERTIME_GRACE_MINUTES,
        "preview_start_time": preview_start_time,
        "preview_end_time": preview_end_time,
    })
    return render(request, "parking/reservation_form.html", context)


@driver_required
def reservation_list(request):
    reservations = (
        Reservation.objects.select_related(
            "payment", "space__lot", "space__space_type", "vehicle")
        .filter(user=request.user)
        .order_by("-start_time")
    )
    cancellable_statuses = [
        Reservation.Status.PENDING, Reservation.Status.CONFIRMED]

    context = template_context(request)
    context.update(
        {
            "reservations": reservations,
            "cancellable_statuses": cancellable_statuses,
            "pending_status": Reservation.Status.PENDING,
            "completed_status": Reservation.Status.COMPLETED,
            "cancelled_status": Reservation.Status.CANCELLED,
            "now": timezone.now(),
        }
    )
    return render(request, "parking/reservation_list.html", context)


@driver_required
def reservation_cancel(request, pk):
    reservation = get_object_or_404(Reservation, pk=pk, user=request.user)
    if request.method == "POST" and reservation.status in ACTIVE_RESERVATION_STATUSES and reservation.start_time > timezone.now():
        reservation.status = Reservation.Status.CANCELLED
        reservation.deposit_status = Reservation.DepositStatus.REFUNDED
        reservation.save(
            update_fields=["status", "deposit_status", "updated_at"])
        if hasattr(reservation, "payment") and reservation.payment.status == Payment.Status.PAID:
            reservation.payment.status = Payment.Status.REFUNDED
            reservation.payment.save(update_fields=["status"])
    return redirect("parking:reservation_list")


@driver_required
def reservation_pay(request, pk):
    reservation = get_object_or_404(Reservation, pk=pk, user=request.user)
    if request.method == "POST" and reservation.status == Reservation.Status.PENDING:
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(
                pk=reservation.pk, user=request.user)
            if reservation.status == Reservation.Status.PENDING:
                Payment.objects.update_or_create(
                    reservation=reservation,
                    defaults={"amount": reservation.total_amount,
                              "status": Payment.Status.PAID, "paid_at": timezone.now()},
                )
                reservation.status = Reservation.Status.CONFIRMED
                reservation.save(update_fields=["status", "updated_at"])
    return redirect("parking:reservation_list")


@driver_required
def vehicle_list(request):
    context = template_context(request)
    context["vehicles"] = Vehicle.objects.filter(
        owner=request.user).order_by("plate_no")
    return render(request, "parking/vehicle_list.html", context)


@driver_required
def vehicle_create(request):
    form = VehicleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        vehicle = form.save(commit=False)
        vehicle.owner = request.user
        vehicle.save()
        return redirect("parking:vehicle_list")

    context = template_context(request)
    context["form"] = form
    context["title"] = "Add Vehicle"
    return render(request, "parking/vehicle_form.html", context)


@driver_required
def vehicle_update(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk, owner=request.user)
    form = VehicleForm(request.POST or None, instance=vehicle)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("parking:vehicle_list")

    context = template_context(request)
    context["form"] = form
    context["title"] = "Edit Vehicle"
    return render(request, "parking/vehicle_form.html", context)


@driver_required
def vehicle_delete(request, pk):
    vehicle = get_object_or_404(Vehicle, pk=pk, owner=request.user)
    if request.method == "POST":
        vehicle.delete()
        return redirect("parking:vehicle_list")

    context = template_context(request)
    context["vehicle"] = vehicle
    return render(request, "parking/vehicle_confirm_delete.html", context)
