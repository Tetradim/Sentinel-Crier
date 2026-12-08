# Paper trading after disconnection

December 7, 2026. iPhone and Android were force-stopped and relaunched on Revyl. A separate Windows test killed the receiver process, published instructions through the deployed Supabase relay while it was down, and restarted it with the same journal. Orders used Webull Sandbox and Alpaca Paper.

| Scenario | Observed result |
| --- | --- |
| iPhone host stopped with a working one-contract SPY option entry | The original limit order stayed open on Webull Sandbox and the original copy stayed open on Alpaca Paper. The relaunched iPhone retained the same client ID and route. After checking the gateway again, its cancel reached Windows and both brokers confirmed zero-fill cancellation. The relay recorded one entry and one cancel. |
| Android host stopped with a filled AAPL entry | The existing share stayed in Alpaca while the app was down. The rebuilt app blocked a new buy before reconnecting. After explicit reconnect, the existing trade could be selected and exited. Alpaca recorded one buy at $348.34 and one sell at $348.18, each for one share. The position and unresolved order count returned to zero. |
| Windows receiver stopped with an unfilled limit order | The broker order stayed open while the receiver was down. Supabase held the cancel until Windows restarted. The receiver canceled the original order with entries paused. Resending the same cancel returned the same relay cursor and produced one broker order in total. |
| Windows receiver missed an entry | An instruction expired before the receiver restarted. The engine recorded the skip as expired. No order was sent. A fresh instruction after re-enabling filled normally. |
| Windows receiver stopped with a filled entry | The broker held the existing DIA share during the outage. The exit reached Windows on reconnect and filled with new entries paused. The next reconnect kept the same two broker orders and zero position. |

Before the Android fix, a force-stop left saved permission and connection labels visible, and Buy could open a review before reconnecting. I dismissed the review without confirming. The rebuilt ticket requires an active, explicitly enabled worker at both review and confirmation. A stopped-worker status now shows that reconnect is required and leaves out stale live-status details. Pausing entries on an already connected worker still leaves cancellation and exit available.

The corrected Windows harness ran to completion. I removed the first run's temporary SQLite directory after its cleanup encountered a file lock. The focused Python reconnect and transport suite passed 83 tests. Android built successfully and passed 204 unit tests. These mobile checks reproduced app closure. They do not measure wireless roaming or phone sleep duration.

The tested broker positions were flat, and no matching orders remained open. The temporary relay routes were revoked, the test receivers stopped, and Revyl reported no active simulator sessions.
