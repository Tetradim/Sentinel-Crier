# Three-platform paper acceptance after restart

December 7, 2026, approximately 10:10–10:33 a.m. Central. The Windows Webull gateway and Supabase relay worker were restarted from the updated checkout using their existing configuration and order journal. The desktop app was launched. iPhone and Android ran on separate Revyl devices.

| Source | Receiver | Observed result |
| --- | --- | --- |
| iPhone | Windows | iPhone submitted a one-contract SPY $733 call round trip through the deployed Webull Sandbox gateway. Windows mirrored the exact OCC symbol and quantity on Alpaca Paper. Both brokers filled the buy at $0.05 and the exit at $0.04. |
| iPhone | Android | The Android read-only copy dashboard showed both iPhone instructions for `SPY261207C00733000`, including the 1-contract exit. |
| Android | Windows | The Windows receiver journal recorded the Android host's exact AAPL buy and cancel at a $325.00 limit. Android's source order was canceled in Alpaca Paper with zero fills. |
| Android | iPhone | The rebuilt iPhone copy dashboard showed the Android host's AAPL cancel for one share at $325.00. |
| Windows | Android | Android's read-only copy dashboard showed the Windows host's AAPL cancel for one share at $324.25. |
| Windows | iPhone | The rebuilt iPhone copy dashboard showed that same Windows AAPL cancel. The Windows source order was canceled in Alpaca Paper with zero fills. |

The three Alpaca installations used the same available paper account. Mobile followers stayed read-only or paused for the shared-account routes. The Windows receiver executed orders in the Webull-to-Alpaca route, where the source and destination had separate broker accounts. Android's Webull feature is a connection check. Android and Windows used Alpaca for source orders in this run.

The restarted gateway returned quantity one for the filled option before the native exit and zero afterward. The iPhone option entry reached Windows in 1,585 ms and the exit in 1,746 ms. The Android entry and cancel reached Windows in 1,968 ms and 1,965 ms. These are single-run delivery samples.

The prior iPhone build opened the follower pricing picker when the copy dashboard link was tapped. Follower controls now occupy separate Form rows, and tracked-order actions use independent button handling. The rebuilt dashboard opened and displayed source instructions from both other platforms.

Python passed 1,397 tests with 3 skipped. Deno passed 117. Android compiled, passed 204 JVM tests, and installed its debug APK on Revyl. The desktop smoke test passed its UI, credential round trip, and support-bundle checks.

No test positions or open orders remained on Alpaca. Both Webull test symbols were flat. Three temporary channels and seven receiver grants were revoked. Test receiver workers and all Revyl sessions were stopped. The restarted Windows gateway and relay worker were left running.
