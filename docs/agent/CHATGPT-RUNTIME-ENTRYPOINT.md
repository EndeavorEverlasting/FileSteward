# ChatGPT runtime entrypoints — exact-source FileSteward gate

**Parent:** [FileSteward #84](https://github.com/EndeavorEverlasting/FileSteward/issues/84) and its existing PR #85. **Safety owner:** existing FileSteward ownership, inventory, capacity and deletion contracts. This is not a second steward, scene manager, scheduler, or merge policy.

## Two executable native sides

**Connected-provider side:** scripts/chatgpt_connector_runtime.mjs exports captureProvider(tools, {branch, expectedHead}). It executes in the ChatGPT connected-tool JavaScript runtime when provided the actual connected tools object. It fetches the original GitHub branch reference, immutable commit, full untruncated repository tree and nine exact source/test files. It fails on missing tools, head drift, missing blobs or source/blob mismatch.

**Test-execution side:** scripts/chatgpt_runtime_entry.py is directly executable in the ChatGPT Python container. It accepts the above JSON source package, validates exact Git blob identities, materializes only nine allowlisted UTF-8 paths in an isolated temporary directory, runs four fixed Python test modules and records pytest test **events** rather than parsing claimed pass counts from stdout. It produces a machine-readable scoped test receipt. Input package data never authenticates itself.

In the connected-tool JavaScript runtime, invoke captureProvider with the fresh expected head and original GitHub connector tools. The repository JavaScript file is canonical source; Code Mode cannot dynamically import it as a local file, so load its source in the tool invocation. Pass its returned JSON package into Python using the in-session available file/container operations. This is an assistant-executable handoff, not an operator copy/paste requirement. The two tool sandboxes are distinct; do not claim a hidden native pipe.

## Execute in the ChatGPT Python runtime

~~~sh
python scripts/chatgpt_runtime_entry.py \
  --package /mnt/data/FileSteward_ChatGPT_ProviderPackage_84.json \
  --expected-head FULL_GITHUB_COMMIT_SHA \
  --receipt /mnt/data/FileSteward_ChatGPT_TerminalReceipt_84.json
~~~

The exit code is 0 only after positive, non-skipped, non-failed exact-scope test events. Exit 1 is test hold; exit 2 is invalid source/provider projection or runtime hold. The source package and test receipt remain private in the working container. Publish only sanitized source revision, counts and Git blob identities to the public PR.

After execution, independently re-read the original GitHub branch and current tree with the connected provider, then call chatgpt_runtime_entry.compare_original_provider(receipt, provider_readback). The deterministic SCOPED_SOURCE_MATCH status is an identity join; the caller must independently prove the provider readback was actually obtained from the connected tool, not a self-declared JSON property.

## Local check commands and proof ceilings

~~~sh
node --test scripts/tests/test_chatgpt_connector_runtime.mjs
python -m pytest -q tests/test_storage_pressure.py tests/test_pressure_models.py tests/test_platform_atlas.py tests/test_chatgpt_runtime_entry.py
~~~

The Node lane validates the provider connector against synthetic responses. The Python lane tests exact-source materialization, provider drift, tampering, incomplete scope, path traversal, skipped/failed event rejection, deterministic receipt comparison and the existing FileSteward pressure/decision/atlas mechanisms.

These are **source-scope** tests. They do not assert a complete-repository checkout, entire regression suite, authenticated review, main merge, independent original-host signing, Windows installation, Windows SSD observation or actual reclaimed storage.

The existing full-checkout gate remains scripts/storage_pressure_gate.py --full and requires a clean original-revision checkout, complete repository tests, provider readback and independently resolved material review threads. The Windows source remains scripts/windows/Invoke-StoragePressure.ps1 and must use an explicitly admitted read-only volume scope; never infer permission to inspect personal host drives.

## Closers convergence boundary

Preserve the parent issue #84 and this repository's existing Atlas, operator decision scenes, and native steward #64. Run the P83, P03, P141, P124 and P04 responsibilities in their current MoonWake order when invoking Closers. A provider-scope PASS is an intermediate receipt, not permission to skip unproven full-checkout or independent native/trust stages. The optional MoonWake General Chat Runtime pyz must be independently found, integrity checked and actually executed before claiming the complete native Walker was started.
