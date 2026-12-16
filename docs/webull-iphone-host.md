# Webull iPhone host to Alpaca-paper Windows receiver

This route is for orders entered **inside Crier on iPhone**, using the customer's Webull account. The Windows receiver uses its own Alpaca paper account. It does not observe button presses in Webull's own app.

## Implementation and availability

The candidate native Webull Host screen has its own recovery journal and Keychain pairing. The candidate server gateway validates customer/account scope and durably reserves source order identities. Existing intent-v1 transport and the Windows Alpaca-paper executor are reused.

The personal Trading API gateway supports an owner-operated Webull account. The separate Webull Connect integration is for a hosted service that authorizes customers' accounts. Its approved broker binding is pending. See the [authorization deployment guide](webull-authorization-deployment.md) and [Webull Connect overview](https://developer.webull.com/apis/docs/connect-api/about-connect-api/).

## Personal Webull PaperTrade gateway

Run the read-only gateway on the account owner's Windows machine or server. Install the project's Python runtime and Webull SDK, then start `python -m crier.webull_personal_gateway` from the repository. Supply `WEBULL_APP_KEY`, `WEBULL_APP_SECRET`, `WEBULL_ACCOUNT_ID` (the API account ID), and `CRIER_WEBULL_GATEWAY_TOKEN` (a random token of at least 32 ASCII characters) in that process's environment. Use a private `CRIER_WEBULL_TOKEN_DIR` for any SDK token cache. The service listens on loopback port 8766. Route its endpoint via a trusted HTTPS reverse proxy reachable from the phone. Enter only the gateway address and the Crier gateway token under Android Account → Webull PaperTrade. The verification endpoint returns the account class.

For the iPhone order path, install Webull SDK 3.1.2 in the gateway's Python environment. Set these additional environment variables together to enable PaperTrade order endpoints:

| Variable | Value |
| --- | --- |
| `CRIER_WEBULL_SUPABASE_PROJECT` | Project reference for the iPhone's Crier sign-in |
| `CRIER_WEBULL_SUPABASE_PUBLISHABLE_KEY` | That project's publishable Auth API key |
| `CRIER_WEBULL_OWNER_ID` | The approved Crier owner's Supabase Auth user UUID |
| `CRIER_WEBULL_ORDER_DB` | Absolute path for the durable local SQLite order journal |

The phone's existing Crier session authorizes capabilities, account lookup, positions, submit, order lookup, and cancellation. The Android connection-check token remains limited to the read-only connection endpoint. Crier submits DAY limit orders for the configured stocks and standard single-leg options. Unknown submissions reconcile by client order ID, and cancel acknowledgment is checked against order detail.

### Connect the iPhone through Supabase

1. Apply `supabase/migrations/202612070001_webull_paper_requests.sql` to the Crier project and deploy `crier-oauth` and `crier-webull-paper` from `supabase/functions`. Follow the repository's [Crier sign-in deployment guide](provider-connections.md). Keep the existing `crier` trade relay deployed.
2. In Supabase function secrets, set `CRIER_PERSONAL_WEBULL_AUTH=true`, `CRIER_AUTH_PUBLISHABLE_KEY`, `CRIER_WEBULL_OWNER_ID`, and `CRIER_WEBULL_WORKER_TOKEN`. The owner UUID is the Crier user's Supabase Auth UUID. Use a random URL-safe worker token of at least 32 characters. The gateway and worker use the same project and owner configuration. Supply the Webull credentials and account ID to the Windows gateway process.
3. On Windows set `CRIER_WEBULL_LOCAL_WORKER_TOKEN` to a second random URL-safe token of at least 32 characters. Use it for the gateway and the Windows worker process. Give the worker process `CRIER_WEBULL_SUPABASE_PROJECT` and the hosted `CRIER_WEBULL_WORKER_TOKEN`. Run `python -m crier.webull_personal_gateway` and `python -m crier.webull_relay_worker`. The worker connects out to Supabase over HTTPS and calls the gateway on loopback. Keep both processes running for the pilot and retain the SQLite journal across restarts.
4. Use a current iPhone Crier build. In **Provider connections**, sign in through `https://PROJECT_REF.supabase.co/functions/v1/crier-oauth`. In **Webull Host**, set the gateway to `https://PROJECT_REF.supabase.co/functions/v1/crier-webull-paper`, select **Webull sandbox**, and check the account.
5. Pair the iPhone with a separate Alpaca Paper receiver. Verify the entry and exit on both broker accounts and time order delivery, acknowledgment, and fills separately.

