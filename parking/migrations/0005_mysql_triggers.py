from django.db import migrations


TRIGGER_SQL = [
    "DROP TRIGGER IF EXISTS trg_reservation_bi_validate_time",
    """
    CREATE TRIGGER trg_reservation_bi_validate_time
    BEFORE INSERT ON parking_reservation
    FOR EACH ROW
    BEGIN
        IF NEW.end_time <= NEW.start_time THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Reservation end_time must be after start_time';
        END IF;
    END
    """,
    "DROP TRIGGER IF EXISTS trg_reservation_bu_validate_time",
    """
    CREATE TRIGGER trg_reservation_bu_validate_time
    BEFORE UPDATE ON parking_reservation
    FOR EACH ROW
    BEGIN
        IF NEW.end_time <= NEW.start_time THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Reservation end_time must be after start_time';
        END IF;

        IF NEW.status = 'cancelled' AND OLD.status <> 'cancelled' THEN
            SET NEW.deposit_status = 'refunded';
        END IF;

        IF NEW.status = 'completed' AND OLD.status <> 'completed' THEN
            IF NEW.overtime_detected THEN
                SET NEW.deposit_status = 'forfeited';
            ELSE
                SET NEW.deposit_status = 'refunded';
            END IF;
        END IF;
    END
    """,
    "DROP TRIGGER IF EXISTS trg_payment_ai_confirm_reservation",
    """
    CREATE TRIGGER trg_payment_ai_confirm_reservation
    AFTER INSERT ON parking_payment
    FOR EACH ROW
    BEGIN
        IF NEW.status = 'paid' THEN
            UPDATE parking_reservation
            SET status = 'confirmed',
                deposit_status = CASE
                    WHEN deposit_status = 'none' THEN 'held'
                    ELSE deposit_status
                END,
                updated_at = CURRENT_TIMESTAMP(6)
            WHERE id = NEW.reservation_id
              AND status = 'pending';
        END IF;
    END
    """,
    "DROP TRIGGER IF EXISTS trg_payment_au_confirm_reservation",
    """
    CREATE TRIGGER trg_payment_au_confirm_reservation
    AFTER UPDATE ON parking_payment
    FOR EACH ROW
    BEGIN
        IF NEW.status = 'paid' AND OLD.status <> 'paid' THEN
            UPDATE parking_reservation
            SET status = 'confirmed',
                deposit_status = CASE
                    WHEN deposit_status = 'none' THEN 'held'
                    ELSE deposit_status
                END,
                updated_at = CURRENT_TIMESTAMP(6)
            WHERE id = NEW.reservation_id
              AND status = 'pending';
        END IF;
    END
    """,
    "DROP TRIGGER IF EXISTS trg_reservation_au_space_status",
    """
    CREATE TRIGGER trg_reservation_au_space_status
    AFTER UPDATE ON parking_reservation
    FOR EACH ROW
    BEGIN
        IF NEW.status = 'cancelled' AND OLD.status <> 'cancelled' THEN
            UPDATE parking_payment
            SET status = 'refunded'
            WHERE reservation_id = NEW.id
              AND status = 'paid';

            UPDATE parking_parkingspace
            SET status = 'available'
            WHERE id = NEW.space_id
              AND status = 'reserved';
        END IF;

        IF NEW.status = 'confirmed' AND OLD.status <> 'confirmed' THEN
            UPDATE parking_parkingspace
            SET status = 'reserved'
            WHERE id = NEW.space_id
              AND status = 'available';
        END IF;

        IF NEW.status = 'completed' AND OLD.status <> 'completed' THEN
            UPDATE parking_parkingspace
            SET status = 'available'
            WHERE id = NEW.space_id
              AND status IN ('reserved', 'occupied');
        END IF;
    END
    """,
    "DROP TRIGGER IF EXISTS trg_maintenance_ai_mark_space",
    """
    CREATE TRIGGER trg_maintenance_ai_mark_space
    AFTER INSERT ON parking_maintenancerecord
    FOR EACH ROW
    BEGIN
        UPDATE parking_parkingspace
        SET status = 'maintenance'
        WHERE id = NEW.space_id
          AND status <> 'disabled';
    END
    """,
]

TRIGGER_DROP_SQL = [
    "DROP TRIGGER IF EXISTS trg_maintenance_ai_mark_space",
    "DROP TRIGGER IF EXISTS trg_reservation_au_space_status",
    "DROP TRIGGER IF EXISTS trg_payment_au_confirm_reservation",
    "DROP TRIGGER IF EXISTS trg_payment_ai_confirm_reservation",
    "DROP TRIGGER IF EXISTS trg_reservation_bu_validate_time",
    "DROP TRIGGER IF EXISTS trg_reservation_bi_validate_time",
]


class Migration(migrations.Migration):

    dependencies = [
        ("parking", "0004_database_indexes"),
    ]

    operations = [
        migrations.RunSQL(sql=TRIGGER_SQL, reverse_sql=TRIGGER_DROP_SQL),
    ]
