-- SmartPark MySQL table definitions for DBMS report/demo.
-- Assumes Django auth tables already exist, especially auth_user(id).
-- Run on MySQL 8.0+ with InnoDB and utf8mb4.

CREATE TABLE IF NOT EXISTS parking_userprofile (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL UNIQUE,
    role VARCHAR(20) NOT NULL DEFAULT 'driver',
    phone VARCHAR(30) NOT NULL DEFAULT '',
    CONSTRAINT fk_profile_user
        FOREIGN KEY (user_id) REFERENCES auth_user(id)
        ON DELETE CASCADE,
    CONSTRAINT chk_profile_role
        CHECK (role IN ('driver', 'admin'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_parkinglot (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    district VARCHAR(100) NOT NULL DEFAULT '',
    address VARCHAR(255) NOT NULL,
    total_spaces INT UNSIGNED NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_spacetype (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(50) NOT NULL UNIQUE,
    description LONGTEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_parkingspace (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    lot_id BIGINT NOT NULL,
    space_type_id BIGINT NOT NULL,
    space_code VARCHAR(30) NOT NULL,
    supports_ev BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(20) NOT NULL DEFAULT 'available',
    CONSTRAINT unique_lot_space_code UNIQUE (lot_id, space_code),
    CONSTRAINT fk_space_lot
        FOREIGN KEY (lot_id) REFERENCES parking_parkinglot(id)
        ON DELETE CASCADE,
    CONSTRAINT fk_space_type
        FOREIGN KEY (space_type_id) REFERENCES parking_spacetype(id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_space_status
        CHECK (status IN ('available', 'reserved', 'occupied', 'maintenance', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_vehicle (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    owner_id INT NOT NULL,
    plate_no VARCHAR(20) NOT NULL UNIQUE,
    brand VARCHAR(50) NOT NULL DEFAULT '',
    model VARCHAR(50) NOT NULL DEFAULT '',
    color VARCHAR(30) NOT NULL DEFAULT '',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_vehicle_owner
        FOREIGN KEY (owner_id) REFERENCES auth_user(id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_pricingrule (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    lot_id BIGINT NOT NULL,
    space_type_id BIGINT NOT NULL,
    hourly_rate DECIMAL(8, 2) NOT NULL DEFAULT 0.00,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT unique_lot_space_type_price UNIQUE (lot_id, space_type_id),
    CONSTRAINT fk_price_lot
        FOREIGN KEY (lot_id) REFERENCES parking_parkinglot(id)
        ON DELETE CASCADE,
    CONSTRAINT fk_price_type
        FOREIGN KEY (space_type_id) REFERENCES parking_spacetype(id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_reservation (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    vehicle_id BIGINT NOT NULL,
    space_id BIGINT NOT NULL,
    start_time DATETIME(6) NOT NULL,
    end_time DATETIME(6) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    parking_fee DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
    deposit_amount DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
    deposit_status VARCHAR(20) NOT NULL DEFAULT 'held',
    overtime_detected BOOLEAN NOT NULL DEFAULT FALSE,
    overtime_minutes INT UNSIGNED NOT NULL DEFAULT 0,
    total_amount DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_res_user
        FOREIGN KEY (user_id) REFERENCES auth_user(id)
        ON DELETE CASCADE,
    CONSTRAINT fk_res_vehicle
        FOREIGN KEY (vehicle_id) REFERENCES parking_vehicle(id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_res_space
        FOREIGN KEY (space_id) REFERENCES parking_parkingspace(id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_res_status
        CHECK (status IN ('pending', 'confirmed', 'cancelled', 'completed', 'expired')),
    CONSTRAINT chk_res_deposit_status
        CHECK (deposit_status IN ('held', 'refunded', 'forfeited', 'none')),
    CONSTRAINT chk_res_time_order
        CHECK (end_time > start_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_payment (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    reservation_id BIGINT NOT NULL UNIQUE,
    amount DECIMAL(10, 2) NOT NULL DEFAULT 0.00,
    status VARCHAR(20) NOT NULL DEFAULT 'unpaid',
    paid_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_payment_reservation
        FOREIGN KEY (reservation_id) REFERENCES parking_reservation(id)
        ON DELETE CASCADE,
    CONSTRAINT chk_payment_status
        CHECK (status IN ('unpaid', 'paid', 'failed', 'refunded')),
    CONSTRAINT chk_payment_amount
        CHECK (amount >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_maintenancerecord (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    space_id BIGINT NOT NULL,
    description LONGTEXT NOT NULL,
    start_time DATETIME(6) NOT NULL,
    end_time DATETIME(6) NULL,
    created_by_id INT NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_maint_space
        FOREIGN KEY (space_id) REFERENCES parking_parkingspace(id)
        ON DELETE CASCADE,
    CONSTRAINT fk_maint_user
        FOREIGN KEY (created_by_id) REFERENCES auth_user(id)
        ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_violationrecord (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    reservation_id BIGINT NULL,
    vehicle_id BIGINT NOT NULL,
    description LONGTEXT NOT NULL,
    fine_amount DECIMAL(8, 2) NOT NULL DEFAULT 0.00,
    is_resolved BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_viol_reservation
        FOREIGN KEY (reservation_id) REFERENCES parking_reservation(id)
        ON DELETE SET NULL,
    CONSTRAINT fk_viol_vehicle
        FOREIGN KEY (vehicle_id) REFERENCES parking_vehicle(id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_viol_fine
        CHECK (fine_amount >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS parking_parkingusagelog (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    space_id BIGINT NOT NULL,
    reservation_id BIGINT NULL,
    check_in_time DATETIME(6) NOT NULL,
    check_out_time DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_usage_space
        FOREIGN KEY (space_id) REFERENCES parking_parkingspace(id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_usage_reservation
        FOREIGN KEY (reservation_id) REFERENCES parking_reservation(id)
        ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
