# Trading controls before, during, and after paper orders

December 7, 2026. Windows used the native Tk controls with the normal Crier execution worker and Alpaca Paper. The hosted relay temporarily limited new channel setup, so the Windows test used an isolated local relay. Android and iPhone ran on Revyl.

| Platform | Filled buy and exit | Working order controls | Navigation and state |
| --- | --- | --- | --- |
| Windows | DIA one share, buy $504.90 and exit $504.88. Exit worked while entries were paused. | Buy was blocked while paused. Re-enabling allowed a working buy. Replace canceled the first broker order and admitted the revised limit. Cancel closed the revision with zero filled. | Stock and option selectors, Order, Positions, Activity, Home, Markets, Trade, Orders, and tutorial passed. |
| Android | AAPL one share, buy $345.84 and exit $345.71. Tested Back, Confirm, journaled trade selection, and exit after pausing entries. | Replace admitted a $324 buy and canceled the $325 original. Cancel closed the revision with zero filled. | Home, Trade, Positions, Account, Connection health, Refresh, Close, and Stop were exercised. Positions showed zero tracked units and zero unresolved orders. |
| iPhone | INTC one share, buy $55.15 and exit $55.07. Tested side and quantity controls, Review, Discard, and Confirm. | A separate $45 buy stayed open. The rebuilt app hid cancellation on filled records and kept it on the working buy. Request cancellation and refresh showed a broker-confirmed cancellation with zero filled. | Trade, Positions, Orders, Recovery, Markets, Stop all, and dismissal of stop status were exercised. Orders showed two fills and the canceled unfilled order. |

The old iPhone Trade screen offered cancellation on filled orders. Alpaca rejected the request with HTTP 422. Trade, Orders, and the cancellation dispatcher now share the same eligibility check. Revyl build `paper-working-cancel-20261207` was installed over the existing journal and passed the native regression check.

The iPhone run used its direct Alpaca ticket because a fresh Webull host route did not complete. This pass did not exercise iPhone Webull Replace, live-money controls, provider revocation, or external delivery. The focused Python suite passed 27 tests. The Swift unit regression was added, and the fix was verified in the native simulator.

The final Alpaca audit found zero working orders and zero positions for AAPL, DIA, and INTC. The temporary Android relay route was revoked and both simulators were stopped.
