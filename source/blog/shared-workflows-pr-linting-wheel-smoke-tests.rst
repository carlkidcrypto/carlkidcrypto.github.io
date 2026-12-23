.. meta::
   :description: Centralize Python linting, C++ clang-format checks, and cross-platform wheel smoke tests in reusable GitHub Actions workflow_call templates pinned by commit SHA.
   :keywords: shared-workflows, GitHub Actions, ruff, clang-format, wheels, CI/CD, Python, DevOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Automated Linting & Wheel Smoke Tests in CI/CD
   :property=og:description: Centralize Python linting, C++ clang-format checks, and cross-platform wheel smoke tests in reusable GitHub Actions workflow_call templates pinned by commit SHA.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/shared-workflows-pr-linting-wheel-smoke-tests.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Automated Linting & Wheel Smoke Tests in CI/CD
   :name=twitter:description: Centralize Python linting, C++ clang-format checks, and cross-platform wheel smoke tests in reusable GitHub Actions workflow_call templates pinned by commit SHA.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Automated Linting & Wheel Smoke Tests in CI/CD
============================================================

.. note::

   * **Published:** December 12, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `Shared-Workflows` • `Github-Actions` • `Ruff` • `Clang-Format` • `Wheels` • `Ci-Cd`

Maintaining consistent code quality across a multi-repository portfolio
spanning pure Python (``purpleair_api``), C++17 extensions (``ezsnmp``), and
telemetry loggers (``ezsnmp_data_logger``) quickly becomes unsustainable when
every repository duplicates hundreds of lines of CI YAML.

With `shared-workflows <https://github.com/carlkidcrypto/shared-workflows>`_,
pull-request checks for **Python linting**, **C++ formatting**, and **vanilla
wheel smoke tests** live in parameterized ``workflow_call`` templates pinned by
commit SHA.

In this guide, we will examine how to structure reusable PR lint workflows,
enforce ``clang-format`` and ``ruff`` consistently, and validate standalone
binary wheels in clean OS environments before merge.

Why Centralize PR Checks in ``shared-workflows``
================================================

Copy-pasting GitHub Actions workflows across six repositories creates three
recurring failure modes:

1. **Tool Version Drift**:

   - One repository pins ``ruff==0.7.0`` while another uses ``ruff==0.8.2``,
     causing formatting diffs to ping-pong between contributors.

2. **Inconsistent Permissions & Concurrency**:

   - Forgotten ``concurrency`` blocks waste runner minutes on superseded PR
     pushes, while overly broad ``GITHUB_TOKEN`` scopes violate least-privilege
     defaults.

3. **Unverified Binary Wheel Packaging**:

   - Running ``pytest`` against an editable checkout (``pip install -e .``)
     hides missing shared libraries or broken ``MANIFEST.in`` rules that only
     surface when end users install a wheel on a clean machine.

Reusable Python & C++ Lint Workflow (``workflow_call``)
=======================================================

A reusable lint template accepts repository-specific paths as typed
``inputs`` while keeping tool versions, caching, and failure flags uniform.
Notice how ``clang-format`` runs only when ``cpp-source-dir`` is non-empty:

.. code-block:: yaml

    # .github/workflows/reusable_lint.yml in shared-workflows
    name: Reusable Lint & Format

    on:
      workflow_call:
        inputs:
          python-source-dir:
            type: string
            default: "src"
          cpp-source-dir:
            type: string
            default: ""
          python-version:
            type: string
            default: "3.12"

    permissions:
      contents: read

    jobs:
      python-lint:
        runs-on: ubuntu-24.04
        steps:
          - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
          - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
            with:
              python-version: ${{ inputs.python-version }}
          - name: Install Ruff
            run: python -m pip install --no-cache-dir ruff==0.8.2
          - name: Run Ruff lint and format check
            env:
              PYTHON_SOURCE_DIR: ${{ inputs.python-source-dir }}
            run: |
              ruff check "$PYTHON_SOURCE_DIR"
              ruff format --check "$PYTHON_SOURCE_DIR"

      cpp-format:
        if: inputs.cpp-source-dir != ''
        runs-on: ubuntu-24.04
        steps:
          - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
          - name: Install clang-format
            run: sudo apt-get update && sudo apt-get install -y clang-format
          - name: Check C++ formatting
            env:
              CPP_SOURCE_DIR: ${{ inputs.cpp-source-dir }}
            run: |
              find "$CPP_SOURCE_DIR" \
                -type f \( -name "*.cpp" -o -name "*.hpp" -o -name "*.h" \) \
                -exec clang-format --dry-run --Werror {} +

