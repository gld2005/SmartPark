import time
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.utils import OperationalError
from django.utils import timezone

from parking.models import (
    ParkingLot,
    ParkingSpace,
    Payment,
    PricingRule,
    Reservation,
    UserProfile,
    Vehicle,
)


INSERT_THRESHOLD = 1.0
SEARCH_DELETE_THRESHOLD = 2.0
BENCH_PREFIX = "BENCH"


class Command(BaseCommand):
    help = "Benchmark SmartPark database insert/search/delete operations."

    def add_arguments(self, parser):
        parser.add_argument("--repeat", type=int, default=3, help="Number of benchmark repetitions.")
        parser.add_argument("--verbose", action="store_true", help="Print per-run timing details.")

    def handle(self, *args, **options):
        repeat = options["repeat"]
        if repeat < 1:
            raise CommandError("--repeat must be at least 1.")

        try:
            context = self.get_benchmark_context()
        except OperationalError as exc:
            raise CommandError(
                "Could not connect to the configured database. "
                "Start MySQL and verify the DB_ENGINE, DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, and DB_PORT settings."
            ) from exc
        self.validate_context(context)

        results = defaultdict(list)
        created_reservation_ids = []
        created_vehicle_ids = []

        try:
            for run_number in range(1, repeat + 1):
                if options["verbose"]:
                    self.stdout.write(f"Run {run_number}/{repeat}")

                vehicle = self.time_operation(
                    "Insert Vehicle",
                    INSERT_THRESHOLD,
                    results,
                    lambda: self.insert_vehicle(context["driver"], run_number),
                    options["verbose"],
                )
                created_vehicle_ids.append(vehicle.id)

                reservation = self.time_operation(
                    "Insert Reservation",
                    INSERT_THRESHOLD,
                    results,
                    lambda: self.insert_reservation(context, context["existing_vehicle"]),
                    options["verbose"],
                )
                created_reservation_ids.append(reservation.id)

                self.time_operation(
                    "Search Available Spaces",
                    SEARCH_DELETE_THRESHOLD,
                    results,
                    lambda: self.search_available_spaces(context),
                    options["verbose"],
                )
                self.time_operation(
                    "Search User History",
                    SEARCH_DELETE_THRESHOLD,
                    results,
                    lambda: self.search_user_history(context["driver"]),
                    options["verbose"],
                )
                self.time_operation(
                    "Search Admin Stats",
                    SEARCH_DELETE_THRESHOLD,
                    results,
                    self.search_admin_stats,
                    options["verbose"],
                )
                self.time_operation(
                    "Delete Test Reservation",
                    SEARCH_DELETE_THRESHOLD,
                    results,
                    lambda: self.delete_reservation(reservation),
                    options["verbose"],
                )
                created_reservation_ids.remove(reservation.id)

                self.time_operation(
                    "Delete Test Vehicle",
                    SEARCH_DELETE_THRESHOLD,
                    results,
                    lambda: self.delete_vehicle(vehicle),
                    options["verbose"],
                )
                created_vehicle_ids.remove(vehicle.id)
        finally:
            self.cleanup(created_reservation_ids, created_vehicle_ids)

        self.print_results(results)

    def get_benchmark_context(self):
        driver = (
            User.objects.filter(userprofile__role=UserProfile.Role.DRIVER, reservations__isnull=False)
            .distinct()
            .order_by("id")
            .first()
        )
        if driver is None:
            driver = (
                User.objects.filter(userprofile__role=UserProfile.Role.DRIVER)
                .order_by("id")
                .first()
            )
        if driver is None:
            driver = (
                User.objects.filter(vehicles__isnull=False, reservations__isnull=False)
                .distinct()
                .order_by("id")
                .first()
            )
        if driver is None:
            driver = User.objects.filter(vehicles__isnull=False).order_by("id").first()

        existing_vehicle = (
            Vehicle.objects.filter(owner=driver)
            .order_by("id")
            .first()
            if driver
            else None
        )

        space = (
            ParkingSpace.objects.select_related("lot", "space_type")
            .filter(lot__is_active=True, status=ParkingSpace.Status.AVAILABLE)
            .order_by("id")
            .first()
        )
        reservation_count = Reservation.objects.count()
        payment_count = Payment.objects.count()

        return {
            "driver": driver,
            "existing_vehicle": existing_vehicle,
            "space": space,
            "reservation_count": reservation_count,
            "payment_count": payment_count,
        }

    def validate_context(self, context):
        missing = []
        if context["driver"] is None:
            missing.append("at least one driver user")
        if context["existing_vehicle"] is None:
            missing.append("at least one existing vehicle for the driver")
        if context["space"] is None:
            missing.append("at least one active available parking space")
        if context["reservation_count"] < 1:
            missing.append("reservation data for history/statistics searches")
        if context["payment_count"] < 1:
            missing.append("payment data for revenue statistics")

        if missing:
            self.stdout.write(self.style.WARNING("Not enough seed data to run benchmark."))
            self.stdout.write("Missing: " + ", ".join(missing))
            self.stdout.write("Run: python manage.py seed_demo_data --full")
            raise CommandError("Benchmark skipped because required seed data is missing.")

    def time_operation(self, name, threshold, results, func, verbose=False):
        start = time.perf_counter()
        value = func()
        elapsed = time.perf_counter() - start
        results[name].append((elapsed, threshold))
        if verbose:
            status = "PASS" if elapsed <= threshold else "FAIL"
            self.stdout.write(f"  {name}: {elapsed:.4f}s {status}")
        return value

    def insert_vehicle(self, driver, run_number):
        timestamp = timezone.now().strftime("%H%M%S%f")
        with transaction.atomic():
            return Vehicle.objects.create(
                owner=driver,
                plate_no=f"{BENCH_PREFIX}{timestamp}{run_number:02d}"[:20],
                brand="Benchmark",
                model="DB Test",
                color="Gray",
            )

    def insert_reservation(self, context, vehicle):
        space = context["space"]
        start_time = timezone.now().replace(second=0, microsecond=0) + timedelta(days=365, minutes=5)
        end_time = start_time + timedelta(hours=1)

        with transaction.atomic():
            locked_space = ParkingSpace.objects.select_for_update().select_related("lot", "space_type").get(pk=space.pk)
            has_conflict = Reservation.objects.select_for_update().filter(
                space=locked_space,
                status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED],
                start_time__lt=end_time,
                end_time__gt=start_time,
            ).exists()
            if has_conflict:
                raise CommandError("Benchmark reservation window unexpectedly conflicts with existing data.")

            total_amount = self.calculate_total_amount(locked_space, start_time, end_time)
            return Reservation.objects.create(
                user=vehicle.owner,
                vehicle=vehicle,
                space=locked_space,
                start_time=start_time,
                end_time=end_time,
                status=Reservation.Status.PENDING,
                parking_fee=total_amount,
                deposit_amount=Decimal("0.00"),
                deposit_status=Reservation.DepositStatus.HELD,
                overtime_detected=False,
                overtime_minutes=0,
                total_amount=total_amount,
            )

    def calculate_total_amount(self, space, start_time, end_time):
        rule = PricingRule.objects.filter(lot=space.lot, space_type=space.space_type, is_active=True).first()
        hourly_rate = rule.hourly_rate if rule else Decimal("8.00")
        hours = Decimal(int((end_time - start_time).total_seconds() // 60)) / Decimal("60")
        return (hourly_rate * hours).quantize(Decimal("0.01"))

    def search_available_spaces(self, context):
        space = context["space"]
        start_time = timezone.now().replace(second=0, microsecond=0) + timedelta(days=30)
        end_time = start_time + timedelta(hours=2)
        blocked_space_ids = Reservation.objects.filter(
            status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED],
            start_time__lt=end_time,
            end_time__gt=start_time,
        ).values("space_id")

        return list(
            ParkingSpace.objects.select_related("lot", "space_type")
            .filter(
                lot__is_active=True,
                lot__district__icontains=space.lot.district,
                space_type=space.space_type,
                supports_ev=space.supports_ev,
                status=ParkingSpace.Status.AVAILABLE,
            )
            .exclude(pk__in=blocked_space_ids)
            .order_by("lot__name", "space_code")[:50]
        )

    def search_user_history(self, driver):
        return list(
            Reservation.objects.select_related("vehicle", "space__lot", "payment")
            .filter(user=driver)
            .order_by("-start_time")[:100]
        )

    def search_admin_stats(self):
        lot_stats = list(
            ParkingLot.objects.annotate(
                total_space_count=Count("spaces", distinct=True),
                active_reservation_count=Count(
                    "spaces__reservations",
                    filter=Q(spaces__reservations__status__in=[
                        Reservation.Status.PENDING,
                        Reservation.Status.CONFIRMED,
                    ]),
                    distinct=True,
                ),
            )
            .order_by("-active_reservation_count")[:20]
        )
        revenue = Payment.objects.filter(status=Payment.Status.PAID).aggregate(total=Sum("amount"))
        return lot_stats, revenue

    def delete_reservation(self, reservation):
        with transaction.atomic():
            return Reservation.objects.filter(pk=reservation.pk).delete()

    def delete_vehicle(self, vehicle):
        with transaction.atomic():
            return Vehicle.objects.filter(pk=vehicle.pk, plate_no__startswith=BENCH_PREFIX).delete()

    def cleanup(self, reservation_ids, vehicle_ids):
        if reservation_ids:
            Reservation.objects.filter(id__in=reservation_ids).delete()
        if vehicle_ids:
            Vehicle.objects.filter(id__in=vehicle_ids, plate_no__startswith=BENCH_PREFIX).delete()

    def print_results(self, results):
        self.stdout.write("")
        self.stdout.write("Operation                 | Time seconds | Pass/Fail | Threshold")
        self.stdout.write("--------------------------|--------------|-----------|----------")
        for operation, timings in results.items():
            average = sum(item[0] for item in timings) / len(timings)
            threshold = timings[0][1]
            status = "PASS" if average <= threshold else "FAIL"
            self.stdout.write(f"{operation:<25} | {average:>12.4f} | {status:<9} | {threshold:.1f}s")
