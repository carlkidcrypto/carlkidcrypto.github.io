.. meta::
   :description: Production data logging architectures for PurpleAir sensors using TimescaleDB, PostgreSQL, SQLite, and local CSV archival.
   :keywords: purpleair data logger, purpleair_data_logger, timescaledb, postgresql, sqlite, air quality logger
   :author: Carlos (@carlkidcrypto)
   :property=og:title: PurpleAir Data Logger & TimescaleDB — carlkidcrypto
   :property=og:description: Automated ingestion pipelines and time-series storage for PurpleAir sensors.
   :property=og:type: website
   :property=og:url: https://carlkidcrypto.github.io/blog/category-purpleair-data-logger.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png

PurpleAir Data Logger & TimescaleDB
===================================

Production deployment guides and architecture patterns for logging PurpleAir sensor data to TimescaleDB hypertables, PostgreSQL, and local CSV/SQLite archives with `purpleair_data_logger <https://github.com/carlkidcrypto/purpleair_data_logger>`_.

Articles
--------

.. toctree::
   :maxdepth: 1
   :hidden:

   purpleair-data-logger-fleet-batch-upserts-pg8000
   purpleair-data-logger-timescaledb-compression-retention
   purpleair-data-logger-daily-csv-parquet-archival

   purpleair-data-logger-postgres-listen-notify-alerts
   purpleair-data-logger-alembic-schema-migrations

   purpleair-data-logger-backfilling-gap-recovery

   purpleair-data-logger-multiarch-docker-edge

   purpleair-data-logger-grafana-timescaledb-dashboards

   purpleair-data-logger-local-csv-sqlite-archival
   purpleair-data-logger-timescaledb-postgresql-ingestion

.. grid:: 1
   :gutter: 3

   .. grid-item-card:: 📖 purpleair_data_logger: High-Scale Fleet Batch Upserts with pg8000
      :link: purpleair-data-logger-fleet-batch-upserts-pg8000
      :link-type: doc

      Scale PurpleAir telemetry ingestion to 100+ sensors in PostgreSQL and TimescaleDB with pg8000 using bounded batch upserts, connection reuse, and exact RETURNING 1 counts.

      +++
      📅 *December 26, 2026* • ⏱️ *8 min read* • `purpleair_data_logger` `pg8000` `TimescaleDB` `PostgreSQL`

   .. grid-item-card:: 📖 TimescaleDB Compression & Retention Tuning for PurpleAir
      :link: purpleair-data-logger-timescaledb-compression-retention
      :link-type: doc

      Tune TimescaleDB chunk intervals, compression keys, and retention policies for purpleair_data_logger and Grafana dashboards.

      +++
      📅 *December 20, 2026* • ⏱️ *8 min read* • `purpleair_data_logger` `TimescaleDB` `PostgreSQL` `Compression`

   .. grid-item-card:: 📖 Daily CSV and Parquet Archival Exports from PurpleAir TimescaleDB
      :link: purpleair-data-logger-daily-csv-parquet-archival
      :link-type: doc

      Build automated daily CSV.gz and Parquet archival exports from purpleair_data_logger TimescaleDB hypertables using pg8000, PyArrow, and atomic staging.

      +++
      📅 *December 18, 2026* • ⏱️ *8 min read* • `purpleair_data_logger` `TimescaleDB` `Parquet` `pg8000`

   .. grid-item-card:: 📖 Real-Time Particulate Spike Alerting with PostgreSQL LISTEN/NOTIFY
      :link: purpleair-data-logger-postgres-listen-notify-alerts
      :link-type: doc

      Build real-time PM2.5 particulate spike alerts for purpleair_data_logger using PostgreSQL LISTEN/NOTIFY triggers on pm2_5_fields, pg8000.native, and monotonic cooldowns.

      +++
      📅 *December 8, 2026* • ⏱️ *7 min read* • `PurpleAir` `PostgreSQL` `TimescaleDB` `Webhooks`

   .. grid-item-card:: 📖 Automated Database Schema Migrations with Alembic & TimescaleDB
      :link: purpleair-data-logger-alembic-schema-migrations
      :link-type: doc

      Configure Alembic with postgresql+pg8000, author lock-safe migrations for TimescaleDB hypertables, and automate pre-flight schema upgrades in Docker and CI/CD.

      +++
      📅 *December 2, 2026* • ⏱️ *7 min read* • `PurpleAir` `Alembic` `TimescaleDB` `PostgreSQL`

   .. grid-item-card:: 📖 Automated Data Backfilling & Gap Recovery with purpleair_data_logger
      :link: purpleair-data-logger-backfilling-gap-recovery
      :link-type: doc

      Continuous air quality monitoring pipelines inevitably encounter data gaps. Home routers reboot, ISP links drop during winter storms, and edge gateways...

      +++
      📅 *November 23, 2026* • ⏱️ *7 min read* • `Purpleair` `Python` `Timescaledb` `Sqlite`

   .. grid-item-card:: 📖 Containerized Edge Deployments: Multi-Architecture Docker Builds for Raspberry Pi & NAS Systems
      :link: purpleair-data-logger-multiarch-docker-edge
      :link-type: doc

      Containerize purpleair_data_logger with multi-architecture Docker Buildx images, non-root security, persistent volumes, and healthchecks for Raspberry Pi and NAS systems.

      +++
      📅 *November 17, 2026* • ⏱️ *5 min read* • `Purpleair` `Docker` `Raspberry-Pi` `Arm64`

   .. grid-item-card:: 📖 Building Automated Grafana Dashboards over TimescaleDB PurpleAir Telemetry
      :link: purpleair-data-logger-grafana-timescaledb-dashboards
      :link-type: doc

      Connect Grafana to TimescaleDB and PostgreSQL telemetry from purpleair_data_logger with read-only roles, time_bucket panels, heatmaps, and spike alerts.

      +++
      📅 *November 13, 2026* • ⏱️ *5 min read* • `PurpleAir` `Grafana` `TimescaleDB` `PostgreSQL`

   .. grid-item-card:: 📖 Local Sensor Polling & Offline CSV/SQLite Archival with purpleair_data_logger
      :link: purpleair-data-logger-local-csv-sqlite-archival
      :link-type: doc

      Poll local PurpleAir air quality monitors directly over LAN HTTP and archive telemetry into lightweight SQLite databases or partitioned flat CSV files.

      +++
      📅 *November 09, 2026* • ⏱️ *5 min read* • `PurpleAir` `Python` `SQLite` `CSV`

   .. grid-item-card:: 📖 Automated TimescaleDB & PostgreSQL Ingestion for PurpleAir Sensors
      :link: purpleair-data-logger-timescaledb-postgresql-ingestion
      :link-type: doc

      Stream real-time and historical PurpleAir air quality telemetry into PostgreSQL with TimescaleDB hypertables, automated compression, continuous aggregates, and time_bucket analytical SQL rollups.

      +++
      📅 *November 05, 2026* • ⏱️ *5 min read* • `PurpleAir` `TimescaleDB` `PostgreSQL` `IoT`