Note that ``reusable_lint.yml`` above is an illustrative combined template
(in `carlkidcrypto/shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_, Python and C++
formatting live in separate ``reusable_python_black.yml`` and
``reusable_clang_format.yml`` workflows). Once published in your own shared
workflows repository, caller repositories invoke the template with a minimal
PR trigger, pinning the full 40-character commit SHA for supply-chain
immutability:

.. code-block:: yaml

    # .github/workflows/pr_checks.yml in a caller repository
    name: PR Quality Checks

    on:
      pull_request:
        branches: [main]

    concurrency:
      group: pr-${{ github.workflow }}-${{ github.ref }}
      cancel-in-progress: true

    permissions:
      contents: read

    jobs:
      lint:
        # Pin your shared-workflows repo to an immutable 40-char commit SHA
        uses: <your-org>/shared-workflows/.github/workflows/reusable_lint.yml@<40-char-commit-sha>
        with:
          python-source-dir: "ezsnmp"
          cpp-source-dir: "ezsnmp/src"

Cross-Platform Wheel Smoke Tests
================================

Passing unit tests inside a build container does not guarantee that a built
wheel installs cleanly on a fresh Linux, macOS, or Windows host. An
illustrative PR-artifact smoke-test template (shown below) downloads the built
``.whl`` artifact, creates an isolated virtual environment, and runs a
zero-dependency import and metadata check. (In `carlkidcrypto/shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_, the production
``reusable_wheel_integration.yml`` workflow extends this pattern by installing
published PyPI or TestPyPI wheels and running ``verify_wheel_install.py``
across vanilla OS runners and Debian Docker containers.)

.. code-block:: yaml

    # .github/workflows/reusable_wheel_smoke_test.yml
    name: Reusable Wheel Smoke Test

    on:
      workflow_call:
        inputs:
          package-name:
            type: string
            required: true
          import-name:
            type: string
            required: true
          artifact-name:
            type: string
            default: "dist-wheels"

    permissions:
      contents: read

    jobs:
      smoke-test:
        strategy:
          fail-fast: false
          matrix:
            os: [ubuntu-24.04, macos-15, windows-2025]
        runs-on: ${{ matrix.os }}
        steps:
          - name: Download built wheels
            uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
            with:
              name: ${{ inputs.artifact-name }}
              path: dist/

          - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
            with:
              python-version: "3.12"

          - name: Install wheel and verify import
            shell: bash
            env:
              PACKAGE_NAME: ${{ inputs.package-name }}
              IMPORT_NAME: ${{ inputs.import-name }}
            run: |
              python -m venv .smoke-venv
              if [ -f ".smoke-venv/Scripts/activate" ]; then
                source .smoke-venv/Scripts/activate
              else
                source .smoke-venv/bin/activate
              fi
              python -m pip install --no-index --find-links=dist/ \
                "$PACKAGE_NAME"
              python - << 'EOF'
              import importlib
              import importlib.metadata as meta
              import os

              import_name = os.environ["IMPORT_NAME"]
              package_name = os.environ["PACKAGE_NAME"]
              mod = importlib.import_module(import_name)
              ver = meta.version(package_name)
              print(f"Verified {mod.__name__}=={ver}")
              EOF

Notice two critical details in the smoke test step:

1. **Offline ``--no-index`` Resolution**:

   - Passing ``--no-index --find-links=dist/`` ensures ``pip`` installs the
     exact PR wheel artifact rather than silently falling back to PyPI.

2. **Cross-Platform Shell Normalization**:

   - Setting ``shell: bash`` lets the same virtual-environment activation
     check run cleanly on ``ubuntu-24.04``, ``macos-15``, and ``windows-2025``
     via Git Bash.

Best Practices for Multi-Repo Governance
========================================

1. **Pin by Full 40-Character Commit SHA**:

   - Always reference external reusable workflows by commit SHA rather than
     ``@main`` or mutable tags, and let Dependabot group ``github-actions``
     bumps into a single weekly PR.

2. **Keep ``workflow_call`` Permissions Minimal**:

   - Declare ``permissions: contents: read`` at the workflow level and elevate
     ``id-token: write`` or ``security-events: write`` only on the specific
     publish or SARIF upload job that requires it.

3. **Combine Fast Lint Gates with ``fail-fast: false``**:

   - Run ``ruff`` and ``clang-format`` first so style failures fail in under
     30 seconds, while keeping ``fail-fast: false`` on OS wheel matrices so
     macOS or Windows packaging regressions are never masked by Linux.

Summary & What's Next
=====================

Centralizing ``ruff``, ``clang-format``, and ``--no-index`` wheel smoke tests
in `shared-workflows <https://github.com/carlkidcrypto/shared-workflows>`_
eliminates CI drift across Python and C++17 repositories while catching
packaging issues before release.

In our next post, we will rotate back to `purpleair_api
<https://github.com/carlkidcrypto/purpleair_api>`_, exploring how to build
reusable spatial grid aggregators and sensor coverage audits across regional
monitoring networks.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
