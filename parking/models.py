from decimal import Decimal

from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    class Role(models.TextChoices):
        DRIVER = "driver", "Driver"
        ADMIN = "admin", "Admin"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.DRIVER)
    phone = models.CharField(max_length=30, blank=True)

    def __str__(self):
        return f"{self.user.username} ({self.role})"


class Vehicle(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vehicles")
    plate_no = models.CharField(max_length=20, unique=True)
    brand = models.CharField(max_length=50, blank=True)
    model = models.CharField(max_length=50, blank=True)
    color = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.plate_no


class ParkingLot(models.Model):
    name = models.CharField(max_length=100)
    district = models.CharField(max_length=100, blank=True)
    address = models.CharField(max_length=255)
    total_spaces = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class SpaceType(models.Model):
    name = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


class ParkingSpace(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        OCCUPIED = "occupied", "Occupied"
        MAINTENANCE = "maintenance", "Maintenance"
        DISABLED = "disabled", "Disabled"

    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name="spaces")
    space_type = models.ForeignKey(SpaceType, on_delete=models.PROTECT, related_name="spaces")
    space_code = models.CharField(max_length=30)
    supports_ev = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.AVAILABLE)

    class Meta:
        indexes = [
            models.Index(fields=["lot", "status"], name="idx_space_lot_status"),
            models.Index(fields=["space_type", "status"], name="idx_space_type_status"),
            models.Index(fields=["supports_ev", "status"], name="idx_space_ev_status"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["lot", "space_code"], name="unique_lot_space_code"),
        ]

    def __str__(self):
        return f"{self.lot.name} - {self.space_code}"


class PricingRule(models.Model):
    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name="pricing_rules")
    space_type = models.ForeignKey(SpaceType, on_delete=models.CASCADE, related_name="pricing_rules")
    hourly_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["lot", "space_type"], name="unique_lot_space_type_price"),
        ]

    def __str__(self):
        return f"{self.lot.name} {self.space_type.name} {self.hourly_rate}/hr"


class Reservation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"
        EXPIRED = "expired", "Expired"

    class DepositStatus(models.TextChoices):
        HELD = "held", "Held"
        REFUNDED = "refunded", "Fully refunded"
        FORFEITED = "forfeited", "Forfeited"
        NONE = "none", "Not applicable"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reservations")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="reservations")
    space = models.ForeignKey(ParkingSpace, on_delete=models.PROTECT, related_name="reservations")
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    parking_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    deposit_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    deposit_status = models.CharField(max_length=20, choices=DepositStatus.choices, default=DepositStatus.HELD)
    overtime_detected = models.BooleanField(default=False)
    overtime_minutes = models.PositiveIntegerField(default=0)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["space", "status", "start_time", "end_time"], name="idx_res_conflict"),
            models.Index(fields=["user", "created_at"], name="idx_user_res_history"),
            models.Index(fields=["status", "end_time"], name="idx_res_status_end"),
            models.Index(fields=["user", "start_time"], name="idx_res_user_start"),
            models.Index(fields=["vehicle", "start_time"], name="idx_res_vehicle_start"),
            models.Index(fields=["space", "start_time", "end_time"], name="idx_res_space_window"),
            models.Index(fields=["status", "start_time"], name="idx_res_status_start"),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.space} ({self.status})"


class Payment(models.Model):
    class Status(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    reservation = models.OneToOneField(Reservation, on_delete=models.CASCADE, related_name="payment")
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNPAID)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "created_at"], name="idx_pay_status_created"),
        ]

    def __str__(self):
        return f"{self.reservation_id} - {self.status}"


class MaintenanceRecord(models.Model):
    space = models.ForeignKey(ParkingSpace, on_delete=models.CASCADE, related_name="maintenance_records")
    description = models.TextField()
    start_time = models.DateTimeField()
    end_time = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="maintenance_records")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["space", "start_time"], name="idx_maint_space_start"),
        ]

    def __str__(self):
        return f"Maintenance {self.space}"


class ViolationRecord(models.Model):
    reservation = models.ForeignKey(Reservation, on_delete=models.SET_NULL, null=True, blank=True, related_name="violations")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="violations")
    description = models.TextField()
    fine_amount = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))
    is_resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["vehicle", "created_at"], name="idx_viol_vehicle_created"),
            models.Index(fields=["is_resolved"], name="idx_viol_resolved"),
        ]

    def __str__(self):
        return f"Violation {self.vehicle.plate_no}"


class ParkingUsageLog(models.Model):
    space = models.ForeignKey(ParkingSpace, on_delete=models.PROTECT, related_name="usage_logs")
    reservation = models.ForeignKey(Reservation, on_delete=models.SET_NULL, null=True, blank=True, related_name="usage_logs")
    check_in_time = models.DateTimeField()
    check_out_time = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["space", "check_in_time"], name="idx_usage_space_checkin"),
        ]

    def __str__(self):
        return f"Usage {self.space}"
