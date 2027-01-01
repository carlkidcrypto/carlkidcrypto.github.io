.. meta::
   :description: Catch memory leaks, use-after-free bugs, and C/Python boundary issues in C++17 Python extensions with Valgrind and AddressSanitizer (ASan), using practical patterns from ezsnmp.
   :keywords: ezsnmp, C++17, Net-SNMP, Valgrind, ASan, Python, Memory Safety, CI/CD, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: ezsnmp: Valgrind & ASan Leak Testing for C++17 Python Extensions
   :property=og:description: Catch memory leaks, use-after-free bugs, and C/Python boundary issues in C++17 Python extensions with Valgrind and AddressSanitizer (ASan), using practical patterns from ezsnmp.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-valgrind-asan-leak-testing.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: ezsnmp: Valgrind & ASan Leak Testing for C++17 Python Extensions
   :name=twitter:description: Catch memory leaks, use-after-free bugs, and C/Python boundary issues in C++17 Python extensions with Valgrind and AddressSanitizer (ASan), using practical patterns from ezsnmp.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

================================================================
ezsnmp: Valgrind & ASan Leak Testing for C++17 Python Extensions
================================================================

.. note::

   * **Published:** December 28, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `ezsnmp` • `C++17` • `Net-SNMP` • `Valgrind` • `ASan` • `Python` • `Memory Safety` • `CI/CD`

Pure-Python bugs usually raise clean tracebacks. Native C++17 extension
bugs—like a forgotten ``snmp_free_pdu()``, a dangling pointer after
rebuilding session arguments, or an exception thrown across a raw
``malloc()`` boundary—either leak megabytes per hour until the OOM
killer strikes or segfault the entire interpreter.

In `ezsnmp <https://github.com/carlkidcrypto/ezsnmp>`_, native C++17
bindings wrap Net-SNMP 5.10 directly. In this guide, we'll walk through
practical Valgrind and AddressSanitizer (ASan) testing patterns that
separate genuine native leaks from CPython allocator noise, plus a
reproducible Python soak harness using the modern ``ezsnmp`` API.

Valgrind vs. AddressSanitizer: When to Use Each
-----------------------------------------------

Both tools catch native memory defects, but they shine at different
stages of development:

.. list-table:: Choosing Between Valgrind and ASan
   :header-rows: 1
   :widths: 22 26 26 26

   * - Tool
     - Build Requirement
     - Speed Overhead
     - Best Strength
   * - Valgrind (Memcheck)
     - Works on standard debug-symbol binaries
     - ~10x–30x slower
     - Uninitialized reads & leak summary trees
   * - ASan + UBSan
     - Compile with ``-fsanitize=address,undefined``
     - ~2x slower
     - Fast overflow, use-after-free & UB detection

Use **ASan** in your inner edit-compile-test loop and PR checks where
fast feedback matters. Run **Valgrind** on a scheduled or multi-Python
CI matrix against uninstrumented wheels built with debug symbols
(``-g -O1``) to verify leak-free shutdown across CPython releases.

Step 1: Isolate CPython Noise with PYTHONMALLOC=malloc
------------------------------------------------------

By default, CPython uses ``pymalloc``, a small-object arena allocator
that intentionally holds memory pools and triggers false-positive
``definitely lost`` and ``invalid read`` warnings in Valgrind.

Setting ``PYTHONMALLOC=malloc`` forces CPython to delegate allocations
directly to the system ``malloc()``/``free()``, giving Valgrind clear
allocation stack traces for every native object.

Before running the Valgrind or ASan commands below, point the harness at
a live local ``snmpd`` instance via ``SNMP_TEST_HOST`` (default
``127.0.0.1``), ``SNMP_TEST_PORT`` (default ``11161`` for ``ezsnmp``'s
unprivileged test daemon; override with ``SNMP_TEST_PORT=161`` for a
standard system ``snmpd``), and ``SNMP_TEST_COMMUNITY`` (default
``public``)—or set ``SNMP_EXPECT_TIMEOUT=1`` to test the timeout error
cleanup path without a running agent.

.. code-block:: bash

   # Build with debug symbols for readable native stack frames
   CFLAGS="-O1 -g -fno-omit-frame-pointer" \
     CXXFLAGS="-O1 -g -fno-omit-frame-pointer" \
     pip install --no-build-isolation --editable .

   # Download CPython's suppression file matching your Python version
   PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
   curl -fsSL \
     "https://raw.githubusercontent.com/python/cpython/v${PY_VER}/Misc/valgrind-python.supp" \
     -o valgrind-python.supp

   # Download the soak harness (Step 3) so this block is independently runnable
   curl -fsSL \
     "https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-valgrind-asan-leak-testing/run_soak_cycle.py" \
     -o run_soak_cycle.py

   # Run the downloadable soak harness (Step 3) under Valgrind Memcheck
   PYTHONMALLOC=malloc valgrind \
     --tool=memcheck \
     --leak-check=full \
     --show-leak-kinds=definite,indirect \
     --errors-for-leak-kinds=definite \
     --track-origins=yes \
     --error-exitcode=1 \
     --suppressions=valgrind-python.supp \
     python3 run_soak_cycle.py

