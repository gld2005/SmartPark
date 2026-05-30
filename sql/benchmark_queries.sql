-- SmartPark benchmark queries for insert/search/delete performance tests.
-- Use EXPLAIN ANALYZE on MySQL 8.0.18+ where available.

-- Search benchmark: available-space lookup should use reservation and space indexes.
EXPLAIN ANALYZE
SELECT ps.id, pl.name, ps.space_code
FROM parking_parkingspace ps
JOIN parking_parkinglot pl ON pl.id = ps.lot_id
WHERE ps.status = 'available'
  AND ps.supports_ev = TRUE
  AND pl.district = 'Tianhe'
  AND NOT EXISTS (
      SELECT 1
      FROM parking_reservation r
      WHERE r.space_id = ps.id
        AND r.status IN ('pending', 'confirmed')
        AND r.start_time < '2026-06-01 12:00:00'
        AND r.end_time > '2026-06-01 09:00:00'
  )
LIMIT 100;

-- User history benchmark.
EXPLAIN ANALYZE
SELECT id, start_time, end_time, status, total_amount
FROM parking_reservation
WHERE user_id = 1
ORDER BY start_time DESC
LIMIT 100;

-- Payment revenue benchmark.
EXPLAIN ANALYZE
SELECT SUM(amount) AS total_revenue
FROM parking_payment
WHERE status = 'paid'
  AND created_at >= '2026-01-01'
  AND created_at < '2027-01-01';

-- Insert benchmark: one reservation in a transaction after locking conflict candidates.
START TRANSACTION;
SELECT id
FROM parking_reservation
WHERE space_id = 1
  AND status IN ('pending', 'confirmed')
  AND start_time < '2026-06-01 12:00:00'
  AND end_time > '2026-06-01 09:00:00'
FOR UPDATE;

INSERT INTO parking_reservation (
    user_id, vehicle_id, space_id, start_time, end_time, status,
    parking_fee, deposit_amount, deposit_status, overtime_detected,
    overtime_minutes, total_amount, created_at, updated_at
)
VALUES (
    1, 1, 1, '2026-06-01 09:00:00', '2026-06-01 12:00:00', 'pending',
    24.00, 200.00, 'held', FALSE, 0, 224.00, CURRENT_TIMESTAMP(6), CURRENT_TIMESTAMP(6)
);
ROLLBACK;

-- Delete benchmark: delete generated cancelled/expired old reservations in small batches.
EXPLAIN ANALYZE
SELECT id
FROM parking_reservation
WHERE status IN ('cancelled', 'expired')
  AND end_time < '2026-01-01'
ORDER BY id
LIMIT 1000;

-- Run the actual delete in batches during testing, after backing up or on generated data only.
-- DELETE FROM parking_reservation
-- WHERE status IN ('cancelled', 'expired')
--   AND end_time < '2026-01-01'
-- ORDER BY id
-- LIMIT 1000;
