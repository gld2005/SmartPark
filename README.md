# SmartPark Parking Reservation and Management System

SmartPark is a Django and MySQL parking reservation system developed for the COMP3013 Database Management System course project. The system models parking lots, spaces, vehicles, reservations, payments, usage logs, maintenance records, and violation records as relational database objects. It supports a driver-facing booking workflow and an administrator-facing management workflow.

The project focuses on database-centered implementation: role-based operations, relational constraints, indexed search, reservation conflict detection, simulated payment confirmation, deposit handling, MySQL trigger scripts, synthetic data generation, and benchmark support for insert/search/delete operations.

## Technology Stack

- Python 3.12
- Django 6
- MySQL 8
- Django Templates
- Bootstrap 5
- HTML/CSS

## Main Functions

### Driver functions

- Register, log in, and log out by phone number.
- Manage owned vehicles.
- Search parking lots by district, space type, EV support, and reservation time window.
- View lot-level availability calculated from the selected time window.
- Inspect a specific parking space by 30-minute time slots.
- Create a reservation after confirming space, vehicle, time, parking fee, deposit, and total amount.
- Simulate payment and confirm the reservation.
- View reservation history, payment status, and deposit status.

### Administrator functions

- View administrator dashboard statistics.
- Manage parking lots and parking spaces.
- Inspect lot and space status under a selected time window.
- View users, vehicles, reservations, payments, and operational records.
- Safely deactivate lots or disable spaces when historical records exist.
- Review revenue, usage, maintenance, and violation data.

## Project Structure

```text
smartpark_project-main/
  manage.py
  requirements.txt
  README.md
  .env.example
  smartpark/
    settings.py
    urls.py
    asgi.py
    wsgi.py
  parking/
    models.py
    forms.py
    views.py
    urls.py
    migrations/
    management/commands/
      seed_demo_data.py
      benchmark_db.py
    templates/parking/
    static/parking/
  sql/
    create_tables.sql
    indexes.sql
    triggers.sql
    sample_queries.sql
    benchmark_queries.sql
    README_SQL.md
```

## Environment Setup

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks the activation script, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

Create the MySQL database:

```sql
CREATE DATABASE smartpark CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

Create `.env` from `.env.example`:

```powershell
copy .env.example .env
```

Recommended `.env` values:

```env
DJANGO_SECRET_KEY=change-me
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1

DB_ENGINE=django.db.backends.mysql
DB_NAME=smartpark
DB_USER=root
DB_PASSWORD=your_mysql_password
DB_HOST=127.0.0.1
DB_PORT=3306
```

Run migrations:

```powershell
python manage.py migrate
```

Check the project configuration:

```powershell
python manage.py check
```

Start the local development server:

```powershell
python manage.py runserver
```

Open the local address:

```text
http://127.0.0.1:8000/
```

## Demo Data Generation

The seed command supports four data-generation modes. Parking lots use location-based names such as `Baiyun Airport T2 Parking Area A1` and `Tianhe Sports Center Car Park`, rather than artificial numeric lot labels.

### 1. Small demo mode

```powershell
python manage.py seed_demo_data
```

Default scale:

```text
users: 20
lots: 5
spaces: 100
vehicles: 20
reservations: 200
payments: 120
usage_logs: 120
maintenance: 1
violations: 10
```

Small demo accounts:

```text
Driver: 13800000001 / password123
Admin:  13900000000 / password123
```

### 2. Large mode

```powershell
python manage.py seed_demo_data --large
```

Default scale:

```text
users: 100
lots: 20
spaces: 500
vehicles: 100
reservations: 1000
payments: 600
usage_logs: 600
maintenance: 5
violations: 60
```

### 3. Full DBMS mode

```powershell
python manage.py seed_demo_data --full
```

Default scale:

```text
users: 6000
lots: 200
spaces: 20000
vehicles: 10000
reservations: 80000
payments: 60000
usage_logs: 60000
maintenance: 200
violations: 6000
```

Full/bulk mode accounts:

```text
Driver: 13890000001 / password123
Admin:  13990000000 / password123
```

### 4. Custom mode

Any count option can be supplied manually:

```powershell
python manage.py seed_demo_data --users 500 --lots 30 --spaces 3000 --reservations 10000
```

Clear generated data before reseeding:

```powershell
python manage.py seed_demo_data --clear
```

For full reseeding:

```powershell
python manage.py seed_demo_data --clear --full
```

## Performance Benchmark

The benchmark command measures whether insert operations satisfy the 1-second requirement and whether search/delete operations satisfy the 2-second requirement.

Run after migrations and seed data generation:

```powershell
python manage.py benchmark_db
```

Run with repeated timing:

```powershell
python manage.py benchmark_db --repeat 3 --verbose
```

If the benchmark reports insufficient data, generate the full dataset first:

```powershell
python manage.py seed_demo_data --clear --full
python manage.py benchmark_db --repeat 3 --verbose
```

## SQL Directory

The `sql/` directory contains database deliverables for the DBMS report.

- `create_tables.sql`: MySQL-compatible business table definitions using InnoDB and utf8mb4.
- `indexes.sql`: search and delete indexes for parking spaces, reservations, payments, usage logs, maintenance records, and violations. These indexes are also applied automatically by Django migration `0004`.
- `triggers.sql`: MySQL trigger definitions for reservation time validation, payment confirmation, reservation status updates, and maintenance status updates. The same trigger logic is also applied automatically by Django migration `0005_mysql_triggers.py`.
- `sample_queries.sql`: representative SQL queries for search, reservation creation, history, occupancy, revenue, violation lookup, and maintenance lookup.
- `benchmark_queries.sql`: SQL-level benchmark queries for insert/search/delete evidence.
- `README_SQL.md`: SQL file descriptions and recommended usage order.

Django migrations create the application tables, performance indexes, and MySQL triggers automatically. The `sql/indexes.sql` and `sql/triggers.sql` files are retained as explicit DBMS deliverables and can be reviewed independently; they do not need to be executed separately for the normal project setup.

## Reservation Workflow

The current reservation workflow starts from a complete search context:

```text
Search lots -> View lot -> View space or reserve directly -> Confirm reservation -> Pay
```

A standalone reservation entry is not shown in the top navigation because reservation creation requires a selected lot, parking space, and time window.

## Reservation Conflict Rule

A parking space cannot have overlapping active reservations. A new request is rejected when:

```text
existing.start_time < requested_end
AND
existing.end_time > requested_start
```

Only `pending` and `confirmed` reservations block new reservations. The system also applies a 30-minute release buffer after an existing active reservation ends.

## Data Handling

The project uses synthetic data generation and web-form inputs instead of an external raw parking dataset. Data preparation is implemented through:

- realistic location-based parking lot names;
- phone-number based user records;
- vehicle and plate-number validation;
- date and half-hour time-slot normalization;
- inactive lot and unavailable space filtering;
- reservation conflict checking;
- primary-key, foreign-key, uniqueness, and index constraints.

## Submission Notes

Recommended files to include:

```text
manage.py
requirements.txt
README.md
.env.example
smartpark/
parking/
sql/
report.pdf
presentation.pptx
```

Recommended files to exclude:

```text
.env
.venv/
__pycache__/
*.pyc
large database exports
local MySQL data directories
```

## Project Limits

SmartPark simulates payment status changes for coursework demonstration. It does not integrate a real payment gateway, map service, license-plate recognition, IoT parking sensors, or production-grade deployment permissions.
