from decimal import Decimal

from django.db import migrations, models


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


def hydrate_existing_reservations(apps, schema_editor):
    Reservation = apps.get_model("parking", "Reservation")
    PricingRule = apps.get_model("parking", "PricingRule")
    Payment = apps.get_model("parking", "Payment")

    for index, reservation in enumerate(Reservation.objects.select_related("space__lot", "space__space_type").all().order_by("id")):
        space = reservation.space
        type_key = space.space_type.name.lower()
        district_key = (space.lot.district or "").lower()
        deposit = BASE_DEPOSITS.get(type_key, Decimal("200.00")) + DISTRICT_DEPOSIT_ADJUSTMENTS.get(district_key, Decimal("30.00"))
        rule = PricingRule.objects.filter(lot=space.lot, space_type=space.space_type, is_active=True).first()
        hourly_rate = rule.hourly_rate if rule else Decimal("0.00")
        minutes = Decimal(int((reservation.end_time - reservation.start_time).total_seconds() // 60))
        parking_fee = (hourly_rate * (minutes / Decimal("60"))).quantize(Decimal("0.01"))
        reservation.parking_fee = parking_fee
        reservation.deposit_amount = deposit
        reservation.total_amount = parking_fee + deposit
        if reservation.status == "completed":
            if index % 5 == 0:
                reservation.overtime_detected = True
                reservation.overtime_minutes = 20
                reservation.deposit_status = "forfeited"
            else:
                reservation.overtime_detected = False
                reservation.overtime_minutes = 0
                reservation.deposit_status = "refunded"
        elif reservation.status == "cancelled":
            reservation.deposit_status = "refunded"
            payment = Payment.objects.filter(reservation=reservation, status="paid").first()
            if payment:
                payment.status = "refunded"
                payment.save(update_fields=["status"])
        elif reservation.status in ["pending", "confirmed"]:
            reservation.deposit_status = "held"
        else:
            reservation.deposit_status = "none"
        reservation.save(
            update_fields=[
                "parking_fee",
                "deposit_amount",
                "total_amount",
                "deposit_status",
                "overtime_detected",
                "overtime_minutes",
            ]
        )
        payment = Payment.objects.filter(reservation=reservation).first()
        if payment and payment.status in ["paid", "unpaid"]:
            payment.amount = reservation.total_amount
            payment.save(update_fields=["amount"])


class Migration(migrations.Migration):

    dependencies = [
        ("parking", "0002_parkinglot_district_parkingspace_supports_ev"),
    ]

    operations = [
        migrations.AddField(
            model_name="reservation",
            name="parking_fee",
            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=10),
        ),
        migrations.AddField(
            model_name="reservation",
            name="deposit_amount",
            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=10),
        ),
        migrations.AddField(
            model_name="reservation",
            name="deposit_status",
            field=models.CharField(
                choices=[
                    ("held", "Held"),
                    ("refunded", "Fully refunded"),
                    ("forfeited", "Forfeited"),
                    ("none", "Not applicable"),
                ],
                default="held",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="reservation",
            name="overtime_detected",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="reservation",
            name="overtime_minutes",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddIndex(
            model_name="reservation",
            index=models.Index(fields=["status", "end_time"], name="idx_res_status_end"),
        ),
        migrations.RunPython(hydrate_existing_reservations, migrations.RunPython.noop),
    ]
