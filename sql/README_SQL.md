# SmartPark SQL Deliverables

These SQL files are for the MySQL final DBMS submission. Django migrations create the application tables, performance indexes, and trigger logic automatically. The SQL files remain as explicit database deliverables for review and report evidence.

## Files

- `create_tables.sql`: MySQL-compatible table definitions for the main SmartPark business tables. It assumes Django auth tables such as `auth_user` already exist.
- `indexes.sql`: Search/delete performance indexes matching the important Django model indexes. These are also created by Django migration `0004`. MySQL already indexes primary keys, unique keys, and foreign keys, so those are not repeated.
- `triggers.sql`: MySQL triggers using `DELIMITER //` and `SIGNAL SQLSTATE '45000'` for validation. The same trigger logic is automatically applied by Django migration `0005_mysql_triggers.py`.
- `sample_queries.sql`: Common project queries for available-space search, reservation creation, user history, occupancy, revenue, violations, and maintenance.
- `benchmark_queries.sql`: Queries for timing insert/search/delete performance with `EXPLAIN ANALYZE` where supported.

## Recommended Run Order

1. Create the database:

   ```sql
   CREATE DATABASE smartpark CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   USE smartpark;
   ```

2. Let Django create auth tables, app tables, indexes, and triggers:

   ```powershell
   python manage.py migrate
   ```

3. For report-only schema review, read `create_tables.sql`. Do not run it on top of already migrated Django tables unless you are building a fresh manual SQL database.

4. Review `indexes.sql` and `triggers.sql` as the standalone SQL deliverables. They are not required for normal setup because migrations already apply the corresponding index and trigger logic.

5. Seed data for large-scale testing:

   ```powershell
   python manage.py seed_demo_data --full --clear
   ```

6. Run `sample_queries.sql` and `benchmark_queries.sql` for demo/report evidence.
