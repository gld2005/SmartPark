-- SmartPark MySQL indexes for search/delete performance.
-- MySQL automatically creates indexes for PRIMARY KEY, UNIQUE, and most FK columns.
-- Run after create_tables.sql. If an index already exists, drop it first or skip it.

CREATE INDEX idx_space_lot_status
    ON parking_parkingspace (lot_id, status);

CREATE INDEX idx_space_type_status
    ON parking_parkingspace (space_type_id, status);

CREATE INDEX idx_space_ev_status
    ON parking_parkingspace (supports_ev, status);

CREATE INDEX idx_res_conflict
    ON parking_reservation (space_id, status, start_time, end_time);

CREATE INDEX idx_user_res_history
    ON parking_reservation (user_id, created_at);

CREATE INDEX idx_res_status_end
    ON parking_reservation (status, end_time);

CREATE INDEX idx_res_user_start
    ON parking_reservation (user_id, start_time);

CREATE INDEX idx_res_vehicle_start
    ON parking_reservation (vehicle_id, start_time);

CREATE INDEX idx_res_space_window
    ON parking_reservation (space_id, start_time, end_time);

CREATE INDEX idx_res_status_start
    ON parking_reservation (status, start_time);

CREATE INDEX idx_pay_status_created
    ON parking_payment (status, created_at);

CREATE INDEX idx_usage_space_checkin
    ON parking_parkingusagelog (space_id, check_in_time);

CREATE INDEX idx_maint_space_start
    ON parking_maintenancerecord (space_id, start_time);

CREATE INDEX idx_viol_vehicle_created
    ON parking_violationrecord (vehicle_id, created_at);

CREATE INDEX idx_viol_resolved
    ON parking_violationrecord (is_resolved);
