import random
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from parking.models import (
    MaintenanceRecord,
    ParkingLot,
    ParkingSpace,
    ParkingUsageLog,
    Payment,
    PricingRule,
    Reservation,
    SpaceType,
    UserProfile,
    Vehicle,
    ViolationRecord,
)


FULL_DEFAULTS = {
    "users": 6000,
    "lots": 200,
    "spaces": 20000,
    "vehicles": 10000,
    "reservations": 80000,
    "payments": 60000,
    "usage_logs": 60000,
    "maintenance": 200,
    "violations": 6000,
}

SMALL_DEFAULTS = {
    "users": 20,
    "lots": 5,
    "spaces": 100,
    "vehicles": 20,
    "reservations": 200,
    "payments": 120,
    "usage_logs": 120,
    "maintenance": 1,
    "violations": 10,
}

LARGE_DEFAULTS = {
    "users": 100,
    "lots": 20,
    "spaces": 500,
    "vehicles": 100,
    "reservations": 1000,
    "payments": 600,
    "usage_logs": 600,
    "maintenance": 5,
    "violations": 60,
}

SPACE_TYPE_DATA = [
    ("Standard", "General purpose parking spaces."),
    ("Compact", "Smaller spaces for compact vehicles."),
    ("EV", "Parking spaces with electric vehicle charging support."),
    ("Accessible", "Accessible spaces close to exits and lifts."),
]

DISTRICTS = ["Tianhe", "Yuexiu", "Haizhu", "Panyu", "Baiyun", "Liwan", "Huangpu", "Nansha"]

REAL_LOCATION_LOTS = [
    ("Tianhe Sports Center Car Park", "Tianhe", "299 Tianhe Road, Tianhe District"),
    ("Zhujiang New Town Central Parking", "Tianhe", "Huacheng Avenue, Zhujiang New Town"),
    ("Haizhu Riverside Parking Garage", "Haizhu", "Binjiang East Road, Haizhu District"),
    ("Baiyun Airport T2 Parking", "Baiyun", "Guangzhou Baiyun International Airport Terminal 2"),
    ("Panyu Chimelong Visitor Parking", "Panyu", "Chimelong Tourist Resort, Panyu District"),
    ("Yuexiu Park West Gate Parking", "Yuexiu", "Jiefang North Road, Yuexiu District"),
    ("Liwan Lake Park Parking Garage", "Liwan", "Longjin West Road, Liwan District"),
    ("Huangpu Science City Parking", "Huangpu", "Kexue Avenue, Huangpu District"),
    ("Nansha Ferry Terminal Parking", "Nansha", "Gangqian Avenue, Nansha District"),
    ("Guangzhou South Railway Station Parking", "Panyu", "Shibi Street, Panyu District"),
    ("Guangzhou East Railway Station Parking", "Tianhe", "Linhe Middle Road, Tianhe District"),
    ("Taikoo Hui Underground Parking", "Tianhe", "383 Tianhe Road, Tianhe District"),
    ("Beijing Road Pedestrian Street Parking", "Yuexiu", "Beijing Road, Yuexiu District"),
    ("Canton Tower Visitor Parking", "Haizhu", "Yuejiang West Road, Haizhu District"),
    ("Pazhou Exhibition Center Parking", "Haizhu", "Xingang East Road, Haizhu District"),
    ("Baiyun Mountain South Gate Parking", "Baiyun", "Guangyuan Middle Road, Baiyun District"),
    ("Guangzhou Library Parking", "Tianhe", "Zhujiang East Road, Tianhe District"),
    ("Guangdong Museum Parking", "Tianhe", "Zhujiang East Road, Tianhe District"),
    ("Huacheng Square Underground Parking", "Tianhe", "Huacheng Avenue, Tianhe District"),
    ("Guangzhou Opera House Parking", "Tianhe", "Zhujiang West Road, Tianhe District"),
]

