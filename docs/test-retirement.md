# Retire temporary Crier tests

Temporary preview code needs a removal record when it is added. This applies to throwaway diagnostic scripts, synthetic seed files, preview-only routes, and one-off device automation. Durable unit and regression tests belong in the regular test suite.

## When adding a temporary test

Keep the implementation in a test target or preview build configuration. Give it a unique marker shared by any source, target registration, launch flag, CI step, or Revyl recipe that activates it. Avoid adding a runtime switch to a shipping build.

Record the exact repository-relative file and generated artifact paths in [temporary-tests.json](../tests/temporary-tests.json). If a temporary hook lives in a permanent file, add its unique identifier to the markers instead of listing that permanent file for deletion. Use unique markers such as a fixture filename, an environment variable name, or a test ID. Keep this inventory as the source of truth.

An inventory entry has this shape. Replace the example values with the actual paths and identifiers before adding a test.

```json
{
  "id": "example-preview",
  "state": "active",
  "paths": [
    "ios/PreviewFixtures/ExamplePreview.swift",
    "build/example-preview.json"
  ],
  "markers": [
    "ExamplePreview.swift",
    "CRIER_EXAMPLE_PREVIEW_ONLY"
  ]
}
```

For a temporary resource provisioned in Revyl, CI, or a hosted test account, record the resource's name, location, and removal command in the relevant runbook. Keep credentials out of the inventory.

## When retiring it

1. Remove the listed files and generated artifacts. Remove the test-specific target membership, hooks, launch settings, CI steps, and Revyl references identified by the markers. Keep permanent regression coverage.
2. Change the inventory entry to `retired` and keep it there. The entry helps catch a later copy or merge that restores the test code.
3. Run this from the repository checkout.

   ```powershell
   python scripts/check_test_retirement.py
   ```

4. Stop any disposable device sessions and separately inspect hosted test definitions, launch variables, and temporary artifacts. Remove the specific retired resources there. Rebuild the affected app from a clean checkout to verify the shipped target and exercise normal startup.

The checker reads the working tree, including nonignored untracked text. Explicit paths are checked even when ignored by Git. It reports filenames without printing the matching lines, and it never deletes files. It skips the inventory itself and general scanning of local `work/` and `.agents/` directories. List specific files in those directories if they are part of a temporary test. Binary contents, external services, and unregistered markers require separate review. The normal Python test suite runs the check, so retired markers found in a checked-out PR fail CI.
