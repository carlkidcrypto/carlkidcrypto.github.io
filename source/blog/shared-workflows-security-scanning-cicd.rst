.. meta::
   :description: Centralize CodeQL static analysis, pip-audit, Bandit, and npm audit in reusable GitHub Actions workflows with least-privilege SARIF uploads and Dependabot grouping.
   :keywords: GitHub Actions, Security, CodeQL, pip-audit, Bandit, Dependabot, shared-workflows, DevSecOps
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Automated Security Scanning Across Multi-Repo GitHub Actions
   :property=og:description: Centralize CodeQL static analysis, pip-audit, Bandit, and npm audit in reusable GitHub Actions workflows with least-privilege SARIF uploads and Dependabot grouping.
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/shared-workflows-security-scanning-cicd.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Automated Security Scanning Across Multi-Repo GitHub Actions
   :name=twitter:description: Centralize CodeQL static analysis, pip-audit, Bandit, and npm audit in reusable GitHub Actions workflows with least-privilege SARIF uploads and Dependabot grouping.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

============================================================
Automated Security Scanning Across Multi-Repo GitHub Actions
============================================================

.. note::

   * **Published:** December 6, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 7 minutes
   * **Tags:** `GitHub-Actions` • `Security` • `CodeQL` • `pip-audit` • `Dependabot` • `shared-workflows`

Securing one open source repository with static analysis and dependency
auditing is straightforward. Maintaining consistent security gates across six
active repositories—spanning C++17 extensions (`ezsnmp
<https://github.com/carlkidcrypto/ezsnmp>`_), Python telemetry pipelines
(`purpleair_api <https://github.com/carlkidcrypto/purpleair_api>`_,
`ezsnmp_data_logger <https://github.com/carlkidcrypto/ezsnmp_data_logger>`_),
and TypeScript smart home plugins (`purpleair-matterbridge
<https://github.com/carlkidcrypto/purpleair-matterbridge>`_)—requires
centralized automation.

If every repository maintains its own bespoke security YAML, upgrading
``github/codeql-action`` or adding ``pip-audit`` checks turns into repetitive
busywork, and new repositories often ship without vulnerability scanning.

