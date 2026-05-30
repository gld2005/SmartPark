from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .forms import ReservationForm
from .models import ParkingLot, ParkingSpace, Payment, Reservation, SpaceType, UserProfile, Vehicle


def create_user(username, role=UserProfile.Role.DRIVER):
    user = User.objects.create_user(username=username, password="password123")
    UserProfile.objects.create(user=user, role=role, phone=username)
    return user


def create_vehicle(owner, plate_no):
    return Vehicle.objects.create(owner=owner, plate_no=plate_no)


def create_parking_lot(name="Lot A"):
    return ParkingLot.objects.create(name=name, district="Central", address="1 Road")


def create_parking_space(lot, space_type, space_code):
    return ParkingSpace.objects.create(lot=lot, space_type=space_type, space_code=space_code)


def create_reservation(user, vehicle, space, start_time, end_time, status=Reservation.Status.PENDING, total_amount=Decimal("0.00")):
    return Reservation.objects.create(
        user=user,
        vehicle=vehicle,
        space=space,
        start_time=start_time,
        end_time=end_time,
        status=status,
        total_amount=total_amount,
    )


class ReservationLogicTests(TestCase):
    def setUp(self):
        self.user = create_user("driver1")
        self.other_user = create_user("driver2")
        self.vehicle = create_vehicle(self.user, "SP001")
        self.other_vehicle = create_vehicle(self.other_user, "SP002")
        self.lot = create_parking_lot()
        self.space_type = SpaceType.objects.create(name="Standard")
        self.space = create_parking_space(self.lot, self.space_type, "A001")
        self.other_space = create_parking_space(self.lot, self.space_type, "A002")
        self.start = timezone.localtime(timezone.now() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        self.end = self.start + timedelta(hours=2)

    def reservation_form(self, vehicle, space, start_time, end_time, user=None):
        start_time = timezone.localtime(start_time)
        end_time = timezone.localtime(end_time)
        return ReservationForm(
            data={
                "vehicle": vehicle.pk,
                "space": space.pk,
                "start_date": start_time.date().isoformat(),
                "start_time_slot": start_time.strftime("%H:%M"),
                "end_date": end_time.date().isoformat(),
                "end_time_slot": end_time.strftime("%H:%M"),
            },
            user=user or self.user,
        )

    def test_reservation_form_accepts_valid_request(self):
        form = self.reservation_form(self.vehicle, self.space, self.start, self.end)

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["start_time"], self.start)
        self.assertEqual(form.cleaned_data["end_time"], self.end)

    def test_reservation_form_rejects_end_before_start(self):
        form = self.reservation_form(self.vehicle, self.space, self.end, self.start)

        self.assertFalse(form.is_valid())
        self.assertIn("end_date", form.errors)

    def test_reservation_rejects_overlapping_time_for_same_space(self):
        create_reservation(self.other_user, self.other_vehicle, self.space, self.start, self.end, Reservation.Status.CONFIRMED)

        form = self.reservation_form(
            self.vehicle,
            self.space,
            self.start + timedelta(minutes=30),
            self.end + timedelta(hours=1),
        )

        self.assertFalse(form.is_valid())
        self.assertIn("space", form.errors)

    def test_reservation_allows_non_overlapping_time(self):
        create_reservation(self.other_user, self.other_vehicle, self.space, self.start, self.end, Reservation.Status.CONFIRMED)

        form = self.reservation_form(
            self.vehicle,
            self.space,
            self.end + timedelta(minutes=30),
            self.end + timedelta(hours=2),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_user_cannot_reserve_with_another_users_vehicle(self):
        form = self.reservation_form(self.other_vehicle, self.space, self.start, self.end, user=self.user)

        self.assertFalse(form.is_valid())
        self.assertIn("vehicle", form.errors)

    def test_driver_cannot_access_another_users_reservation(self):
        reservation = create_reservation(self.other_user, self.other_vehicle, self.space, self.start, self.end)
        self.client.login(username="driver1", password="password123")

        response = self.client.post(reverse("parking:reservation_pay", args=[reservation.pk]))
        reservation.refresh_from_db()

        self.assertEqual(response.status_code, 404)
        self.assertEqual(reservation.status, Reservation.Status.PENDING)

    def test_cancelled_reservation_no_longer_blocks_new_reservation(self):
        create_reservation(self.other_user, self.other_vehicle, self.space, self.start, self.end, Reservation.Status.CANCELLED)

        form = self.reservation_form(
            self.vehicle,
            self.space,
            self.start + timedelta(minutes=30),
            self.end + timedelta(hours=1),
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_paid_payment_confirms_reservation(self):
        reservation = create_reservation(self.user, self.vehicle, self.space, self.start, self.end, total_amount=Decimal("20.00"))
        self.client.login(username="driver1", password="password123")

        response = self.client.post(reverse("parking:reservation_pay", args=[reservation.pk]))
        reservation.refresh_from_db()

        self.assertRedirects(response, reverse("parking:reservation_list"))
        self.assertEqual(reservation.status, Reservation.Status.CONFIRMED)
        self.assertEqual(reservation.payment.status, Payment.Status.PAID)

    def test_register_creates_driver_profile_and_logs_in(self):
        response = self.client.post(
            reverse("parking:register"),
            {
                "phone": "13800009999",
                "password1": "StrongPass123",
                "password2": "StrongPass123",
            },
        )

        user = User.objects.get(username="13800009999")
        self.assertRedirects(response, reverse("parking:driver_dashboard"))
        self.assertEqual(user.userprofile.role, UserProfile.Role.DRIVER)
        self.assertEqual(user.userprofile.phone, "13800009999")


class AdminDeleteTests(TestCase):
    def setUp(self):
        self.admin = create_user("admin1", UserProfile.Role.ADMIN)
        self.admin.is_staff = True
        self.admin.save(update_fields=["is_staff"])
        self.driver = create_user("driver1")
        self.vehicle = create_vehicle(self.driver, "SP101")
        self.lot = create_parking_lot("Delete Lot")
        self.space_type = SpaceType.objects.create(name="Standard")
        self.space = create_parking_space(self.lot, self.space_type, "D001")
        self.start = timezone.localtime(timezone.now() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        self.end = self.start + timedelta(hours=2)

    def test_non_admin_cannot_delete_lot(self):
        self.client.login(username="driver1", password="password123")

        response = self.client.post(reverse("parking:admin_lot_delete", args=[self.lot.pk]))

        self.assertEqual(response.status_code, 302)
        self.lot.refresh_from_db()
        self.assertTrue(self.lot.is_active)

    def test_admin_lot_delete_safely_deactivates_lot_with_spaces(self):
        self.client.login(username="admin1", password="password123")

        response = self.client.post(reverse("parking:admin_lot_delete", args=[self.lot.pk]))

        self.assertRedirects(response, reverse("parking:admin_lot_list"))
        self.lot.refresh_from_db()
        self.assertFalse(self.lot.is_active)
        self.assertTrue(ParkingSpace.objects.filter(pk=self.space.pk).exists())

    def test_admin_space_delete_prevents_active_future_reservation(self):
        create_reservation(
            self.driver,
            self.vehicle,
            self.space,
            self.start,
            self.end,
            Reservation.Status.CONFIRMED,
        )
        self.client.login(username="admin1", password="password123")

        response = self.client.post(reverse("parking:admin_space_delete", args=[self.space.pk]))

        self.assertRedirects(response, reverse("parking:admin_space_list"))
        self.space.refresh_from_db()
        self.assertEqual(self.space.status, ParkingSpace.Status.AVAILABLE)

    def test_admin_space_delete_removes_space_without_reservations(self):
        self.client.login(username="admin1", password="password123")

        response = self.client.post(reverse("parking:admin_space_delete", args=[self.space.pk]))

        self.assertRedirects(response, reverse("parking:admin_space_list"))
        self.assertFalse(ParkingSpace.objects.filter(pk=self.space.pk).exists())