Even with ``PYTHONMALLOC=malloc``, CPython leaves a few intentional
process-lifetime allocations (like interned strings and module state)
allocated at interpreter exit. Passing a minimal suppression file
(``valgrind-python.supp``) keeps CI strict on ``definite`` leaks inside
your extension without chasing interpreter internals.

Step 2: Compile a Fast ASan + UBSan Build
-----------------------------------------

When investigating heap-buffer-overflows, double-frees, or C++17
undefined behavior, compile with AddressSanitizer and
UndefinedBehaviorSanitizer enabled:

.. code-block:: bash

   CFLAGS="-O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined" \
   CXXFLAGS="-O1 -g -fno-omit-frame-pointer -fsanitize=address,undefined" \
   LDFLAGS="-fsanitize=address,undefined" \
     pip install --no-build-isolation --editable .

On Linux, ASan expects its runtime library to be loaded *before* Python
imports your ``.so`` extension. Use ``LD_PRELOAD`` (discovering the
runtime path dynamically with ``gcc``). Run two complementary passes
against ``run_soak_cycle.py``: a fast out-of-bounds / use-after-free /
UB pass with ``detect_leaks=0``, and a LeakSanitizer-enabled pass with
an ``LSAN_OPTIONS`` suppression file for CPython's intentional exit-time
allocations:

.. code-block:: bash

   # Ensure the soak harness is present locally
   if [[ ! -f run_soak_cycle.py ]]; then
     curl -fsSL \
       "https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-valgrind-asan-leak-testing/run_soak_cycle.py" \
       -o run_soak_cycle.py
   fi

   ASAN_LIB="$(gcc -print-file-name=libasan.so)"

   # Pass 1: Out-of-bounds, use-after-free, and UB checks only (LSan disabled)
   LD_PRELOAD="${ASAN_LIB}" \
   ASAN_OPTIONS="detect_leaks=0:halt_on_error=1:abort_on_error=1" \
   UBSAN_OPTIONS="print_stacktrace=1:halt_on_error=1" \
     python3 run_soak_cycle.py

   # Pass 2: Native leak detection with LeakSanitizer enabled (no overly broad
   # libpython/PyObject_ suppressions that could hide extension leaks; inspect
   # reported stacks directly or suppress only specific CPython init frames)
   PYTHONMALLOC=malloc \
   LD_PRELOAD="${ASAN_LIB}" \
   ASAN_OPTIONS="detect_leaks=1:halt_on_error=1" \
   LSAN_OPTIONS="print_suppressions=1" \
     python3 run_soak_cycle.py

Step 3: Write a Modern ezsnmp Memory-Soak Test
----------------------------------------------

One-shot unit tests rarely expose a slow 200-byte leak per SNMP walk.
A tight soak loop exercises repeated ``Session`` creation, scalar
``get()``, ``bulk_walk()``, and exception paths—using only modern
``ezsnmp`` APIs (never legacy ``easysnmp`` imports or ``bulkwalk()``).