The request queue is scoped to the configured owner. Windows receives a one-time claim for each request and skips requests that expire before dispatch. If the host receives an uncertain result, it reconciles using the existing client order ID. The queue and Windows gateway both preserve that identity on retries. Webull brokerage keys and signing remain on Windows.

## Activate the owner-operated production gateway

The Supabase endpoint is `https://afvumgzbfqyrugjqrteu.supabase.co/functions/v1/crier-webull-live`. It returns a configuration error until the confirmed Crier owner and the production worker token are set. The relay uses the project's existing owner-scoped queue. The Crier owner and worker token must both differ from the sandbox configuration. For a service that holds or uses customers' Webull credentials on their behalf, confirm the integration model with Webull and use its approved Connect route where required.

1. The client signs in to **Provider connections** on the TestFlight iPhone using the project's `crier-oauth` endpoint. If they are new to Crier, they create their own login, confirm the email if prompted, then sign in. Identify that confirmed Supabase Auth UUID. The client applies for and enables **production Trading** under their own Webull Developer Console, creates the app key and secret, and confirms the brokerage account to use. Options require the relevant account permissions. The client completes any Webull App verification prompts themselves.
2. On the account owner's always-on gateway machine, install the Webull SDK 3.1.2 runtime used for PaperTrade in a dedicated Python environment. Keep the production credentials in that machine's protected secret store and inject them only into the gateway process. Use the SDK's production account-list call to resolve the exact broker API account ID. The production settings below accompany the project, publishable key, local worker token and durable journal settings described above.

   | Setting | Where it is used |
   | --- | --- |
   | `CRIER_WEBULL_LIVE_OWNER_ID` | Supabase Edge Function secret for the client's confirmed Crier Auth UUID |
   | `CRIER_WEBULL_LIVE_WORKER_TOKEN` | Supabase Edge Function secret, with a unique URL-safe token of 32–128 characters |
   | `CRIER_WEBULL_ENVIRONMENT=production` | Both Windows processes, selecting the production relay and loopback port 8767 |
   | `CRIER_WEBULL_WORKER_TOKEN` | Windows worker only, value matches the hosted `CRIER_WEBULL_LIVE_WORKER_TOKEN` |
   | `WEBULL_LIVE_APP_KEY`, `WEBULL_LIVE_APP_SECRET`, `WEBULL_LIVE_ACCOUNT_ID` | Gateway only |
   | `CRIER_WEBULL_OWNER_ID` | Gateway only, value matches the hosted production owner |
   | `CRIER_WEBULL_TOKEN_DIR`, `CRIER_WEBULL_ORDER_DB` | Gateway only, separate production files owned by the account operator |
   | `CRIER_WEBULL_ENABLE_LIVE_ORDERS=true` | Gateway only, set after account verification and the client's decision to activate real orders |

3. Launch `python -m crier.webull_personal_gateway` and `python -m crier.webull_relay_worker` under the production settings. Leave live order submission disabled and verify `GET /v1/connection?environment=production` through the hosted route with the client's Crier session. It must identify the pinned account. A pending Webull verification or wrong account fails the check. Source lookup and cancellation of existing journaled orders remain available if submission is later disabled.
4. After the client authorizes activation, enable live submissions and restart the gateway using the same journal. In **Webull Host** on iPhone, enter the secure endpoint above, select **Webull production** and check the account. Create a fresh **PAPER receiver** invitation and pair Windows using its own Alpaca Paper profile. Keep receiver entry execution paused until the correct paper account and pairing are visible. Keep the gateway and worker running during trading.
5. For end-to-end acceptance, the client reviews and confirms their own order **inside Crier**. Check the Webull order ID and the Windows Alpaca Paper order receipt using the exact symbol and side. Verify the exit and check each broker's remaining position independently. Record transport time, broker acknowledgment time and fill time separately.

