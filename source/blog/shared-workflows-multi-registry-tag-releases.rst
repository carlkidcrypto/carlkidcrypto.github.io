.. meta::
   :description: Orchestrate PyPI, npm, NuGet, and Homebrew releases from one
      Git tag using reusable GitHub Actions workflows, OIDC auth, and
      git-chglog release notes.
   :keywords: shared-workflows, GitHub Actions, workflow_call, OIDC, PyPI, npm,
      NuGet, Homebrew, git-chglog, release automation
   :author: Carlos Santos (@carlkidcrypto)
   :property=og:title: Coordinating Multi-Registry Releases from One Tag
   :property=og:description: Orchestrate PyPI, npm, NuGet, and Homebrew
      releases from one Git tag using reusable GitHub Actions workflows, OIDC
      auth, and git-chglog release notes.
   :property=og:type: article
   :property=og:url:
      https://carlkidcrypto.github.io/blog/shared-workflows-multi-registry-tag-releases.html
   :property=og:image: https://carlkidcrypto.github.io/_static/logo.png
   :name=twitter:card: summary
   :name=twitter:title: Coordinating Multi-Registry Releases from One Tag
   :name=twitter:description: Orchestrate PyPI, npm, NuGet, and Homebrew
      releases from one Git tag using reusable GitHub Actions workflows, OIDC
      auth, and git-chglog release notes.
   :name=twitter:image: https://carlkidcrypto.github.io/_static/logo.png

=================================================
Coordinating Multi-Registry Releases from One Tag
=================================================

.. note::

   * **Published:** December 18, 2026
   * **Authors:** Written by Gemini Tasks AI, Co-Authored & Reviewed by
     `Carlos Santos (@carlkidcrypto) <https://github.com/carlkidcrypto>`_
   * **Estimated Reading Time:** 8 minutes
   * **Tags:** ``shared-workflows`` • ``GitHub Actions`` • ``OIDC`` •
     ``Release Engineering``

Why Fan Out from a Single Release Tag?
======================================

When a project ships across multiple language ecosystems—for example, Python
wheels on **PyPI**, N-API bindings on **npm**, .NET assemblies on **NuGet**,
and CLI formulas in **Homebrew**—pushing separate manual tags per registry
invites version drift. Users end up installing ``2026.12.18`` from PyPI while
Homebrew or npm lags behind on an older build.

With reusable GitHub Actions workflows modeled after
`carlkidcrypto/shared-workflows
<https://github.com/carlkidcrypto/shared-workflows>`_, a single pushed tag
(such as ``v2026.12.18``) can act as the authoritative release trigger:

1. **Validate once**:

   Verify that the tag format matches your package manifests before any
   registry upload runs.

2. **Publish in parallel**:

   Fan out independent jobs for PyPI, npm, and NuGet using short-lived OpenID
   Connect (OIDC) credentials and GitHub Environments.

3. **Draft release notes and update Homebrew**:

   Generate structured changelog notes with ``git-chglog`` and update the
   Homebrew tap formula only after upstream source/binary artifacts exist.

Architecture & Security Boundaries
==================================

A key principle of multi-registry CI/CD is **least-privilege job isolation**.
Never grant ``contents: write`` or ``id-token: write`` at the top level of the
workflow. Instead, set ``permissions: contents: read`` globally and elevate
only the specific job that needs it.

Also remember an important supply-chain distinction: floating major tags like
``@v1`` are mutable pointers, **not** immutable pins. For production release
workflows, pin third-party actions and reusable workflows to full 40-character
commit SHAs (shown below with placeholder SHAs you should replace with real
verified commits from your own repository).

.. code-block:: text

   git push origin v2026.12.18
                |
                v
        [validate-tag job]
        (contents: read)
        /      |       \
       v       v        v
    [PyPI]   [npm]   [NuGet]     <-- OIDC / Trusted Publishing
       \       |       /
        v      v      v
    [github-release + git-chglog]
               |
               v
       [homebrew-bump job]

Illustrative Orchestrator Workflow
==================================

The following **illustrative** workflow template shows how a consumer
repository can coordinate all four ecosystems from one tag push. Adjust job
references and commit SHAs to match the reusable workflows you publish in your
own organization:

