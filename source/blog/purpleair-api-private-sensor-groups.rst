.. meta::
   :description: Automate PurpleAir private sensor group creation, member
      onboarding, and read-back verification with purpleair_api write/read
      clients.
   :keywords: purpleair_api, PurpleAirWriteAPI, PurpleAirReadAPI, sensor
      groups, post_create_group_data, post_create_member, request_members_data
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Private Sensor Group Lifecycle with purpleair_api
   :property=og:description: Automate PurpleAir private sensor group creation,
      member onboarding, and read-back verification with purpleair_api
      write/read clients.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/purpleair-api-private-sensor-groups.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Private Sensor Group Lifecycle with purpleair_api
   :name=twitter:description: Automate PurpleAir private sensor group creation,
      member onboarding, and read-back verification with purpleair_api
      write/read clients.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

=================================================
Private Sensor Group Lifecycle with purpleair_api
=================================================

.. note::

   * **Published:** December 19, 2026
   * **Authors:** Written by Gemini Tasks AI, Co-Authored & Reviewed by
     `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** ``purpleair_api`` • ``Python`` • ``IoT`` • ``Air Quality``

Why Manage Sensor Fleets with Groups?
======================================

When you monitor more than a handful of PurpleAir sensors, polling each
``sensor_index`` individually wastes HTTP round-trips and API request points.
PurpleAir **Groups** let you enroll a curated fleet of sensors under a single
``group_id`` and query them together via
``PurpleAirReadAPI.request_members_data()``.

Using `purpleair_api <https://github.com/carlkidcrypto/purpleair_api>`_, you
can separate credentials cleanly using least privilege:

* **``PurpleAirWriteAPI``** (requires an API **write** key): Creates groups
  and registers sensor members during provisioning or CI/CD onboarding.
* **``PurpleAirReadAPI``** (requires only an API **read** key): Queries group
  members on a schedule inside your production telemetry loggers.

Exact ``purpleair_api`` Method Names
------------------------------------

A frequent integration mistake is calling outdated or guessed method names.
Stick to the exact verified signatures in ``purpleair_api``:

1. **Create a group**:

   Use ``write_client.post_create_group_data(name="...")`` (not
   ``post_create_group``).

2. **Add a sensor to a group**:

   Use ``write_client.post_create_member(group_id=..., sensor_index=...)``.

3. **Read all members in a group**:

   Use ``read_client.request_members_data(group_id=..., fields=...)`` (not
   ``request_group_data``).

Creating a Group and Onboarding Sensors
=======================================

Because network provisioning scripts should be safe to re-run, track each
sensor's onboarding outcome explicitly. Never catch ``PurpleAirAPIError`` and
return an empty list that looks like "all sensors succeeded"—record an
explicit ``"error"`` status per failed unit so operators can retry or alert.

The following Python helper creates a new private group, enrolls a list of
``sensor_index`` IDs while pacing write calls with ``time.monotonic()``, and
returns a structured report:

.. code-block:: python

   import time
   from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
   from purpleair_api.PurpleAirWriteAPI import PurpleAirWriteAPI


   def create_and_onboard_group(
       write_key: str,
       group_name: str,
       sensor_indices: list[int],
       min_interval_s: float = 1.2,
   ) -> dict:
       writer = PurpleAirWriteAPI(api_write_key=write_key)
       created = writer.post_create_group_data(name=group_name)
       group_id = created["group_id"]

       results: dict[int, dict] = {}
       next_call = time.monotonic()

       for sensor_idx in sensor_indices:
           now = time.monotonic()
           if now < next_call:
               time.sleep(next_call - now)

           try:
               resp = writer.post_create_member(
                   group_id=group_id,
                   sensor_index=sensor_idx,
               )
               results[sensor_idx] = {"status": "enrolled", "detail": resp}
           except PurpleAirAPIError as exc:
               results[sensor_idx] = {"status": "error", "detail": str(exc)}

           next_call = time.monotonic() + min_interval_s

       return {
           "group_id": group_id,
           "group_name": group_name,
           "members": results,
       }

📥 `Download this script: 01_create_and_onboard_group.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-private-sensor-groups/01_create_and_onboard_group.py>`_

Notice how ``time.monotonic()`` ensures consistent spacing between API write
calls even if the host clock adjusts via NTP during a long onboarding run.

Verifying Fleet Membership with ``PurpleAirReadAPI``
====================================================

After onboarding completes, switch immediately to a read-only key and verify
that every enrolled sensor appears in ``request_members_data()``:

.. code-block:: python

   from purpleair_api.PurpleAirAPIError import PurpleAirAPIError
   from purpleair_api.PurpleAirReadAPI import PurpleAirReadAPI


   def verify_group_members(
       read_key: str,
       group_id: int,
       expected_indices: list[int],
   ) -> dict:
       reader = PurpleAirReadAPI(api_read_key=read_key)
       try:
           payload = reader.request_members_data(
               group_id=group_id,
               fields=["sensor_index", "name", "last_seen", "pm2.5_atm"],
           )
       except PurpleAirAPIError as exc:
           return {
               "status": "error",
               "group_id": group_id,
               "detail": str(exc),
           }

       fields = payload.get("fields", [])
       rows = payload.get("data", [])
       idx_pos = fields.index("sensor_index")
       present = {int(row[idx_pos]) for row in rows if row[idx_pos] is not None}
       missing = sorted(set(expected_indices) - present)

       return {
           "status": "ok" if not missing else "incomplete",
           "group_id": group_id,
           "present_count": len(present),
           "missing_indices": missing,
       }

📥 `Download this script: 02_verify_group_members.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/purpleair-api-private-sensor-groups/02_verify_group_members.py>`_

By comparing ``expected_indices`` against the actual IDs returned by
``request_members_data()``, your onboarding workflow catches typos, offline
registrations, or unauthorized private sensors immediately rather than silently
logging incomplete telemetry.

Operational Best Practices
==========================

* **Store only read keys in loggers**: Keep your ``api_write_key`` strictly in
  provisioning scripts or CI secrets; pass only ``api_read_key`` into runtime
  services such as ``purpleair_data_logger``.
* **Persist the returned ``group_id``**: Record ``group_id`` in versioned
  configuration so future runs add new sensors to the existing group instead of
  creating duplicates.
* **Request only needed fields**: Trim the ``fields=[...]`` list in
  ``request_members_data()`` to reduce payload size and API point consumption.

Useful Links & Community
========================

* **Source Repository**:
  `carlkidcrypto/purpleair_api on GitHub
  <https://github.com/carlkidcrypto/purpleair_api>`_
* **PurpleAir API Docs**:
  `Official PurpleAir API Documentation <https://api.purpleair.com/>`_
* **Blog Index**:
  `Carlos Santos Blog Updates <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