See [Webull's individual Trading API application steps](https://developer.webull.com/apis/docs/authentication/IndividualApplicationAPI/) and [Webull token verification](https://developer.webull.com/apis/docs/authentication/overview/).

## Candidate customer flow after service activation

1. Install the current Sentinel Crier build from TestFlight on the iPhone.
2. Sign in to the Crier customer service through Provider connections. The Webull service must verify customers against the same configured authentication project.
3. Open **Webull Host** from Home. Configure the trusted Webull gateway, select sandbox or production, and check its capabilities/connection. Complete official Webull browser authorization when offered, then check the connection again.
4. Create the separate **PAPER receiver** host route and share a private single-use invitation.
5. On Windows, configure Alpaca paper credentials, select Receive and accept that invitation. Review the receiver's execution settings and explicitly enable entries.
6. On iPhone, review the source environment/account and acknowledge that the destination is Alpaca **paper**, even when the source is Webull **production**.
7. Enter the exact supported stock symbol or canonical OCC option symbol, whole-unit quantity and limit price. Confirm explicitly. Inspect the source order and Windows receiver result independently.

Start actual integration acceptance with Webull sandbox and Alpaca paper. Selecting production can place real Webull orders once the provider service is active; the paper destination does not make the source order a paper trade.

If Windows already has a different saved channel, resolve its orders and use the existing archive/change-connection flow before accepting this new invitation. Preserve unresolved journals rather than deleting them to bypass an account/channel pin.

## Submission and recovery semantics

- Confirmation durably records the source order identity and receiver instruction before source submission. The receiver instruction is published without waiting for a Webull fill.
- Source environment/account stay in the Webull journal. The relay event's environment is `paper`, describing the destination. Broker tokens are not copied into the relay.
- Stock symbols and option contracts must map exactly. Standard long single-leg options only; no guessed expiration, strike, right or deliverable. Broker approval/metadata determine actual availability.
- A rejected source buy creates an invalidating cancel instruction. That cancels the receiver's unfilled remainder; it does not automatically liquidate receiver holdings already acquired. The receiver can fill before the source rejects.
- Unknown source submission outcomes remain pending reconciliation by the saved client ID. Restart/reconnect does not automatically POST the order again.
- Foreground automatic reconciliation reads at most one pending source order per five-second tick. Settled history is refreshed explicitly, including at mutation boundaries, rather than consuming broker quota indefinitely. These observations are separate from immediate intent publication.
- Replacement and sale reconcile prior orders and racing fills first. Source sales are bounded by tracked ownership and current available holdings; the approved server adapter must also prevent short creation and oversubscribed working sales.
- The candidate server ledger now atomically reserves Crier-tracked buy fills across competing sells. Unknown/working sells keep their whole reservation; verified terminal evidence releases only the unfilled remainder. Contradictory evidence blocks new orders in that inventory scope. This does not import external holdings or replace broker-level long-only enforcement; see [reservation verification](acceptance/2026-10-27/webull-owned-quantity/README.md).
- Exit review is available before the periodic fill display catches up. Confirmation performs fresh source reconciliation and still requires verified owned quantity; a stale zero on the screen is not itself a reason to delay that check.
- Publication retains ordering and original timestamps. Reconnect must not create a fresh entry instruction from an expired one.

Keep the iPhone app foregrounded while hosting this route. iOS suspension can stop publication/reconciliation. Keep Windows awake and connected. The new source view does not add an unattended watchdog, guaranteed execution latency or broker-native protective stops.

## Verification boundaries

Native tests exercise source/destination separation, journal recovery, receipt validation, cancellation ordering and exit quantities. Gateway tests use synthetic principals/provider responses; receiver tests use the real Alpaca adapter against intercepted HTTP. These tests make no real orders or Discord posts.

The [candidate verification](acceptance/2026-10-26/webull-iphone-host/README.md) and [implementation plan](superpowers/plans/2026-10-26-webull-iphone-alpaca-pc.md) record completed checks and remaining provider integration work. General multiple-host subscriptions and arbitrary cross-broker routing remain [deferred D.1](deferred/multi-host-cross-broker.md); this candidate is a single Webull-host-to-Alpaca-paper route.