By centralizing reusable security workflows inside `shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_, every project inherits
automated CodeQL static analysis, Python ``pip-audit``/Bandit checks, and
Node.js dependency audits from a single versioned template.

In this tutorial, we will build a reusable security scanning workflow using
``workflow_call``, configure least-privilege SARIF uploads, and pair shared
CI checks with Dependabot auto-grouping.

Reusable Python & Node.js Security Workflow
===========================================

Following the ``reusable_*.yml`` convention in ``shared-workflows``, store a
shared security pipeline in
``.github/workflows/reusable_security_scan.yml``. Parameterize the target
language and Python source path so downstream repositories can opt into
Python, JavaScript/TypeScript, or C++ CodeQL scanning with minimal inputs:

.. code-block:: yaml

    name: Reusable Security Scan

    on:
      workflow_call:
        inputs:
          language:
            description: "CodeQL language (python, javascript-typescript, c-cpp)"
            required: true
            type: string
          python-source-dir:
            description: "Python package directory to scan with Bandit"
            required: false
            type: string
            default: "."
          run-pip-audit:
            description: "Run pip-audit on Python dependencies"
            required: false
            type: boolean
            default: false
          run-npm-audit:
            description: "Run npm audit on Node.js lockfile"
            required: false
            type: boolean
            default: false

    jobs:
      codeql:
        runs-on: ubuntu-latest
        permissions:
          actions: read
          contents: read
          security-events: write

        steps:
          - name: Checkout repository
            uses: actions/checkout@v4

          - name: Initialize CodeQL
            uses: github/codeql-action/init@v3
            with:
              languages: ${{ inputs.language }}

          - name: Autobuild (for compiled languages)
            if: inputs.language == 'c-cpp'
            uses: github/codeql-action/autobuild@v3

          - name: Perform CodeQL Analysis
            uses: github/codeql-action/analyze@v3
            with:
              category: "/language:${{ inputs.language }}"

      dependency-audit:
        runs-on: ubuntu-latest
        permissions:
          contents: read
        steps:
          - name: Checkout repository
            uses: actions/checkout@v4

          - name: Set up Python for pip-audit
            if: inputs.run-pip-audit
            uses: actions/setup-python@v5
            with:
              python-version: "3.12"

          - name: Run pip-audit & Bandit
            if: inputs.run-pip-audit
            run: |
              pip install --upgrade pip pip-audit bandit
              pip install -e .
              pip-audit --strict
              bandit -r "${{ inputs.python-source-dir }}" -ll

          - name: Run npm audit
            if: inputs.run-npm-audit
            run: npm audit --audit-level=high

Notice ``security-events: write`` is granted *only* to the ``codeql`` job so
CodeQL can upload SARIF findings to GitHub's Security tab, while
``dependency-audit`` retains strict ``contents: read`` permissions.

Calling the Security Workflow from Downstream Repos
===================================================

In a Python repository such as ``ezsnmp_data_logger`` or ``purpleair_api``,
invoke the shared security workflow—pinned to an immutable 40-character commit
SHA—on pushes to ``main``, pull requests, and a weekly Monday cron schedule
(so newly disclosed CVEs are caught even when no code commits occur):

.. code-block:: yaml

    name: Security

    on:
      push:
        branches: [main]
      pull_request:
        branches: [main]
      schedule:
        - cron: "0 12 * * 1"

    permissions:
      contents: read

    jobs:
      security:
        permissions:
          actions: read
          contents: read
          security-events: write
        uses: carlkidcrypto/shared-workflows/.github/workflows/reusable_security_scan.yml@<40-char-commit-sha>
        with:
          language: "python"
          python-source-dir: "purpleair_api"
          run-pip-audit: true

Pairing Shared Scans with Dependabot Grouping
=============================================

Automated scanning catches vulnerable packages, while **Dependabot** keeps
lockfiles patched proactively. In ``.github/dependabot.yml``, group minor and
patch updates to avoid PR fatigue:

.. code-block:: yaml

    version: 2
    updates:
      - package-ecosystem: "pip"
        directory: "/"
        schedule:
          interval: "weekly"
        groups:
          python-dependencies:
            patterns: ["*"]
            update-types: ["minor", "patch"]

      - package-ecosystem: "github-actions"
        directory: "/"
        schedule:
          interval: "weekly"

Best Practices for Multi-Repo DevSecOps
=======================================

1. **Schedule Weekly Cron Scans**:

   - Static PR checks only run when code changes. A weekly ``schedule`` trigger
     surfaces newly published CVEs in existing pinned dependencies.

2. **Pin Third-Party Actions to Full Commit SHAs**:

   - Inside ``shared-workflows``, pin external actions (such as
     ``github/codeql-action``) to immutable 40-character commit SHAs and let
     Dependabot bump them across all caller repos at once.

3. **Separate Advisory Warnings from Hard Failures**:

   - Use ``bandit -ll`` (medium/high severity) and ``npm audit
     --audit-level=high`` so low-noise informational notices do not block
     urgent bugfix PRs.

Summary & What's Next
=====================

Centralizing CodeQL, ``pip-audit``, Bandit, and ``npm audit`` inside
`shared-workflows <https://github.com/carlkidcrypto/shared-workflows>`_
guarantees uniform DevSecOps coverage across Python, C++, and TypeScript
projects with minimal per-repo YAML.

In our next blog post, we will rotate back to `purpleair_api
<https://github.com/carlkidcrypto/purpleair_api>`_, exploring how to build
custom US EPA and wildfire smoke calibration pipelines directly on ``cf=1``
and ``atm`` telemetry fields.

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
