-- Common SmartPark MySQL queries for DBMS report/demo.
-- Updated version:
-- 1) Uses 30-minute release buffer in reservation conflict checking.
-- 2) Locks the target parking space before inserting a reservation.

-- 1. Search available parking spaces for a requested time window.
SET @requested_start = '2026-06-01 09:00:00';
SET @requested_end = '2026-06-01 12:00:00';
SET @district = 'Tianhe';
SET @space_type_id = NULL;
SET @requires_ev = FALSE;

SELECT
    ps.id AS space_id,
    pl.name AS lot_name,
    pl.district,
    ps.space_code,
    st.name AS space_type,
    ps.supports_ev
FROM parking_parkingspace ps
JOIN parking_parkinglot pl ON pl.id = ps.lot_id
JOIN parking_spacetype st ON st.id = ps.space_type_id
WHERE pl.is_active = TRUE
  AND ps.status = 'available'
  AND (@district IS NULL OR pl.district LIKE CONCAT('%', @district, '%'))
  AND (@space_type_id IS NULL OR ps.space_type_id = @space_type_id)
  AND (@requires_ev = FALSE OR ps.supports_ev = TRUE)
  AND NOT EXISTS (
      SELECT 1
      FROM parking_reservation r
      WHERE r.space_id = ps.id
        AND r.status IN ('pending', 'confirmed')
        AND r.start_time < @requested_end
        AND DATE_ADD(r.end_time, INTERVAL 30 MINUTE) > @requested_start
  )
ORDER BY pl.name, ps.space_code
LIMIT 50;


-- 2. Create a reservation after checking for conflicts.
START TRANSACTION;

SET @user_id = 1;
SET @vehicle_id = 1;
SET @space_id = 1;
SET @start_time = '2026-06-01 09:00:00';
SET @end_time = '2026-06-01 12:00:00';

-- Lock the target parking space first.
-- This helps serialize reservation creation for the same space.
SELECT id
FROM parking_parkingspace
WHERE id = @space_id
  AND status = 'available'
FOR UPDATE;

-- Check whether there is any blocking reservation.
-- The 30-minute release buffer is applied after each existing reservation.
SELECT id AS blocking_reservation_id
FROM parking_reservation
WHERE space_id = @space_id
  AND status IN ('pending', 'confirmed')
  AND start_time < @end_time
  AND DATE_ADD(end_time, INTERVAL 30 MINUTE) > @start_time
FOR UPDATE;

-- Insert only when no conflicting reservation exists.
INSERT INTO parking_reservation (
    user_id,
    vehicle_id,
    space_id,
    start_time,
    end_time,
    status,
    parking_fee,
    deposit_amount,
    deposit_status,
    overtime_detected,
    overtime_minutes,
    total_amount,
    created_at,
    updated_at
)
SELECT
    @user_id,
    @vehicle_id,
    @space_id,
    @start_time,
    @end_time,
    'pending',
    24.00,
    200.00,
    'held',
    FALSE,
    0,
    224.00,
    CURRENT_TIMESTAMP(6),
    CURRENT_TIMESTAMP(6)
WHERE EXISTS (
    SELECT 1
    FROM parking_parkingspace ps
    JOIN parking_parkinglot pl ON pl.id = ps.lot_id
    WHERE ps.id = @space_id
      AND ps.status = 'available'
      AND pl.is_active = TRUE
)
AND NOT EXISTS (
    SELECT 1
    FROM parking_reservation r
    WHERE r.space_id = @space_id
      AND r.status IN ('pending', 'confirmed')
      AND r.start_time < @end_time
      AND DATE_ADD(r.end_time, INTERVAL 30 MINUTE) > @start_time
);

COMMIT;


-- 3. User reservation history.
SELECT
    r.id,
    r.start_time,
    r.end_time,
    r.status,
    r.total_amount,
    v.plate_no,
    pl.name AS lot_name,
    ps.space_code,
    p.status AS payment_status
FROM parking_reservation r
JOIN parking_vehicle v ON v.id = r.vehicle_id
JOIN parking_parkingspace ps ON ps.id = r.space_id
JOIN parking_parkinglot pl ON pl.id = ps.lot_id
LEFT JOIN parking_payment p ON p.reservation_id = r.id
WHERE r.user_id = 1
ORDER BY r.start_time DESC
LIMIT 100;


-- 4. Admin parking lot occupancy statistics.
-- This is operational status statistics, based on ParkingSpace.status.
SELECT
    pl.id,
    pl.name,
    pl.district,
    COUNT(ps.id) AS total_spaces,
    SUM(ps.status = 'available') AS available_spaces,
    SUM(ps.status IN ('reserved', 'occupied')) AS busy_spaces,
    SUM(ps.status = 'maintenance') AS maintenance_spaces,
    SUM(ps.status = 'disabled') AS disabled_spaces,
    ROUND(
        SUM(ps.status IN ('reserved', 'occupied')) / NULLIF(COUNT(ps.id), 0) * 100,
        2
    ) AS occupancy_percent
FROM parking_parkinglot pl
LEFT JOIN parking_parkingspace ps ON ps.lot_id = pl.id
GROUP BY pl.id, pl.name, pl.district
ORDER BY occupancy_percent DESC;


-- 5. Revenue statistics by month.
SELECT
    DATE_FORMAT(p.paid_at, '%Y-%m') AS paid_month,
    COUNT(*) AS paid_count,
    SUM(p.amount) AS revenue
FROM parking_payment p
WHERE p.status = 'paid'
  AND p.paid_at IS NOT NULL
GROUP BY DATE_FORMAT(p.paid_at, '%Y-%m')
ORDER BY paid_month DESC;


-- 6. Violation lookup by vehicle.
SELECT
    vr.id,
    v.plate_no,
    vr.description,
    vr.fine_amount,
    vr.is_resolved,
    vr.created_at
FROM parking_violationrecord vr
JOIN parking_vehicle v ON v.id = vr.vehicle_id
WHERE v.plate_no = 'SPF0000001'
ORDER BY vr.created_at DESC;


-- 7. Maintenance lookup by parking lot.
SELECT
    mr.id,
    pl.name AS lot_name,
    ps.space_code,
    mr.description,
    mr.start_time,
    mr.end_time
FROM parking_maintenancerecord mr
JOIN parking_parkingspace ps ON ps.id = mr.space_id
JOIN parking_parkinglot pl ON pl.id = ps.lot_id
WHERE pl.id = 1
ORDER BY mr.start_time DESC;