# Trading controls before, during, and after paper orders

December 7, 2026. Windows used the native Tk controls with the normal Crier execution worker and Alpaca Paper. The hosted relay temporarily limited new channel setup, so the Windows test used an isolated local relay. Android and iPhone ran on Revyl.

| Platform | Filled buy and exit | Working order controls | Navigation and state |
| --- | --- | --- | --- |
| Windows | DIA one share, buy $504.90 and exit $504.88. Exit worked while entries were paused. | Buy was blocked while paused. Re-enabling allowed a working buy. Replace canceled the first broker order and admitted the revised limit. Cancel closed the revision with zero filled. | Stock and option selectors, Order, Positions, Activity, Home, Markets, Trade, Orders, and tutorial passed. |
| Android | AAPL one share, buy $345.84 and exit $345.71. Tested Back, Confirm, journaled trade selection, and exit after pausing entries. | Replace admitted a $324 buy and canceled the $325 original. Cancel closed the revision with zero filled. | Home, Trade, Positions, Account, Connection health, Refresh, Close, and Stop were exercised. Positions showed zero tracked units and zero unresolved orders. |
| iPhone | INTC one share, buy $55.15 and exit $55.07. Tested side and quantity controls, Review, Discard, and Confirm. | A separate $45 buy stayed open. The rebuilt app hid cancellation on filled records and kept it on the working buy. Request cancellation and refresh showed a broker-confirmed cancellation with zero filled. | Trade, Positions, Orders, Recovery, Markets, Stop all, and dismissal of stop status were exercised. Orders showed two fills and the canceled unfilled order. |

The old iPhone Trade screen offered cancellation on filled orders. Alpaca rejected the request with HTTP 422. Trade, Orders, and the cancellation dispatcher now share the same eligibility check. Revyl build `paper-working-cancel-20261207` was installed over the existing journal and passed the native regression check.

The initial iPhone run used its direct Alpaca ticket because a fresh Webull host route did not complete. The focused Python suite passed 27 tests. The Swift unit regression was added, and the fix was verified in the native simulator. Live-money controls, provider revocation, and external delivery were outside this run.

The final Alpaca audit found zero working orders and zero positions for AAPL, DIA, and INTC. The temporary Android relay route was revoked and both simulators were stopped.

## iPhone Webull replace and cancel follow-up

The iPhone opened a one-contract limit order for `SPY261218C00700000` at $0.10 on Webull Sandbox. The Windows follower placed the matching order on Alpaca Paper. Twice on the old build the $0.11 replacement confirmation closed while the original order remained unchanged. Automatic receipt reconciliation could take the busy lock while the dialog was open. The rebuilt iPhone app defers that automatic check until order review and confirmation end. Explicit reconciliation remains available after the operation.

The corrected build accepted the replacement after the confirmation stayed open beyond a five-second polling interval. I submitted the same $0.11 revision again before the first result appeared, so the relay recorded two explicit replacements. The final Cancel reached Windows and closed the latest broker order. Both brokers confirmed all three orders canceled with zero fills. The Windows receipt delays for entry, both revisions, and cancel were 1,591 ms, 1,869 ms, 1,329 ms, and 1,453 ms.

Reconcile source receipts and Retry paper outbox left the queue empty and produced no extra relay instruction. The final audit found zero test holdings or working orders. The test route and receiver were revoked, the receiver stopped, and Revyl reported no active sessions.
