.. meta::
   :description: Speed up C++17 and Net-SNMP 5.10 builds across Linux, macOS, and Windows GitHub Actions runners using deterministic cache keys, least-privilege reusable workflows, and SHA-pinned actions.
   :keywords: shared-workflows, GitHub Actions, Caching, C++17, Net-SNMP 5.10, Self-Hosted Runners, CI/CD, Python, ezsnmp, Networking, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: shared-workflows: Self-Hosted & OS Matrix Caching Strategies
   :property=og:description: Speed up C++17 and Net-SNMP 5.10 builds across Linux, macOS, and Windows GitHub Actions runners using deterministic cache keys, least-privilege reusable workflows, and SHA-pinned actions.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/shared-workflows-matrix-caching-strategies.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: shared-workflows: Self-Hosted & OS Matrix Caching Strategies
   :name=twitter:description: Speed up C++17 and Net-SNMP 5.10 builds across Linux, macOS, and Windows GitHub Actions runners using deterministic cache keys, least-privilege reusable workflows, and SHA-pinned actions.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
shared-workflows: Self-Hosted & OS Matrix Caching Strategies
============================================================

.. note::

   * **Published:** December 30, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `shared-workflows` • `GitHub Actions` • `Caching` • `C++17` • `Net-SNMP 5.10` • `Self-Hosted Runners` • `CI/CD`

Compiling C++17 Python extensions and native libraries like Net-SNMP
5.10 from scratch on every pull request turns a two-minute CI check into
a fifteen-minute bottleneck. Across a matrix of Linux, macOS, and
Windows runners—especially when mixing GitHub-hosted and self-hosted
machines—careless cache keys either miss constantly or silently serve
ABI-incompatible object files.

