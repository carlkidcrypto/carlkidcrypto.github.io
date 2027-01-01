.. meta::
   :description: Share one C++17 SNMP telemetry engine across Python, Node.js N-API, C# .NET, and Go using SWIG interface contracts, SWIG-friendly value types, and clean per-language packaging patterns.
   :keywords: ezsnmp_data_logger, C++17, SWIG, Python, Node.js, N-API, C#, .NET, Go, Packaging, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: ezsnmp_data_logger: Cross-Language SWIG Packaging
   :property=og:description: Share one C++17 SNMP telemetry engine across Python, Node.js N-API, C# .NET, and Go using SWIG interface contracts, SWIG-friendly value types, and clean per-language packaging patterns.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/ezsnmp-data-logger-cross-language-swig-packaging.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: ezsnmp_data_logger: Cross-Language SWIG Packaging
   :name=twitter:description: Share one C++17 SNMP telemetry engine across Python, Node.js N-API, C# .NET, and Go using SWIG interface contracts, SWIG-friendly value types, and clean per-language packaging patterns.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
ezsnmp_data_logger: Cross-Language SWIG Packaging
============================================================

.. note::

   * **Published:** December 29, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `ezsnmp_data_logger` • `C++17` • `SWIG` • `Python` • `Node.js` • `N-API` • `C#` • `.NET` • `Go` • `Packaging`

Rewriting an SNMP polling and batching engine separately for Python,
Node.js, C#, and Go multiplies every bug fix, timeout edge case, and
Net-SNMP 5.10 upgrade by four. A cleaner approach is to keep the
performance-critical polling, counter parsing, and error normalization
in one **C++17 core library**, then generate thin, idiomatic bindings
for each runtime with **SWIG** (Simplified Wrapper and Interface
Generator).

In this guide, we'll walk through an illustrative cross-language SWIG
packaging blueprint tailored for
`ezsnmp_data_logger
<https://github.com/carlkidcrypto/ezsnmp_data_logger>`_, showing how a
single C++17 interface contract maps cleanly onto Python wheels,
Node.js N-API addons, C# .NET NuGet packages, and Go cgo modules.

Why Keep One C++17 Core?
------------------------

Four runtime ecosystems can share the exact same tested core while
presenting native types to callers:

* **Single source of SNMP behavior**: Timeout budgets, retry math,
  numeric enum flags, and ``NOSUCHOBJECT`` / ``NOSUCHINSTANCE`` checks
  behave identically regardless of which language calls the engine.
* **Memory safety audited once**: Running Valgrind and ASan on the
  C++17 core protects every downstream binding instead of maintaining
  four separate native codebases.
* **Thin language shims**: Each host language handles only its own
  packaging, async scheduling, and downstream sink integration.

Step 1: Design a SWIG-Friendly C++17 Contract
---------------------------------------------

The biggest mistake in SWIG projects is exposing complex STL templates
or raw owning pointers across the boundary. Keep the public header
small, value-oriented, and free of runtime-specific types. Note that
``std::string``, ``std::vector``, and C++ classes form a **SWIG-friendly
source-level contract** when compiled with a matched compiler and C++
standard library toolchain—they are *not* binary ABI-stable across
different ``libstdc++``/MSVC versions or compiler flags. If you need a
true binary-stable boundary across independently compiled binaries,
expose a pure C ABI with opaque handles instead.

.. code-block:: cpp

   // illustrative: include/telemetry_engine.hpp
   #pragma once

   #include <stdint.h>
   #include <string>
   #include <vector>

   namespace telemetry {

   struct SampleRecord {
       int64_t timestamp_unix_ms;
       std::string host;
       std::string oid;
       std::string value;
       std::string value_type;
       bool ok;
       std::string error_message;
   };

   class TelemetryEngine {
   public:
       explicit TelemetryEngine(int timeout_seconds = 1,
                                int retries = 3);
       ~TelemetryEngine();

       TelemetryEngine(const TelemetryEngine&) = delete;
       TelemetryEngine& operator=(const TelemetryEngine&) = delete;

       std::vector<SampleRecord> poll_batch(
           const std::string& host,
           const std::vector<std::string>& oids) const;
   };

   }  // namespace telemetry

Notice why ``SampleRecord`` uses plain strings and booleans rather than
``std::variant`` or ``std::optional``: SWIG supports ``std::string``,
``std::vector``, and standard integer types across Python, C#, Go, and
JavaScript without custom per-language vocabulary typemaps. One caveat
for JavaScript/Node-API: SWIG's default 64-bit integer typemap converts
``int64_t`` through JavaScript ``Number`` (53-bit safe integer
precision, ``<= 9.0e15``). Unix millisecond timestamps (``~1.7e12``)
fit safely within 53 bits, but if you need full 64-bit integer precision
(e.g., SNMP ``Counter64`` values), pass them as strings or map them to
JavaScript ``BigInt``.

Step 2: Author One Shared SWIG Interface File
---------------------------------------------

A single ``.i`` file declares the template instantiations and guards
language-specific quirks behind SWIG preprocessor macros.