.. code-block:: python

   from __future__ import annotations

   import gc
   import os
   import time
   import tracemalloc
   from importlib.metadata import version

   from ezsnmp import Session
   from ezsnmp.exceptions import TimeoutError as EzSnmpTimeoutError


   def run_soak_cycle(
       host: str,
       port: int,
       community: str,
       iterations: int = 200,
       expect_timeout: bool = False,
   ) -> dict[str, float | int | str]:
       ez_version = version("ezsnmp")
       started = time.monotonic()
       expected_timeouts = 0
       get_hits = 0
       walk_rows = 0

       gc.collect()
       tracemalloc.start()
       snap_before = tracemalloc.take_snapshot()

       for _ in range(iterations):
           with Session(
               hostname=host,
               port_number=port,
               community=community,
               version=2,
               timeout=1,
               retries=1,
               set_max_repeaters_to_num=25,
           ) as session:
               if expect_timeout:
                   try:
                       session.get("sysDescr.0")
                   except EzSnmpTimeoutError:
                       expected_timeouts += 1
                       continue
                   raise RuntimeError("Expected TimeoutError in error-path soak mode")

               scalar = session.get("sysDescr.0")[0]
               if scalar.type not in ("NOSUCHOBJECT", "NOSUCHINSTANCE"):
                   get_hits += 1
               rows = session.bulk_walk("ifDescr")
               walk_rows += len(rows)

       gc.collect()
       snap_after = tracemalloc.take_snapshot()
       tracemalloc.stop()

       if not expect_timeout and (get_hits == 0 or walk_rows == 0):
           raise RuntimeError(
               f"Soak did not exercise both get ({get_hits}) and bulk_walk ({walk_rows})"
           )

       stats = snap_after.compare_to(snap_before, "lineno")
       py_delta_kb = sum(s.size_diff for s in stats) / 1024.0
       elapsed_s = time.monotonic() - started

       return {
           "ezsnmp_version": ez_version,
           "iterations": iterations,
           "get_hits": get_hits,
           "walk_rows": walk_rows,
           "expected_timeouts": expected_timeouts,
           "python_delta_kb": round(py_delta_kb, 2),
           "elapsed_s": round(elapsed_s, 3),
       }


   if __name__ == "__main__":
       target = os.environ.get("SNMP_TEST_HOST", "127.0.0.1")
       port = int(os.environ.get("SNMP_TEST_PORT", "11161"))
       community = os.environ.get("SNMP_TEST_COMMUNITY", "public")
       expect_timeout = os.environ.get("SNMP_EXPECT_TIMEOUT", "0") == "1"
       summary = run_soak_cycle(
           target,
           port,
           community,
           iterations=50,
           expect_timeout=expect_timeout,
       )
       print("Soak summary:", summary)

📥 `Download this script: run_soak_cycle.py <https://raw.githubusercontent.com/carlkidcrypto/carlkidcrypto.github.io/main/example_scripts/ezsnmp-valgrind-asan-leak-testing/run_soak_cycle.py>`_

Notice three important ``ezsnmp`` details in that harness:

* **No ``__version__`` attribute**: Query package metadata with
  ``importlib.metadata.version("ezsnmp")``.
* **No ``max_repetitions`` kwarg on ``bulk_walk()``**: Configure
  ``set_max_repeaters_to_num=25`` on the ``Session`` constructor.
* **Use ``time.monotonic()`` for timing**: Never rely on ``time.time()``
  for soak duration or cooldown measurements.

Why combine ``tracemalloc`` with Valgrind? ``tracemalloc`` only sees
Python-level allocations, whereas Valgrind and ASan see the C++17 and
Net-SNMP heap. Note that flat ``python_delta_kb`` with rising RSS does
not by itself prove a native leak—freed Python allocations can still
leave allocator caches or heap fragmentation resident—so treat that
pattern as a signal to confirm with Valgrind or LeakSanitizer.

Step 4: Three Native Pitfalls to Audit First
--------------------------------------------

When Valgrind flags a leak or invalid read inside a C++17/Net-SNMP
extension, check these three high-probability areas first:

1. **Unowned C structs on exception paths**:

   - Always wrap raw Net-SNMP pointers (``netsnmp_pdu*``,
     ``netsnmp_variable_list*``) in RAII smart pointers with custom
     deleters (e.g., ``std::unique_ptr`` calling ``snmp_free_pdu``) so
     throwing a C++ exception cannot skip cleanup.

2. **Process-global Net-SNMP state under threads**:

   - Net-SNMP maintains process-global C state protected by internal
     mutexes. Under Valgrind or soak testing, prefer
     ``ProcessPoolExecutor`` (one ``Session`` per worker) or cap
     in-process concurrency tightly so cleanup races stay easy to
     isolate and reproduce.

3. **Unchecked SNMPv3 error paths**:

   - Bad SNMPv3 credentials can either be silently dropped by agents
     (surfacing as ``TimeoutError``) or return SNMPv3 ``REPORT`` PDUs
     (such as unknown security name), which ``ezsnmp`` raises as
     ``GenericError``. Include failing-credential calls in your soak
     loop—error paths are where early ``return`` leaks hide longest.

CI Matrix Checklist
-------------------

* Pin your Valgrind suppression file alongside the Python version it
  was generated for (e.g., CPython 3.11–3.14+).
* Run at least one soak iteration targeting a local unprivileged
  ``snmpd`` daemon *and* one targeting a closed/timeout port so both
  success and error cleanup paths are covered.
* Fail the job on ``--error-exitcode=1`` for ``definite`` leaks so
  regressions are caught on the PR that introduces them.

Further Reading
---------------

- `ezsnmp repository <https://github.com/carlkidcrypto/ezsnmp>`_
- `More technical posts on carlkidcrypto.github.io
  <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human
   does review this, but we are only human.
