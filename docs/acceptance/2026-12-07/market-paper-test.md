# December 7, 2026 market-session paper acceptance

The source was Webull Sandbox and the destination was a separate Alpaca Paper account. The iPhone ran on Revyl. The Windows test ran Crier's normal receiver and execution loops in an isolated journal. During the run Alpaca's market clock reported open.

| Test | Result |
| --- | --- |
| Native iPhone AAPL entry and exit | Both one-share orders filled on both paper brokers. Windows fills were $351.30 at entry and $352.11 at exit. The iPhone showed zero remaining source ownership. |
| Native iPhone SPY option entry and cancel | The corrected build opened the cancel confirmation for one `SPY261218C00700000` at a $0.10 limit. The relay recorded entry and cancel, in that order. Both brokers reported canceled with zero filled. |
| Option exit through the patched Windows gateway adapter | An isolated integration published Crier instructions over the hosted relay and ran the patched source adapter against Webull Sandbox. Both brokers filled the one-contract `SPY261207C00733000` buy at $0.13 and sell at $0.12. Both final positions were zero. Rechecking the saved order IDs preserved the same receipts and a new excess sell was refused. |
| Hosted relay controls | Passed role isolation, exact stock and option payloads, replay deduplication, independent receiver revocation, and option revision delivery. These transport controls used synthetic instructions. |
| Automated verification | Python 1,397 passed, 3 skipped. Supabase/Deno 117 passed. Android debug APK built and all 204 JVM tests passed. Android broker execution was outside this device run. |

The older iPhone build grouped Cancel, Revise, and Exit in a SwiftUI Form row. Selecting **Review cancel entry** reproducibly opened **Confirm exit**. Both affected test orders were cleaned up and checked at the brokers. The rebuilt iPhone app gives the controls independent button behavior. Revyl build version `paper-cancel-fix-20261207` passed the native two-broker cancellation retest.

The running Webull gateway returned HTTP 503 for the filled option's position and bounded sell. The broker payload showed the quantity on the parent single-leg position. The previous parser required a leg quantity and raised a KeyError. The isolated adapter run verified the correction against Webull Sandbox. The running gateway still needs to load the corrected code before an iPhone option buy-to-filled-exit through the deployed route is verified.

## Timing

| Path | Entry to Windows receipt | Exit or cancel to Windows receipt |
| --- | ---: | ---: |
| Native AAPL | 1,755 ms | 1,519 ms |
| Native SPY option, corrected build | 1,314 ms | 1,563 ms |
| Isolated filled SPY option round trip | 694 ms | 532 ms |

These are single-run instruction delivery observations. The isolated SPY run recorded Windows broker submit responses 1,391 ms after entry publication began and 1,359 ms after exit publication began. Paper fills and cross-machine timestamps do not establish real-money execution latency or a repeatable one-cent strategy.

All test Windows receivers stopped. Temporary native routes and receivers were revoked. Revyl confirmed zero active sessions. The final Alpaca query found zero open orders or positions for the three test symbols. The source option round trip finished flat and the native unfilled option orders were confirmed canceled.