.. code-block:: yaml

   name: Multi-Registry Release

   on:
     push:
       tags:
         - "v[0-9]*.[0-9]*.[0-9]*"

   permissions:
     contents: read

   jobs:
     validate-tag:
       runs-on: ubuntu-latest
       outputs:
         version: ${{ steps.strip.outputs.version }}
       steps:
         - name: Strip leading v from tag
           id: strip
           env:
             TAG_NAME: ${{ github.ref_name }}
           run: |
             echo "version=${TAG_NAME#v}" >> "$GITHUB_OUTPUT"

     publish-pypi:
       needs: validate-tag
       environment: pypi
       permissions:
         id-token: write
         contents: read
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
         - name: Publish Python distributions via OIDC
           uses: pypa/gh-action-pypi-publish@<40-CHAR-COMMIT-SHA>
           with:
             packages-dir: dist/

     publish-npm:
       needs: validate-tag
       environment: npm
       permissions:
         id-token: write
         contents: read
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
         - name: Publish npm package with provenance
           run: npm publish --provenance --access public

     publish-nuget:
       needs: validate-tag
       environment: nuget
       permissions:
         id-token: write
         contents: read
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
         - name: Push NuGet package
           run: |
             dotnet nuget push "nupkg/*.nupkg" \
               --source https://api.nuget.org/v3/index.json

     github-release:
       needs: [validate-tag, publish-pypi, publish-npm, publish-nuget]
       permissions:
         contents: write
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567
           with:
             fetch-depth: 0
         - name: Generate release notes with git-chglog
           env:
             TAG_NAME: ${{ github.ref_name }}
           run: |
             git-chglog --output RELEASE_NOTES.md "$TAG_NAME"
         - name: Create GitHub Release
           env:
             GH_TOKEN: ${{ github.token }}
             TAG_NAME: ${{ github.ref_name }}
           run: |
             gh release create "$TAG_NAME" --notes-file RELEASE_NOTES.md

Generating Clean Release Notes with ``git-chglog``
==================================================

Notice ``fetch-depth: 0`` in the ``github-release`` job. Shallow clones lack
full tag and commit history, which causes ``git-chglog`` to miss commits
between the previous release tag and the current one.

Because ``github-release`` lists ``[validate-tag, publish-pypi, publish-npm,
publish-nuget]`` in ``needs:``, a partial failure in any registry publish
prevents creating a misleading "released" GitHub Release banner until the
failing job is fixed or re-run.

Handling Homebrew Tap Updates Safely
====================================

A Homebrew formula update needs the exact SHA-256 checksum of the finalized
source tarball or release bottle. Waiting until ``github-release`` completes
ensures the release tarball URL is live before computing the checksum:

.. code-block:: bash

   # Compute SHA-256 for the finalized GitHub Release tag archive
   TAG="v2026.12.18"
   REPO="example-org/example-project"
   URL="https://github.com/${REPO}/archive/refs/tags/${TAG}.tar.gz"
   curl -fsSL "$URL" | sha256sum

Keep your Homebrew tap update in its own job with a scoped token or deploy
key that only has write access to the tap repository. That way, a compromise in
a build step never gains broad write access across your entire GitHub
organization.

Validating Workflows Before Tagging
===================================

Before pushing a production release tag, lint all reusable and caller
workflows locally with ``actionlint`` and verify tag-to-manifest parity:

.. code-block:: bash

   # Lint GitHub Actions syntax, expressions, and job outputs
   actionlint .github/workflows/*.yml

   # Verify git-chglog template renders cleanly for the pending tag
   git-chglog --next-tag v2026.12.18 --output /tmp/notes_preview.md

Coordinating every registry behind one validated tag, least-privilege OIDC
environments, and SHA-pinned reusable templates keeps your multi-language
releases atomic, auditable, and repeatable.

Useful Links & Community
========================

* **Source Repository**:
  `carlkidcrypto/shared-workflows on GitHub
  <https://github.com/carlkidcrypto/shared-workflows>`_
* **PyPI Trusted Publishing Docs**:
  `PyPI Trusted Publishers Guide
  <https://docs.pypi.org/trusted-publishers/>`_
* **Blog Index**:
  `Carlos Santos Blog Updates <https://carlkidcrypto.github.io/blog/>`_

----

.. warning::

   AI-generated content may contain misinformation or mistakes. A human does
   review this, but we are only human.
