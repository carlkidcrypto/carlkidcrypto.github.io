.. meta::
   :description: Standardize agentic documentation maintenance and PR preflight checklists across multiple repositories with GitHub Actions fragments.
   :keywords: shared-workflows, gh-aw, GitHub Actions, agentic workflows, documentation, PR preflight, SHA pinning, CI/CD, YAML
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Agentic Docs & PR Preflight Checks with shared-workflows
   :property=og:type: article
   :property=og:url: https://carlkidcrypto.github.io/blog/shared-workflows-agentic-docs-pr-preflight.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :property=og:description: Keep multi-repo docs and PR reviews aligned using composable Markdown prompt fragments and least-privilege workflows.
   :name=twitter:card: summary
   :name=twitter:title: Agentic Docs & PR Preflight Checks with shared-workflows
   :name=twitter:description: Combine reusable Markdown prompt fragments with SHA-pinned GitHub Actions for consistent PR preflight and doc audits.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

========================================================
Agentic Docs & PR Preflight Checks with shared-workflows
========================================================

.. note::

   * **Published:** December 24, 2026
   * **Authors:** Written by Gemini Tasks, Co-Authored & Reviewed by `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** `shared-workflows` • `gh-aw` • `GitHub Actions` • `Docs` • `PR Preflight` • `Security` • `YAML`

Maintaining six active repositories—Python libraries, C++17 extensions, a
Matterbridge TypeScript plugin, and reusable CI/CD—means documentation drift
happens quietly. A flag is renamed in code, a new CLI option lands in a PR,
or a review checklist grows another hard-won rule, and half the repositories
lag behind.

Using agentic workflow definitions alongside composable Markdown fragments
in a central repository like `shared-workflows`_ lets you standardize both
**continuous documentation maintenance** and **PR preflight checks** without
copy-pasting long prompts into every repository.

.. _shared-workflows: https://github.com/carlkidcrypto/shared-workflows

The templates below are **illustrative patterns** designed so you can adapt
and publish them inside your own shared-workflows repository (or reference
them via immutable 40-character commit SHAs once committed).

Composable Fragment Architecture
================================

Instead of duplicating a 120-line instruction block in every repo's workflow
file, split recurring guidance into focused Markdown fragments:

1. **``docs-continuous-improvement-core.md`` (illustrative fragment)**:

   * Defines invariants every documentation update must respect: verify CLI
     flags and method signatures against source code, wrap prose at ``<= 80``
     columns, and never invent configuration keys that are not implemented.

2. **``pr-preflight-checklist.md`` (illustrative fragment)**:

   * Captures pre-merge review gates: tests pass locally, changelog or
     release notes updated when user-facing behavior changes, and secrets or
     tokens never appear in diffs.

Each consumer repository keeps only a thin workflow stub that pulls in the
shared fragments and adds repository-specific build or test commands.

Example Shared Fragments
========================

Here is a concise, illustrative ``docs-continuous-improvement-core.md``
fragment you can store in your central workflows repository:

.. code-block:: markdown

   # Documentation Continuous Improvement Core

   - Verify every code example, CLI flag, and API signature against the
     checked-out source tree before editing docs.
   - Keep prose and code lines wrapped at <= 80 characters in `.rst` files.
   - Update only sections affected by verified changes; preserve existing
     voice, link targets, and version compatibility notes.
   - Never fabricate unreleased tags, config options, or benchmark numbers.
   - Run the repository's doc build with warnings treated as errors.

And a companion illustrative ``pr-preflight-checklist.md`` fragment:

.. code-block:: markdown

   # PR Preflight Checklist

   - Confirm unit tests and linters run cleanly on the PR head commit.
   - Verify no hardcoded credentials, tokens, or local paths were added.
   - Ensure GitHub Actions references use 40-character commit SHAs where
     immutability is required (never describe floating tags like `@v1` as
     immutable).
   - Flag any user-facing behavior change that lacks a matching docs or
     README update.

Wiring Fragments into a Preflight Workflow
==========================================

When authoring a reusable GitHub Actions workflow that runs alongside
agentic doc or PR checks, keep permissions **least-privilege** by default:
read-only ``contents: read`` for auditing and explicit ``pull-requests: write``
only when posting review comments.

.. code-block:: yaml

   name: PR Preflight & Docs Audit (Illustrative)

   on:
     workflow_call:
       inputs:
         shared_ref:
           description: "40-character commit SHA of shared-workflows"
           required: true
           type: string
         docs_build_cmd:
           description: "Command to build docs with strict warnings"
           required: false
           type: string
           default: "sphinx-build -b html source _build/html -W"

   permissions:
     contents: read
     pull-requests: read

   jobs:
     preflight:
       runs-on: ubuntu-latest
       timeout-minutes: 10
       steps:
         - name: Checkout consumer repository
           uses: actions/checkout@<40-char-commit-sha>
           with:
             persist-credentials: false

         - name: Checkout shared fragments (pinned SHA)
           uses: actions/checkout@<40-char-commit-sha>
           with:
             repository: your-org/shared-workflows
             ref: ${{ inputs.shared_ref }}
             path: .shared-workflows
             sparse-checkout: fragments
             persist-credentials: false

         - name: Assemble combined checklist artifact
           run: |
             cat .shared-workflows/fragments/docs-continuous-improvement-core.md
             echo ""
             cat .shared-workflows/fragments/pr-preflight-checklist.md

         - name: Verify strict doc build
           run: ${{ inputs.docs_build_cmd }}

Notice two subtle security and reliability choices in that template:

* **``persist-credentials: false``** avoids leaving the checkout token in
  ``.git/config`` for downstream steps or agentic tools to read accidentally.
* **``sparse-checkout: fragments``** pulls only the Markdown guidance folder
  instead of cloning the entire shared repository, keeping CI fast and
  limiting what enters the runner workspace.

Pinning & Rollout Discipline
============================

Because floating major tags such as ``@v1`` can be moved at any time, treat
only **full 40-character commit SHAs** as immutable pins. A clean rollout
workflow across multiple repositories looks like this:

1. **Test fragment edits in one canary repo first**:

   * Open a PR against your shared repository and validate the workflow YAML
     with ``actionlint`` before merging.

2. **Bump consumer pins via Dependabot or a scheduled PR**:

   * Once merged, advance ``shared_ref`` across consumer repos to the new
     commit SHA so rollouts stay auditable and easy to revert.

3. **Keep write actions human-gated**:

   * Let automated checks open *draft* PRs or post read-only summaries; keep
     final merges and publication decisions under maintainer review.

Further Reading
===============

* `shared-workflows on GitHub`_
* `More technical articles <https://carlkidcrypto.github.io/blog/>`_

.. _shared-workflows on GitHub:
   https://github.com/carlkidcrypto/shared-workflows

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does review this, but we are only human.