BRANDS = ["BYD", "Toyota", "Honda", "Tesla", "Nissan", "Volkswagen", "BMW", "Aion", "XPeng", "Geely"]
COLORS = ["White", "Black", "Blue", "Silver", "Red", "Gray", "Green"]
ACTIVE_STATUSES = [Reservation.Status.PENDING, Reservation.Status.CONFIRMED]
ALL_RESERVATION_STATUSES = [
    Reservation.Status.PENDING,
    Reservation.Status.CONFIRMED,
    Reservation.Status.CANCELLED,
    Reservation.Status.COMPLETED,
    Reservation.Status.EXPIRED,
]


class Command(BaseCommand):
    help = "Seed SmartPark demo data. Use --full for a large DBMS dataset."

    def add_arguments(self, parser):
        parser.add_argument("--large", action="store_true", help="Generate a medium demo dataset.")
        parser.add_argument("--full", action="store_true", help="Generate the recommended large DBMS dataset.")
        parser.add_argument("--clear", action="store_true", help="Clear generated SmartPark seed data before seeding.")
        parser.add_argument("--batch-size", type=int, default=1000, help="bulk_create batch size.")
        for option in FULL_DEFAULTS:
            parser.add_argument(f"--{option.replace('_', '-')}", type=int, default=None)

    def handle(self, *args, **options):
        if options["batch_size"] < 1:
            raise CommandError("--batch-size must be greater than zero.")

        random.seed(3013)
        self.batch_size = options["batch_size"]
        sizes = self.resolve_sizes(options)

        self.stdout.write(self.style.WARNING("SmartPark seed command"))
        if options["clear"]:
            self.clear_generated_data()
        else:
            self.stdout.write("No --clear supplied; existing data will be preserved.")

        with transaction.atomic():
            space_types = self.create_space_types()
            if options["full"] or options["large"] or any(options[key] is not None for key in FULL_DEFAULTS):
                self.seed_bulk_dataset(sizes, space_types)
            else:
                self.seed_small_dataset(sizes, space_types)

        self.print_counts()

    def resolve_sizes(self, options):
        if options["full"]:
            sizes = FULL_DEFAULTS.copy()
        elif options["large"]:
            sizes = LARGE_DEFAULTS.copy()
        else:
            sizes = SMALL_DEFAULTS.copy()

        for key in sizes:
            value = options.get(key)
            if value is not None:
                if value < 0:
                    raise CommandError(f"--{key.replace('_', '-')} cannot be negative.")
                sizes[key] = value

        sizes["vehicles"] = max(sizes["vehicles"], 1 if sizes["users"] else 0)
        sizes["spaces"] = max(sizes["spaces"], 1 if sizes["lots"] else 0)
        sizes["payments"] = min(sizes["payments"], sizes["reservations"])
        sizes["usage_logs"] = min(sizes["usage_logs"], sizes["reservations"])
        sizes["violations"] = min(sizes["violations"], max(sizes["vehicles"], sizes["reservations"]))
        return sizes

    def progress(self, message):
        self.stdout.write(f"- {message}")

    def create_space_types(self):
        self.progress("Ensuring space types")
        for name, description in SPACE_TYPE_DATA:
            SpaceType.objects.update_or_create(name=name, defaults={"description": description})
        return list(SpaceType.objects.filter(name__in=[name for name, _ in SPACE_TYPE_DATA]).order_by("id"))

    def seed_small_dataset(self, sizes, space_types):
        self.progress("Creating small demo users")
        admin = self.upsert_user("13900000000", UserProfile.Role.ADMIN, is_staff=True, label="Admin Demo")
        drivers = [self.upsert_user("13800000001", UserProfile.Role.DRIVER, label="Driver Demo")]
        for index in range(2, sizes["users"]):
            drivers.append(self.upsert_user(f"1380000{index:04d}", UserProfile.Role.DRIVER, label=f"Driver {index:03d}"))

        self.progress("Creating small demo lots, spaces, and pricing")
        lots = self.create_small_lots(sizes["lots"])
        spaces = self.create_small_spaces(lots, space_types, sizes["spaces"])
        self.create_pricing_rules(lots, space_types)

        self.progress("Creating small demo vehicles")
        vehicles = self.create_small_vehicles(drivers, sizes["vehicles"])

        self.progress("Creating small demo reservations and related records")
        reservations = self.create_small_reservations(drivers, vehicles, spaces, sizes["reservations"])
        self.create_small_payments(reservations, sizes["payments"])
        self.create_small_usage_logs(reservations, sizes["usage_logs"])
        self.create_small_maintenance(admin, spaces, sizes["maintenance"])
        self.create_small_violations(vehicles, reservations, sizes["violations"])

        self.stdout.write("Demo driver login: 13800000001 / password123")
        self.stdout.write("Demo admin login: 13900000000 / password123")

    def upsert_user(self, username, role, is_staff=False, label=""):
        user, _ = User.objects.get_or_create(username=username, defaults={"email": f"{username}@example.com"})
        user.email = f"{username}@example.com"
        user.first_name = label
        user.is_staff = is_staff
        user.set_password("password123")
        user.save()
        UserProfile.objects.update_or_create(user=user, defaults={"role": role, "phone": username})
        return user

    def create_small_lots(self, count):
        lots = []
        for index in range(1, count + 1):
            base_name, district, address = REAL_LOCATION_LOTS[(index - 1) % len(REAL_LOCATION_LOTS)]
            name = self.location_lot_name(base_name, index, use_area_suffix=count > len(REAL_LOCATION_LOTS))
            lot, _ = ParkingLot.objects.update_or_create(
                name=name,
                defaults={
                    "district": district,
                    "address": address,
                    "is_active": True,
                },
            )
            lots.append(lot)
        return lots

    def create_small_spaces(self, lots, space_types, count):
        spaces = []
        if not lots:
            return spaces
        for index in range(count):
            lot = lots[index % len(lots)]
            space_type = space_types[index % len(space_types)]
            space, _ = ParkingSpace.objects.update_or_create(
                lot=lot,
                space_code=f"{(index // len(lots)) + 1:03d}",
                defaults={
                    "space_type": space_type,
                    "supports_ev": space_type.name == "EV" or random.random() < 0.2,
                    "status": ParkingSpace.Status.AVAILABLE,
                },
            )
            spaces.append(space)
        self.update_lot_space_counts(lots)
        return spaces

    def create_pricing_rules(self, lots, space_types):
        rates = ["6.00", "8.00", "10.00", "12.00", "15.00"]
        pricing_rules = []
        for lot in lots:
            for index, space_type in enumerate(space_types):
                pricing_rules.append(
                    PricingRule(
                        lot=lot,
                        space_type=space_type,
                        hourly_rate=Decimal(rates[(lot.pk + index) % len(rates)]),
                        is_active=True,
                    )
                )
        PricingRule.objects.bulk_create(pricing_rules, batch_size=self.batch_size, ignore_conflicts=True)

    def create_small_vehicles(self, drivers, count):
        vehicles = []
        if not drivers:
            return vehicles
        for index in range(1, count + 1):
            owner = drivers[(index - 1) % len(drivers)]
            vehicle, _ = Vehicle.objects.update_or_create(
                plate_no=f"SP{index:05d}",
                defaults={
                    "owner": owner,
                    "brand": BRANDS[index % len(BRANDS)],
                    "model": f"Model {random.randint(1, 9)}",
                    "color": COLORS[index % len(COLORS)],
                },
            )
            vehicles.append(vehicle)
        return vehicles

    def create_small_reservations(self, drivers, vehicles, spaces, count):
        reservations = []
        if not drivers or not vehicles or not spaces:
            return reservations
        now = timezone.now().replace(minute=0, second=0, microsecond=0)
        for index in range(count):
            vehicle = vehicles[index % len(vehicles)]
            space = spaces[index % len(spaces)]
            start_time = now + timedelta(days=random.randint(-30, 30), hours=random.randint(0, 20), minutes=random.choice([0, 30]))
            end_time = start_time + timedelta(minutes=random.choice([60, 90, 120, 180, 240]))
            status = ALL_RESERVATION_STATUSES[index % len(ALL_RESERVATION_STATUSES)]
            parking_fee, deposit_amount, total_amount = self.calculate_amounts(space, start_time, end_time)
            overtime = status == Reservation.Status.COMPLETED and index % 5 == 0
            reservation = Reservation.objects.create(
                user=vehicle.owner,
                vehicle=vehicle,
                space=space,
                start_time=start_time,
                end_time=end_time,
                status=status,
                parking_fee=parking_fee,
                deposit_amount=deposit_amount,
                deposit_status=self.deposit_status_for(status, overtime),
                overtime_detected=overtime,
                overtime_minutes=20 if overtime else 0,
                total_amount=total_amount,
            )
            reservations.append(reservation)
        return reservations

    def create_small_payments(self, reservations, count):
        for reservation in reservations[:count]:
            Payment.objects.update_or_create(
                reservation=reservation,
                defaults={
                    "amount": reservation.total_amount,
                    "status": Payment.Status.PAID if reservation.status in [Reservation.Status.CONFIRMED, Reservation.Status.COMPLETED] else Payment.Status.UNPAID,
                    "paid_at": timezone.now() if reservation.status in [Reservation.Status.CONFIRMED, Reservation.Status.COMPLETED] else None,
                },
            )

    def create_small_usage_logs(self, reservations, count):
        logs = []
        for reservation in reservations[:count]:
            logs.append(
                ParkingUsageLog(
                    space=reservation.space,
                    reservation=reservation,
                    check_in_time=reservation.start_time,
                    check_out_time=reservation.end_time if reservation.status == Reservation.Status.COMPLETED else None,
                )
            )
        ParkingUsageLog.objects.bulk_create(logs, batch_size=self.batch_size)

    def create_small_maintenance(self, admin, spaces, count):
        records = []
        now = timezone.now()
        for index, space in enumerate(spaces[:count]):
            start_time = now - timedelta(days=index % 60)
            records.append(
                MaintenanceRecord(
                    space=space,
                    description=f"Routine inspection #{index + 1}",
                    start_time=start_time,
                    end_time=start_time + timedelta(hours=2),
                    created_by=admin,
                )
            )
        MaintenanceRecord.objects.bulk_create(records, batch_size=self.batch_size)

    def create_small_violations(self, vehicles, reservations, count):
        records = []
        for index in range(min(count, len(vehicles))):
            records.append(
                ViolationRecord(
                    reservation=reservations[index % len(reservations)] if reservations else None,
                    vehicle=vehicles[index],
                    description=random.choice(["Overtime parking", "Wrong space", "Unpaid parking"]),
                    fine_amount=Decimal(random.choice(["20.00", "50.00", "100.00"])),
                    is_resolved=index % 3 == 0,
                )
            )
        ViolationRecord.objects.bulk_create(records, batch_size=self.batch_size)

    def seed_bulk_dataset(self, sizes, space_types):
        self.progress(f"Generating bulk users: {sizes['users']}")
        admin_id, driver_ids = self.bulk_users(sizes["users"])
        self.progress(f"Generating parking lots: {sizes['lots']}")
        lot_ids = self.bulk_lots(sizes["lots"])
        self.progress(f"Generating parking spaces: {sizes['spaces']}")
        space_rows = self.bulk_spaces(lot_ids, space_types, sizes["spaces"])
        self.progress("Generating pricing rules")
        self.create_pricing_rules(list(ParkingLot.objects.filter(id__in=lot_ids)), space_types)
        pricing = self.pricing_lookup()
        self.progress(f"Generating vehicles: {sizes['vehicles']}")
        vehicle_rows = self.bulk_vehicles(driver_ids, sizes["vehicles"])
        self.progress(f"Generating reservations: {sizes['reservations']}")
        reservation_rows = self.bulk_reservations(vehicle_rows, space_rows, pricing, sizes["reservations"])
        self.progress(f"Generating payments: {sizes['payments']}")
        self.bulk_payments(reservation_rows, sizes["payments"])
        self.progress(f"Generating usage logs: {sizes['usage_logs']}")
        self.bulk_usage_logs(reservation_rows, sizes["usage_logs"])
        self.progress(f"Generating maintenance records: {sizes['maintenance']}")
        self.bulk_maintenance(admin_id, space_rows, sizes["maintenance"])
        self.progress(f"Generating violation records: {sizes['violations']}")
        self.bulk_violations(vehicle_rows, reservation_rows, sizes["violations"])
        self.stdout.write("Bulk seed users use password: password123")

    def bulk_users(self, count):
        password = make_password("password123")
        admin_username = "seed_admin_000001"
        User.objects.bulk_create(
            [
                User(
                    username=admin_username,
                    email="seed_admin_000001@example.com",
                    first_name="Seed Admin",
                    is_staff=True,
                    password=password,
                )
            ],
            batch_size=self.batch_size,
            ignore_conflicts=True,
        )
        admin = User.objects.get(username=admin_username)
        UserProfile.objects.update_or_create(
            user=admin,
            defaults={"role": UserProfile.Role.ADMIN, "phone": "13990000000"},
        )

        users = [
            User(
                username=f"seed_driver_{index:06d}",
                email=f"seed_driver_{index:06d}@example.com",
                first_name=f"Driver {index:06d}",
                password=password,
            )
            for index in range(1, count + 1)
        ]
        User.objects.bulk_create(users, batch_size=self.batch_size, ignore_conflicts=True)

        driver_rows = list(
            User.objects.filter(username__startswith="seed_driver_")
            .order_by("id")
            .values_list("id", "username")[:count]
        )
        existing_profile_user_ids = set(
            UserProfile.objects.filter(user_id__in=[row[0] for row in driver_rows]).values_list("user_id", flat=True)
        )
        profiles = [
            UserProfile(user_id=user_id, role=UserProfile.Role.DRIVER, phone=f"1389{index:07d}")
            for index, (user_id, _username) in enumerate(driver_rows, start=1)
            if user_id not in existing_profile_user_ids
        ]
        UserProfile.objects.bulk_create(profiles, batch_size=self.batch_size, ignore_conflicts=True)
        return admin.id, [user_id for user_id, _username in driver_rows]

    def bulk_lots(self, count):
        lots = []
        generated_names = []
        for index in range(1, count + 1):
            base_name, district, address = REAL_LOCATION_LOTS[(index - 1) % len(REAL_LOCATION_LOTS)]
            name = self.location_lot_name(base_name, index, use_area_suffix=True)
            generated_names.append(name)
            lots.append(
                ParkingLot(
                    name=name,
                    district=district,
                    address=address,
                    total_spaces=0,
                    is_active=index % 50 != 0,
                )
            )
        ParkingLot.objects.bulk_create(lots, batch_size=self.batch_size, ignore_conflicts=True)
        return list(
            ParkingLot.objects.filter(name__in=generated_names)
            .order_by("id")
            .values_list("id", flat=True)[:count]
        )

    def location_lot_name(self, base_name, index, use_area_suffix):
        if not use_area_suffix:
            return base_name
        cycle = (index - 1) // len(REAL_LOCATION_LOTS)
        area_letter = chr(65 + (cycle % 26))
        area_number = (cycle // 26) + 1
        return f"{base_name} Area {area_letter}{area_number}"

    def bulk_spaces(self, lot_ids, space_types, count):
        if not lot_ids:
            return []
        # Most unavailable spaces are occupied or reserved; maintenance and disabled spaces remain rare.
        spaces = []
        type_ids = [space_type.id for space_type in space_types]
        lot_space_counts = defaultdict(int)
        for index in range(count):
            lot_id = lot_ids[index % len(lot_ids)]
            lot_space_counts[lot_id] += 1
            type_id = type_ids[index % len(type_ids)]
            spaces.append(
                ParkingSpace(
                    lot_id=lot_id,
                    space_type_id=type_id,
                    space_code=f"{lot_space_counts[lot_id]:04d}",
                    supports_ev=space_types[index % len(type_ids)].name == "EV" or index % 7 == 0,
                    status=self.generated_space_status(index),
                )
            )
            if len(spaces) >= self.batch_size:
                ParkingSpace.objects.bulk_create(spaces, batch_size=self.batch_size, ignore_conflicts=True)
                spaces = []
        if spaces:
            ParkingSpace.objects.bulk_create(spaces, batch_size=self.batch_size, ignore_conflicts=True)
        self.update_lot_space_counts(ParkingLot.objects.filter(id__in=lot_ids))
        return list(
            ParkingSpace.objects.filter(lot_id__in=lot_ids)
            .select_related("lot", "space_type")
            .order_by("id")
            .values("id", "lot_id", "space_type_id", "space_type__name", "lot__district")[:count]
        )

    def generated_space_status(self, index):
        position = index % 100
        if position < 80:
            return ParkingSpace.Status.AVAILABLE
        if position < 90:
            return ParkingSpace.Status.RESERVED
        if position < 98:
            return ParkingSpace.Status.OCCUPIED
        if position == 98:
            return ParkingSpace.Status.DISABLED
        return ParkingSpace.Status.MAINTENANCE

    def bulk_vehicles(self, driver_ids, count):
        if not driver_ids:
            return []
        vehicles = []
        for index in range(1, count + 1):
            vehicles.append(
                Vehicle(
                    owner_id=driver_ids[(index - 1) % len(driver_ids)],
                    plate_no=f"SPF{index:07d}",
                    brand=BRANDS[index % len(BRANDS)],
                    model=f"Series {index % 30}",
                    color=COLORS[index % len(COLORS)],
                )
            )
            if len(vehicles) >= self.batch_size:
                Vehicle.objects.bulk_create(vehicles, batch_size=self.batch_size, ignore_conflicts=True)
                vehicles = []
        if vehicles:
            Vehicle.objects.bulk_create(vehicles, batch_size=self.batch_size, ignore_conflicts=True)
        return list(
            Vehicle.objects.filter(plate_no__startswith="SPF")
            .order_by("id")
            .values("id", "owner_id")[:count]
        )

    def bulk_reservations(self, vehicle_rows, space_rows, pricing, count):
        if not vehicle_rows or not space_rows:
            return []
        now = timezone.now().replace(minute=0, second=0, microsecond=0)
        reservations = []
        for index in range(count):
            vehicle = vehicle_rows[index % len(vehicle_rows)]
            space = space_rows[(index * 17) % len(space_rows)]
            start_time = now + timedelta(days=(index % 180) - 90, hours=index % 21, minutes=30 if index % 2 else 0)
            end_time = start_time + timedelta(minutes=[60, 90, 120, 180, 240][index % 5])
            status = ALL_RESERVATION_STATUSES[index % len(ALL_RESERVATION_STATUSES)]
            parking_fee, deposit_amount, total_amount = self.calculate_amounts_from_row(space, pricing, start_time, end_time)
            overtime = status == Reservation.Status.COMPLETED and index % 6 == 0
            reservations.append(
                Reservation(
                    user_id=vehicle["owner_id"],
                    vehicle_id=vehicle["id"],
                    space_id=space["id"],
                    start_time=start_time,
                    end_time=end_time,
                    status=status,
                    parking_fee=parking_fee,
                    deposit_amount=deposit_amount,
                    deposit_status=self.deposit_status_for(status, overtime),
                    overtime_detected=overtime,
                    overtime_minutes=15 + (index % 4) * 10 if overtime else 0,
                    total_amount=total_amount,
                )
            )
            if len(reservations) >= self.batch_size:
                Reservation.objects.bulk_create(reservations, batch_size=self.batch_size)
                reservations = []
        if reservations:
            Reservation.objects.bulk_create(reservations, batch_size=self.batch_size)

        return list(
            Reservation.objects.filter(vehicle_id__in=[vehicle["id"] for vehicle in vehicle_rows])
            .order_by("-id")
            .values("id", "space_id", "vehicle_id", "start_time", "end_time", "total_amount", "status")[:count]
        )

    def bulk_payments(self, reservation_rows, count):
        payments = []
        for index, reservation in enumerate(reservation_rows[:count], start=1):
            paid = reservation["status"] in [Reservation.Status.CONFIRMED, Reservation.Status.COMPLETED]
            payments.append(
                Payment(
                    reservation_id=reservation["id"],
                    amount=reservation["total_amount"] or Decimal("1.00"),
                    status=Payment.Status.PAID if paid else Payment.Status.UNPAID,
                    paid_at=timezone.now() if paid else None,
                )
            )
            if len(payments) >= self.batch_size:
                Payment.objects.bulk_create(payments, batch_size=self.batch_size, ignore_conflicts=True)
                payments = []
        if payments:
            Payment.objects.bulk_create(payments, batch_size=self.batch_size, ignore_conflicts=True)

    def bulk_usage_logs(self, reservation_rows, count):
        logs = []
        for reservation in reservation_rows[:count]:
            completed = reservation["status"] == Reservation.Status.COMPLETED
            logs.append(
                ParkingUsageLog(
                    space_id=reservation["space_id"],
                    reservation_id=reservation["id"],
                    check_in_time=reservation["start_time"],
                    check_out_time=reservation["end_time"] if completed else None,
                )
            )
            if len(logs) >= self.batch_size:
                ParkingUsageLog.objects.bulk_create(logs, batch_size=self.batch_size)
                logs = []
        if logs:
            ParkingUsageLog.objects.bulk_create(logs, batch_size=self.batch_size)

    def bulk_maintenance(self, admin_id, space_rows, count):
        if not space_rows:
            return
        now = timezone.now()
        records = []
        for index in range(count):
            space = space_rows[(index * 13) % len(space_rows)]
            start_time = now - timedelta(days=index % 365, hours=index % 8)
            records.append(
                MaintenanceRecord(
                    space_id=space["id"],
                    description=random.choice(["Routine inspection", "Sensor repair", "Line repainting", "Charger service"]),
                    start_time=start_time,
                    end_time=start_time + timedelta(hours=1 + index % 5),
                    created_by_id=admin_id,
                )
            )
            if len(records) >= self.batch_size:
                MaintenanceRecord.objects.bulk_create(records, batch_size=self.batch_size)
                records = []
        if records:
            MaintenanceRecord.objects.bulk_create(records, batch_size=self.batch_size)

    def bulk_violations(self, vehicle_rows, reservation_rows, count):
        if not vehicle_rows:
            return
        records = []
        for index in range(count):
            reservation = reservation_rows[index % len(reservation_rows)] if reservation_rows and index % 4 != 0 else None
            vehicle = vehicle_rows[index % len(vehicle_rows)]
            records.append(
                ViolationRecord(
                    reservation_id=reservation["id"] if reservation else None,
                    vehicle_id=vehicle["id"],
                    description=random.choice(["Overtime parking", "Wrong space", "Unpaid parking", "Blocked access lane"]),
                    fine_amount=Decimal(["20.00", "50.00", "80.00", "100.00", "150.00"][index % 5]),
                    is_resolved=index % 3 == 0,
                )
            )
            if len(records) >= self.batch_size:
                ViolationRecord.objects.bulk_create(records, batch_size=self.batch_size)
                records = []
        if records:
            ViolationRecord.objects.bulk_create(records, batch_size=self.batch_size)

    def pricing_lookup(self):
        return {
            (row["lot_id"], row["space_type_id"]): row["hourly_rate"]
            for row in PricingRule.objects.filter(is_active=True).values("lot_id", "space_type_id", "hourly_rate")
        }

    def calculate_amounts(self, space, start_time, end_time):
        rule = PricingRule.objects.filter(lot=space.lot, space_type=space.space_type, is_active=True).first()
        hourly_rate = rule.hourly_rate if rule else Decimal("8.00")
        minutes = Decimal(int((end_time - start_time).total_seconds() // 60))
        parking_fee = (hourly_rate * (minutes / Decimal("60"))).quantize(Decimal("0.01"))
        deposit_amount = self.get_deposit_amount(space.space_type.name, space.lot.district)
        return parking_fee, deposit_amount, parking_fee + deposit_amount

    def calculate_amounts_from_row(self, space, pricing, start_time, end_time):
        hourly_rate = pricing.get((space["lot_id"], space["space_type_id"]), Decimal("8.00"))
        minutes = Decimal(int((end_time - start_time).total_seconds() // 60))
        parking_fee = (hourly_rate * (minutes / Decimal("60"))).quantize(Decimal("0.01"))
        deposit_amount = self.get_deposit_amount(space["space_type__name"], space["lot__district"])
        return parking_fee, deposit_amount, parking_fee + deposit_amount

    def get_deposit_amount(self, space_type_name, district):
        base = {
            "compact": Decimal("150.00"),
            "standard": Decimal("200.00"),
            "ev": Decimal("260.00"),
            "accessible": Decimal("160.00"),
        }.get((space_type_name or "").lower(), Decimal("200.00"))
        adjustment = {
            "tianhe": Decimal("80.00"),
            "yuexiu": Decimal("60.00"),
            "haizhu": Decimal("50.00"),
            "panyu": Decimal("40.00"),
            "baiyun": Decimal("30.00"),
        }.get((district or "").lower(), Decimal("30.00"))
        return base + adjustment

    def deposit_status_for(self, status, overtime):
        if status == Reservation.Status.COMPLETED:
            return Reservation.DepositStatus.FORFEITED if overtime else Reservation.DepositStatus.REFUNDED
        if status == Reservation.Status.CANCELLED:
            return Reservation.DepositStatus.REFUNDED
        if status in ACTIVE_STATUSES:
            return Reservation.DepositStatus.HELD
        return Reservation.DepositStatus.NONE

    def update_lot_space_counts(self, lots):
        lot_ids = [lot.id for lot in lots]
        counts = {
            row["lot_id"]: row["count"]
            for row in ParkingSpace.objects.filter(lot_id__in=lot_ids).values("lot_id").annotate(count=Count("id"))
        }
        for lot in lots:
            ParkingLot.objects.filter(pk=lot.id).update(total_spaces=counts.get(lot.id, 0))

    def clear_generated_data(self):
        self.stdout.write(self.style.WARNING("Clearing generated seed data; superusers are protected."))
        seed_users = User.objects.filter(username__startswith="seed_").filter(is_superuser=False)
        demo_users = User.objects.filter(username__in=["13900000000", "13800000001"]).filter(is_superuser=False)
        generated_users = seed_users | demo_users
        generated_lots = self.generated_lot_queryset()
        generated_vehicles = Vehicle.objects.filter(plate_no__startswith="SPF") | Vehicle.objects.filter(plate_no__startswith="SP")

        Reservation.objects.filter(user__in=generated_users).delete()
        Reservation.objects.filter(space__lot__in=generated_lots).delete()
        ViolationRecord.objects.filter(vehicle__in=generated_vehicles).delete()
        ParkingUsageLog.objects.filter(space__lot__in=generated_lots).delete()
        MaintenanceRecord.objects.filter(space__lot__in=generated_lots).delete()
        Vehicle.objects.filter(owner__in=generated_users).delete()
        generated_vehicles.delete()
        UserProfile.objects.filter(user__in=generated_users).delete()
        generated_users.delete()
        ParkingSpace.objects.filter(lot__in=generated_lots).delete()
        PricingRule.objects.filter(lot__in=generated_lots).delete()
        generated_lots.delete()

    def generated_lot_queryset(self):
        base_names = [name for name, _district, _address in REAL_LOCATION_LOTS]
        query = Q(name__startswith="Seed Lot ") | Q(name__startswith="SmartPark Lot ") | Q(name__in=base_names)
        for base_name in base_names:
            query |= Q(name__startswith=f"{base_name} Area ")
            query |= Q(name__startswith=f"{base_name} Zone ")
        return ParkingLot.objects.filter(query)

    def print_counts(self):
        counts = {
            "users": User.objects.count(),
            "profiles": UserProfile.objects.count(),
            "vehicles": Vehicle.objects.count(),
            "parking_lots": ParkingLot.objects.count(),
            "space_types": SpaceType.objects.count(),
            "parking_spaces": ParkingSpace.objects.count(),
            "pricing_rules": PricingRule.objects.count(),
            "reservations": Reservation.objects.count(),
            "payments": Payment.objects.count(),
            "usage_logs": ParkingUsageLog.objects.count(),
            "maintenance_records": MaintenanceRecord.objects.count(),
            "violation_records": ViolationRecord.objects.count(),
        }
        self.stdout.write(self.style.SUCCESS("Current business table counts:"))
        for name, count in counts.items():
            self.stdout.write(f"  {name}: {count}")