In this guide, we'll walk through **illustrative** reusable workflow
patterns inspired by `shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_. Copy and adapt
these templates into your own repository's ``.github/workflows/``
directory to build deterministic, cross-OS caches with least-privilege
permissions and immutable 40-character commit SHA pinning.

Why Cross-OS Native Caches Fail
-------------------------------

Naive cache keys like ``key: ${{ runner.os }}-build`` break down on
real C++17 toolchains for three reasons:

* **Missing architecture and libc axes**: ``runner.os`` is ``Linux`` on
  both ``x64`` glibc and ``arm64`` musl runners—restoring one onto the
  other produces instant linker failures.
* **Compiler and dependency drift**: Upgrading GCC, Clang, MSVC,
  OpenSSL, or Net-SNMP 5.10 invalidates object ABIs even when your
  repository files did not change.
* **Shared disk contention on self-hosted runners**: Ephemeral hosted
  runners start clean, whereas self-hosted runners reuse disk state
  across jobs and need explicit cache-directory isolation per job or
  branch ref.

Anatomy of a Deterministic Cache Key
------------------------------------

Every native build cache key should encode the exact tuple that changes
binary compatibility:

.. code-block:: text

   <prefix>-<os>-<arch>-<libc>-<compiler>-<dep-version>-<openssl-abi>-<lockfile-hash>

For example:

.. code-block:: text

   netsnmp510-Linux-X64-glibc-gcc13-openssl3.0-py3.13-<sha256-of-build-config>

Notice the distinction between exact keys and ``restore-keys``:

* For **compiled dependency prefixes** (like Net-SNMP 5.10 headers and
  static archives), require an **exact key match** or rebuild cleanly.
  Never fall back to a stale prefix from a different OpenSSL version.
* For **compiler object caches** (like ``ccache`` or ``sccache``),
  broad ``restore-keys`` are safe because the tool hashes each
  translation unit's preprocessed source and compiler flags.

Illustrative Reusable Caching Workflow
--------------------------------------

The template below is an **illustrative example** showing how to
parameterize OS-specific cache setup in a single ``workflow_call``
file. Replace the example 40-character commit SHAs with verified SHAs
from your own security review before adopting it.

.. code-block:: yaml

   # Illustrative template: publish in your own repository under
   # .github/workflows/native-build-cache.yml
   name: Native Build with Deterministic Cache

   on:
     workflow_call:
       inputs:
         runner_label:
           required: true
           type: string
         netsnmp_version:
           required: false
           type: string
           default: "5.10"
         compiler_tag:
           required: true
           type: string
         is_self_hosted:
           required: false
           type: boolean
           default: false
         self_hosted_cache_base:
           required: false
           type: string
           default: "/var/cache/actions-runner"

   permissions:
     contents: read

   jobs:
     build:
       runs-on: ${{ inputs.runner_label }}
       env:
         CCACHE_BASEDIR: ${{ github.workspace }}
         CCACHE_MAXSIZE: "500M"

       steps:
         - name: Checkout repository
           uses: actions/checkout@<40-char-verified-sha>
           with:
             persist-credentials: false

         - name: Resolve cache paths and ABI tags
           id: abi
           shell: bash
           env:
             IS_SELF_HOSTED: ${{ inputs.is_self_hosted }}
             SELF_HOSTED_CACHE_BASE: ${{ inputs.self_hosted_cache_base }}
             NETSNMP_VERSION: ${{ inputs.netsnmp_version }}
             COMPILER_TAG: ${{ inputs.compiler_tag }}
             NETSNMP_CONFIG_HASH: ${{ hashFiles('build_utils.py', 'scripts/*netsnmp*') }}
           run: |
             set -euo pipefail
             if [[ "${RUNNER_OS}" == "Linux" ]]; then
               if ldd --version 2>&1 | grep -qi musl; then
                 LIBC_TAG="musl"
               else
                 LIBC_TAG="glibc"
               fi
             elif [[ "${RUNNER_OS}" == "macOS" ]]; then
               LIBC_TAG="darwin"
             else
               LIBC_TAG="msvc"
             fi

             if command -v openssl >/dev/null 2>&1; then
               OPENSSL_ABI="$(openssl version | awk '{print $2}' | cut -d. -f1-2)"
             else
               OPENSSL_ABI="unknown"
             fi
             OPENSSL_ABI="${OPENSSL_ABI:-unknown}"

             # Validate caller-controlled inputs before constructing paths
             for val in "${NETSNMP_VERSION}" "${COMPILER_TAG}"; do
               if [[ ! "${val}" =~ ^[A-Za-z0-9._-]+$ ]] || [[ "${val}" == "." ]] || [[ "${val}" == ".." ]] || [[ "${val}" == *".."* ]]; then
                 echo "Invalid path token: ${val}" >&2
                 exit 1
               fi
             done
             if [[ "${RUNNER_OS}" == "Windows" ]]; then
               if [[ "${SELF_HOSTED_CACHE_BASE}" == "/var/cache/actions-runner" ]]; then
                 SELF_HOSTED_CACHE_BASE="C:/actions-runner-cache"
               fi
               if [[ "${SELF_HOSTED_CACHE_BASE}" != "C:/actions-runner-cache" && "${SELF_HOSTED_CACHE_BASE}" != "C:/actions-runner-cache/"* && "${SELF_HOSTED_CACHE_BASE}" != "/c/actions-runner-cache" && "${SELF_HOSTED_CACHE_BASE}" != "/c/actions-runner-cache/"* ]] || [[ "${SELF_HOSTED_CACHE_BASE}" == *".."* ]]; then
                 echo "Invalid Windows self_hosted_cache_base: ${SELF_HOSTED_CACHE_BASE}" >&2
                 exit 1
               fi
               COMPILER_CACHE_TOOL="sccache"
             else
               if [[ "${SELF_HOSTED_CACHE_BASE}" != "/var/cache/actions-runner" && "${SELF_HOSTED_CACHE_BASE}" != "/var/cache/actions-runner/"* ]] || [[ "${SELF_HOSTED_CACHE_BASE}" == *".."* ]]; then
                 echo "Invalid self_hosted_cache_base: ${SELF_HOSTED_CACHE_BASE}" >&2
                 exit 1
               fi
               COMPILER_CACHE_TOOL="ccache"
             fi

             # Collision-free ref hash (distinguishes refs/heads/main vs refs/tags/main and feature/foo vs feature_foo)
             REF_HASH="$(printf '%s' "${GITHUB_REF}" | sha256sum | cut -c1-16)"

             # Only reuse persistent host cache on trusted/protected refs, scoped by repo & ref hash
             if [[ "${IS_SELF_HOSTED}" == "true" && "${GITHUB_EVENT_NAME}" != "pull_request" ]]; then
               CACHE_ROOT="${SELF_HOSTED_CACHE_BASE}/${GITHUB_REPOSITORY}/ref-${REF_HASH}/${RUNNER_OS}-${RUNNER_ARCH}-${LIBC_TAG}/${GITHUB_JOB}"
             else
               CACHE_ROOT="${GITHUB_WORKSPACE}/.cache"
             fi
             COMPILER_CACHE_DIR="${CACHE_ROOT}/${COMPILER_CACHE_TOOL}"
             NETSNMP_PREFIX="${CACHE_ROOT}/netsnmp-${NETSNMP_VERSION}-${COMPILER_TAG}-openssl-${OPENSSL_ABI}-${NETSNMP_CONFIG_HASH:-none}"
             mkdir -p "${COMPILER_CACHE_DIR}" "$(dirname "${NETSNMP_PREFIX}")"

             {
               echo "CACHE_ROOT=${CACHE_ROOT}"
               echo "COMPILER_CACHE_DIR=${COMPILER_CACHE_DIR}"
               echo "CCACHE_DIR=${CACHE_ROOT}/ccache"
               echo "SCCACHE_DIR=${CACHE_ROOT}/sccache"
               echo "NETSNMP_PREFIX=${NETSNMP_PREFIX}"
             } >> "${GITHUB_ENV}"
             {
               echo "libc_tag=${LIBC_TAG}"
               echo "openssl_abi=${OPENSSL_ABI}"
             } >> "${GITHUB_OUTPUT}"

         - name: Restore compiler cache (ccache/sccache) for C++17 objects
           if: ${{ !inputs.is_self_hosted }}
           uses: actions/cache@<40-char-verified-sha>
           with:
             path: ${{ env.COMPILER_CACHE_DIR }}
             key: ccache-${{ runner.os }}-${{ runner.arch }}-${{ steps.abi.outputs.libc_tag }}-${{ inputs.compiler_tag }}-netsnmp-${{ inputs.netsnmp_version }}-${{ hashFiles('setup.py', 'pyproject.toml') }}
             restore-keys: |
               ccache-${{ runner.os }}-${{ runner.arch }}-${{ steps.abi.outputs.libc_tag }}-${{ inputs.compiler_tag }}-

         - name: Restore Net-SNMP prefix (exact match only)
           id: netsnmp_cache
           if: ${{ !inputs.is_self_hosted }}
           uses: actions/cache@<40-char-verified-sha>
           with:
             path: ${{ env.NETSNMP_PREFIX }}
             key: netsnmp-${{ inputs.netsnmp_version }}-${{ runner.os }}-${{ runner.arch }}-${{ steps.abi.outputs.libc_tag }}-${{ inputs.compiler_tag }}-openssl-${{ steps.abi.outputs.openssl_abi }}-${{ hashFiles('build_utils.py', 'scripts/*netsnmp*') }}

         - name: Build Net-SNMP prefix on cache miss (Linux/macOS)
           if: ${{ runner.os != 'Windows' && steps.netsnmp_cache.outputs.cache-hit != 'true' }}
           shell: bash
           env:
             NETSNMP_VERSION: ${{ inputs.netsnmp_version }}
           run: |
             if [[ ! -f "${NETSNMP_PREFIX}/lib/libnetsnmp.a" ]]; then
               STAGING_PREFIX="${NETSNMP_PREFIX}.tmp.${GITHUB_RUN_ID}.${GITHUB_RUN_ATTEMPT}"
               trap 'rm -rf "${STAGING_PREFIX}"' EXIT
               ./scripts/build_netsnmp.sh --version "${NETSNMP_VERSION}" --prefix "${STAGING_PREFIX}"
               # Atomically publish into the shared prefix (concurrent winners keep theirs)
               mv -n "${STAGING_PREFIX}" "${NETSNMP_PREFIX}" 2>/dev/null || true
               rm -rf "${STAGING_PREFIX}"
               trap - EXIT
             fi

         - name: Build Net-SNMP prefix on cache miss (Windows MSVC)
           if: ${{ runner.os == 'Windows' && steps.netsnmp_cache.outputs.cache-hit != 'true' }}
           shell: pwsh
           env:
             NETSNMP_VERSION: ${{ inputs.netsnmp_version }}
           run: |
             if (-not (Test-Path "$env:NETSNMP_PREFIX\lib\netsnmp.lib")) {
               $staging = "$env:NETSNMP_PREFIX.tmp.$env:GITHUB_RUN_ID.$env:GITHUB_RUN_ATTEMPT"
               try {
                 .\scripts\prepare_windows_netsnmp.ps1 -Version $env:NETSNMP_VERSION -Prefix $staging
                 if (-not (Test-Path $env:NETSNMP_PREFIX)) {
                   Move-Item -Path $staging -Destination $env:NETSNMP_PREFIX
                 }
               } finally {
                 if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
               }
             }

         - name: Build C++17 extension with ccache (Linux/macOS)
           if: ${{ runner.os != 'Windows' }}
           shell: bash
           env:
             RUNNER_LABEL: ${{ inputs.runner_label }}
           run: |
             echo "Using runner=${RUNNER_LABEL}"
             echo "CACHE_ROOT=${CACHE_ROOT}"
             echo "CCACHE_DIR=${CCACHE_DIR}"
             CXX="ccache c++" PKG_CONFIG_PATH="${NETSNMP_PREFIX}/lib/pkgconfig" pip install --no-build-isolation --editable .
             ccache --show-stats

         - name: Build C++17 extension with sccache (Windows MSVC)
           if: ${{ runner.os == 'Windows' }}
           shell: pwsh
           run: |
             $env:CMAKE_C_COMPILER_LAUNCHER = "sccache"
             $env:CMAKE_CXX_COMPILER_LAUNCHER = "sccache"
             $env:EZSNMP_NETSNMP_INCLUDE_DIR = "$env:NETSNMP_PREFIX\include"
             $env:EZSNMP_NETSNMP_LIB_DIR = "$env:NETSNMP_PREFIX\lib"
             pip install --no-build-isolation --editable .
             sccache --show-stats

Note on tag immutability: never treat floating major tags (such as
``@v4``) as immutable. Pin third-party actions to full 40-character
commit SHAs whenever you enforce supply-chain immutability.

Self-Hosted vs. Hosted Runner Comparison
----------------------------------------

.. list-table:: Caching Strategy by Runner Type
   :header-rows: 1
   :widths: 22 26 26 26

   * - Dimension
     - GitHub-Hosted Runners
     - Self-Hosted Runners
     - Recommended Rule
   * - Disk lifetime
     - Ephemeral per job
     - Persistent across jobs
     - Isolate temp dirs per run
   * - ``ccache`` storage
     - ``actions/cache`` restore/save
     - Local NVMe directory
     - Skip upload/download overhead
   * - Parallel jobs
     - Isolated VM per matrix entry
     - May share host filesystem
     - Scope ``CACHE_ROOT`` by job/arch
   * - Stale artifact risk
     - Bounded by cache key
     - High if ``build/`` persists
     - Clean ``build/`` before configure

On **self-hosted runners**, uploading a 500 MB ``ccache`` tarball over
the WAN to GitHub's cache service often takes longer than reading it
directly from local NVMe. Pointing ``CCACHE_DIR`` at a persistent,
architecture-scoped host directory avoids network round-trips while
keeping ``actions/cache`` strictly for clean ephemeral runners.

Practical Checklist for Matrix Caching
--------------------------------------

1. **Validate YAML before pushing**:

   - Run ``actionlint`` locally and in CI to catch invalid expressions,
     missing inputs, or unquoted matrix keys early.

2. **Separate read-only PR jobs from cache writers**:

   - Remember that PRs from forks can read base-branch caches but cannot
     write back to them. Keep cache keys readable from ``main`` so
     external contributors still benefit from warm builds.

3. **Include compiler version in keys**:

   - When runners auto-update Xcode, Homebrew, or Visual Studio Build
     Tools, include the resolved compiler version in ``compiler_tag``
     so stale objects are never linked against a newer standard library.

4. **Measure hit rates explicitly**:

   - Print ``ccache --show-stats`` at the end of every build job so
     silent cache misses (caused by accidental timestamp or path drift)
     show up immediately in logs.

Further Reading
---------------

- `shared-workflows repository
  <https://github.com/carlkidcrypto/shared-workflows>`_
- `More technical posts on carlkidcrypto.github.io
  <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human
   does review this, but we are only human.