.. code-block:: text

   // illustrative: swig/telemetry_engine.i
   %module telemetry_engine

   %{
   #include <exception>
   #include "telemetry_engine.hpp"
   %}

   %include <stdint.i>
   %include <std_string.i>
   %include <std_vector.i>
   %include <exception.i>

   // Translate C++ exceptions across every target runtime boundary
   // (Python, Node.js N-API, C# P/Invoke, and Go cgo).
   %exception {
       try {
           $action
       } catch (const std::exception& e) {
           SWIG_exception(SWIG_RuntimeError, e.what());
       } catch (...) {
           SWIG_exception(SWIG_RuntimeError, "Unknown C++ exception");
       }
   }

   #if defined(SWIGPYTHON)
   // Release the GIL while poll_batch waits on C socket I/O.
   %thread;
   #elif defined(SWIGCSHARP)
   // Keep generated C# classes sealed to prevent accidental slicing.
   %typemap(csclassmodifiers) telemetry::TelemetryEngine "public sealed class"
   #endif

   // Declare SampleRecord and TelemetryEngine to SWIG before instantiating
   // templates that reference them.
   %include "telemetry_engine.hpp"

   %template(StringList) std::vector<std::string>;
   %template(SampleList) std::vector<telemetry::SampleRecord>;

Notice two subtle rules in that interface file: first, SWIG processes
declarations in order, so ``%include "telemetry_engine.hpp"`` must
appear *above* ``%template(SampleList)`` (while ``%exception`` and
typemaps appear above the ``%include`` so they attach to
``TelemetryEngine``). Second, never let C++ exceptions unwind across
Python, Node.js N-API, Go cgo, or C# P/Invoke frames—define
``%exception`` globally across all targets so ``std::exception`` is
translated into each host runtime's native error convention.

Step 3: Compare Packaging Across Four Ecosystems
------------------------------------------------

Each target language compiles the same C++17 core plus SWIG-generated
glue, then ships it using that ecosystem's native artifact format:

.. list-table:: Cross-Language Packaging Targets
   :header-rows: 1
   :widths: 18 24 28 30

   * - Ecosystem
     - SWIG / Bridge Layer
     - Distribution Artifact
     - Key Build Note
   * - Python
     - ``swig -python -threads -c++``
     - Standalone wheel (``manylinux``, ``musllinux``, macOS, Win)
     - Build via ``cibuildwheel``; release GIL on I/O
   * - Node.js
     - ``swig -javascript -napi``
     - npm package with per-OS/arch N-API prebuilds
     - N-API stays ABI-stable across Node LTS majors
   * - C# / .NET
     - ``swig -csharp -c++``
     - NuGet package with ``runtimes/<rid>/native/``
     - Ship ``win-x64``, ``linux-x64``, ``osx-arm64``
   * - Go
     - ``swig -go -cgo -c++``
     - Go module + prebuilt libs or pkg-config flags
     - Require ``CGO_ENABLED=1`` and C++17 toolchain

For **Node.js**, targeting **N-API** (Node-API) rather than raw V8 is
essential: a single compiled binary continues loading across Node.js
20, 22, and future LTS releases without recompiling on every V8 bump.

Step 4: Keep Orchestration Deterministic in CI
----------------------------------------------

When generating four bindings from one repository, pin the SWIG tool
version and verify generated interfaces in one deterministic script:

.. code-block:: bash

   #!/usr/bin/env bash
   # illustrative: generate SWIG wrappers from one pinned interface
   set -euo pipefail

   SWIG_BIN="${SWIG_BIN:-swig}"
   EXPECTED_SWIG_VERSION="${EXPECTED_SWIG_VERSION:-4.2.1}"
   if ! "${SWIG_BIN}" -version | grep -q "SWIG Version ${EXPECTED_SWIG_VERSION}"; then
     echo "Expected SWIG ${EXPECTED_SWIG_VERSION}; got:" >&2
     "${SWIG_BIN}" -version >&2
     exit 1
   fi

   IFACE="swig/telemetry_engine.i"
   INC="include"

   mkdir -p build/swig/{python,node,csharp,go}

   "${SWIG_BIN}" -c++ -python -threads -I"${INC}" \
     -outdir build/swig/python -o build/swig/python/wrap.cpp "${IFACE}"

   "${SWIG_BIN}" -c++ -javascript -napi -I"${INC}" \
     -o build/swig/node/wrap.cpp "${IFACE}"

   "${SWIG_BIN}" -c++ -csharp -I"${INC}" \
     -outdir build/swig/csharp -o build/swig/csharp/wrap.cpp "${IFACE}"

   "${SWIG_BIN}" -c++ -go -cgo -intgosize 64 -I"${INC}" \
     -outdir build/swig/go -o build/swig/go/wrap.cpp "${IFACE}"

   echo "Generated SWIG wrappers for Python, Node.js, C#, and Go."

Practical Guardrails for Multi-Language Builds
----------------------------------------------

1. **Avoid duplicate Net-SNMP runtimes in one process**:

   - Net-SNMP maintains process-global C state (MIB tables, session
     counters, and initialization flags), so statically linking separate
     copies of Net-SNMP into multiple native bindings loaded in the same
     process can still cause conflicting or divergent initialization.
     Link against **one shared Net-SNMP runtime per process** when
     combining bindings, or use **process isolation** when independent
     native artifacts must run side by side.

2. **Treat SWIG-generated files as build outputs**:

   - Regenerate wrappers from the pinned SWIG version during CI builds
     rather than hand-editing generated ``.cpp``, ``.cs``, or ``.go``
     glue files.

3. **Run one contract test per language**:

   - Test the exact same batch request, ``NOSUCHINSTANCE`` sentinel,
     and timeout error case in Python, Node.js, C#, and Go so ABI or
     encoding regressions fail immediately.

4. **Preserve explicit error fields**:

   - Returning ``ok=false`` with ``error_message`` per ``SampleRecord``
     prevents silent all-clear summaries when a host times out or
     returns an SNMP error.

Further Reading
---------------

- `ezsnmp_data_logger repository
  <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_
- `ezsnmp repository <https://github.com/carlkidcrypto/ezsnmp>`_
- `More technical posts on carlkidcrypto.github.io
  <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human
   does review this, but we are only human.
