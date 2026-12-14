import XCTest
@testable import SentinelCrier

final class WebullHostTests: XCTestCase {
    func testAuthorizationLaunchRequiresExactGatewayAndOneOpaqueTicket() throws {
        let base = URL(string: "https://project.test/functions/v1/crier-webull-host")!
        let good = base.absoluteString + "/v1/connect/launch?ticket=" + String(repeating: "a", count: 43)
        XCTAssertEqual(try WebullHostRules.authorizationURL(good, service: base).absoluteString, good)
        for bad in [good.replacingOccurrences(of: "project.test", with: "attacker.test"), good + "&owner=forged", good + "#fragment", "https://passport.webull.com/oauth2/authenticate/login", good.replacingOccurrences(of: "/launch?", with: "/callback?")] {
            XCTAssertThrowsError(try WebullHostRules.authorizationURL(bad, service: base))
        }
    }
    func testProductionSourceAlwaysMakesPaperIntentAndPreservesFIFO() throws {
        var state = WebullHostState()
        let trade = try state.enter(symbol: "AAPL", asset: "stock", quantity: 2, price: "1.25", environment: "production", account: "account", stocks: ["AAPL"])
        try state.instruction(trade: trade, action: "cancel", quantity: 2, price: "1.25")
        XCTAssertEqual(state.outgoing.map(\.action), ["enter", "cancel"])
        XCTAssertEqual(state.outgoing.map(\.sequence), [1, 2])
        state.outgoing.removeAll()
        XCTAssertEqual(state.history.map(\.action), ["enter", "cancel"])
        try state.validate()
        XCTAssertTrue(state.outgoing.allSatisfy { $0.environment == .paper })
        XCTAssertEqual(state.trades[trade]?.environment, "production")
    }
    func testRejectsUnmappedStockInvalidOCCAndPrice() {
        for (symbol, asset, price) in [("FAKE", "stock", "1"), ("AAPL261332C00100000", "option", "1"), ("AAPL", "stock", "NaN"), ("AAPL", "stock", "100001"), ("AAPL", "stock", "1.123456789")] {
            var state = WebullHostState()
            XCTAssertThrowsError(try state.enter(symbol: symbol, asset: asset, quantity: 1, price: price, environment: "sandbox", account: "a", stocks: ["AAPL"]))
            XCTAssertTrue(state.outgoing.isEmpty)
        }
    }
    func testUnknownOutcomeIsRetainedAcrossRestartWithoutDuplicateMutation() throws {
        var state = WebullHostState()
        let id = try state.enter(symbol: "AAPL", asset: "stock", quantity: 3, price: "10", environment: "sandbox", account: "a", stocks: ["AAPL"])
        try state.prepareOrder(trade: id, quantity: 3, price: "10", sell: false)
        let restored = try JSONDecoder().decode(WebullHostState.self, from: JSONEncoder().encode(state))
        XCTAssertEqual(restored.trades[id]?.orders.count, 1)
        XCTAssertEqual(restored.trades[id]?.orders.first?.status, "unknown")
        XCTAssertFalse(restored.trades[id]!.settled)
    }
    func testReceiptRejectsMismatchedIDAndRegressingFills() throws {
        var order = WebullHostOrder(clientID: "id", quantity: 4, price: "1", sell: false)
        try order.accept(WebullHostReceipt(client_order_id: "id", status: "partially_filled", filled_quantity: 2))
        XCTAssertThrowsError(try order.accept(WebullHostReceipt(client_order_id: "other", status: "filled", filled_quantity: 4)))
        XCTAssertThrowsError(try order.accept(WebullHostReceipt(client_order_id: "id", status: "accepted", filled_quantity: 1)))
        XCTAssertEqual(order.filled, 2)
    }
    func testExitQuantityBoundedByTrackedAndBrokerHoldings() throws {
        XCTAssertEqual(try WebullHostRules.exitQuantity(requested: 8, tracked: 5, held: 3), 3)
        XCTAssertThrowsError(try WebullHostRules.exitQuantity(requested: 1, tracked: 0, held: 20))
        XCTAssertThrowsError(try WebullHostRules.exitQuantity(requested: 1, tracked: 3, held: -1))
    }
    func testActualFillAverageIsRetainedSeparatelyFromLimitAndNotInvented() throws {
        var order = WebullHostOrder(clientID: "id", quantity: 2, price: "1.30", sell: false)
        try order.accept(WebullHostReceipt(client_order_id: "id", status: "partially_filled", filled_quantity: 1, average_fill_price: "1.24"))
        XCTAssertEqual(order.averageFillPrice, "1.24")
        XCTAssertEqual(order.price, "1.30")
        try order.accept(WebullHostReceipt(client_order_id: "id", status: "filled", filled_quantity: 2))
        XCTAssertNil(order.averageFillPrice)
        XCTAssertNotNil(order.lastObservedAt)
    }
    func testRejectedBuyQueuesOneCancelAfterOriginalEntry() throws {
        var state = WebullHostState()
        let id = try state.enter(symbol: "AAPL", asset: "stock", quantity: 1, price: "1", environment: "sandbox", account: "a", stocks: ["AAPL"])
        try state.prepareOrder(trade: id, quantity: 1, price: "1", sell: false)
        let client = state.trades[id]!.orders[0].clientID
        let receipt = WebullHostReceipt(client_order_id: client, status: "rejected", filled_quantity: 0)
        try state.accept(trade: id, receipt: receipt)
        try state.accept(trade: id, receipt: receipt)
        XCTAssertEqual(state.outgoing.map(\.action), ["enter", "cancel"])
    }
    func testMissingHistoryIsRejectedWithoutConstructingInvalidRange() throws {
        var state = WebullHostState()
        _ = try state.enter(symbol: "AAPL", asset: "stock", quantity: 1, price: "1", environment: "sandbox", account: "a", stocks: ["AAPL"])
        state.history = []; state.outgoing = []
        XCTAssertThrowsError(try state.validate())
    }
    func testSourceAndRelayInstrumentCannotDivergeInRecoveredJournal() throws {
        var state = WebullHostState()
        let id = try state.enter(symbol: "AAPL", asset: "stock", quantity: 1, price: "1", environment: "sandbox", account: "a", stocks: ["AAPL"])
        state.trades[id]?.symbol = "SPY"
        XCTAssertThrowsError(try state.validate())
    }
    @MainActor func testProductionViewUsesOneJournalOwner() {
        XCTAssertTrue(WebullHostController.shared === WebullHostController.shared)
    }
}

private final class WebullHostHTTPStub: URLProtocol {
    static var handler: ((WebullHostHTTPStub) -> Void)?
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() { Self.handler?(self) }
    override func stopLoading() {}
    func send(_ body: [String: Any], status: Int = 200) {
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: try! JSONSerialization.data(withJSONObject: body))
        client?.urlProtocolDidFinishLoading(self)
    }
    func jsonBody() -> [String: Any] {
        if let data = request.httpBody { return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:] }
        guard let stream = request.httpBodyStream else { return [:] }
        stream.open(); defer { stream.close() }
        var data = Data(); var buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }; data.append(contentsOf: buffer.prefix(count))
        }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    }
}

final class WebullHostTransportTests: XCTestCase {
    @MainActor func testRevisionKeepsOriginalOnCancelRefusalAndReportsRejectedNewOrder() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory); WebullHostHTTPStub.handler = nil }
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [WebullHostHTTPStub.self]
        let session = URLSession(configuration: config); defer { session.invalidateAndCancel() }
        let pairing = IntentPairing(url: URL(string: "https://relay.test")!, token: String(repeating: "a", count: 43), environment: .paper, role: "host")
        var customer = CustomerSession(access_token: "customer", refresh_token: "refresh", expires_in: 3600, token_type: "bearer", user: .init(id: UUID().uuidString.lowercased()))
        customer.expiresAt = Date().addingTimeInterval(3600)
        customer.serviceURL = "https://abcdefghijklmnopqrst.supabase.co/functions/v1/crier-oauth"
        let lock = NSLock()
        var posts = 0
        var acceptCancel = false
        var originalCanceled = false
        WebullHostHTTPStub.handler = { stub in
            lock.lock(); defer { lock.unlock() }
            let path = stub.request.url!.path
            switch path {
            case "/v1/capabilities":
                stub.send(["available": true, "environments": ["sandbox"], "stocks": [], "options": true])
            case "/v1/connection":
                stub.send(["state": "connected", "environment": "sandbox", "account_id": "webull-test"])
            case "/v1/orders":
                posts += 1
                let cid = stub.jsonBody()["client_order_id"] as? String ?? ""
                if posts == 1 {
                    stub.send(["client_order_id": cid, "broker_order_id": "original", "status": "accepted", "filled_quantity": 0])
                } else {
                    XCTAssertTrue(originalCanceled)
                    stub.send(["client_order_id": cid, "status": "rejected", "filled_quantity": 0])
                }
            case "/api/sync/events":
                stub.send(["ok": true])
            default:
                let parts = path.split(separator: "/")
                if parts.last == "cancel" {
                    guard acceptCancel else { stub.send([:], status: 422); return }
                    originalCanceled = true
                }
                stub.send(["client_order_id": String(parts[2]), "broker_order_id": "original",
                           "status": originalCanceled ? "canceled" : "accepted", "filled_quantity": 0])
            }
        }
        let host = WebullHostController(file: directory.appendingPathComponent("journal.json"), session: session, pairing: pairing, loadPairing: false)
        host.setActive(true)
        await host.connect(service: "https://webull.test", environment: "sandbox", customer: customer)
        await host.confirm(symbol: "SPY261218P00590000", asset: "option", quantity: 1, price: "0.10", environment: "sandbox", acknowledged: true, customer: customer)
        let id = try XCTUnwrap(host.state.trades.keys.first)
        await host.revise(id, quantity: 2, price: "0.11", acknowledged: true, customer: customer)
        XCTAssertEqual(host.state.trades[id]?.orders.map(\.status), ["accepted"])
        XCTAssertEqual(host.state.trades[id]?.orders.first?.price, "0.10")
        XCTAssertEqual(host.state.history.map(\.action), ["enter"])
        lock.lock(); acceptCancel = true; lock.unlock()
        await host.revise(id, quantity: 2, price: "0.11", acknowledged: true, customer: customer)
        XCTAssertEqual(host.state.trades[id]?.orders.map(\.status), ["canceled", "rejected"])
        XCTAssertEqual(host.state.history.map(\.action), ["enter", "replace", "cancel"])
        lock.lock(); let submissions = posts; lock.unlock()
        XCTAssertEqual(submissions, 2)
    }

    @MainActor func testPublishesWhileSourcePOSTStillPendingAndRestartNeverReposts() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory); WebullHostHTTPStub.handler = nil }
        let config = URLSessionConfiguration.ephemeral; config.protocolClasses = [WebullHostHTTPStub.self]
        let session = URLSession(configuration: config); defer { session.invalidateAndCancel() }
        let pairing = IntentPairing(url: URL(string: "https://relay.test")!, token: String(repeating: "a", count: 43), environment: .paper, role: "host")
        let file = directory.appendingPathComponent("journal.json")
        var customer = CustomerSession(access_token: "customer-token", refresh_token: "refresh", expires_in: 3600, token_type: "bearer", user: .init(id: UUID().uuidString.lowercased()))
        customer.expiresAt = Date().addingTimeInterval(3600)
        customer.serviceURL = "https://abcdefghijklmnopqrst.supabase.co/functions/v1/crier-oauth"
        let sourceStarted = expectation(description: "Source POST pending")
        let relayReceived = expectation(description: "Paper instruction sent before source response")
        let lock = NSLock()
        var source: WebullHostHTTPStub?; var sourceID = ""; var posts = 0; var lookups = 0
        WebullHostHTTPStub.handler = { stub in
            switch stub.request.url!.path {
            case "/v1/capabilities": stub.send(["available": true, "environments": ["production"], "stocks": ["AAPL"], "options": true])
            case "/v1/connection": stub.send(["state": "connected", "environment": "production", "account_id": "webull-source"])
            case "/v1/orders":
                lock.lock(); posts += 1; source = stub; sourceID = stub.jsonBody()["client_order_id"] as? String ?? ""; lock.unlock()
                sourceStarted.fulfill() // Intentionally no source response yet.
            case "/api/sync/events":
                let event = stub.jsonBody()
                XCTAssertEqual(event["environment"] as? String, "paper")
                XCTAssertEqual(event["symbol"] as? String, "AAPL")
                XCTAssertNil(event["account_id"]); XCTAssertNil(event["access_token"])
                relayReceived.fulfill(); stub.send(["ok": true])
            default:
                lock.lock(); let id = sourceID; lookups += 1; lock.unlock()
                stub.send(["client_order_id": id, "broker_order_id": "source-broker", "status": "filled", "filled_quantity": 2, "average_fill_price": "1.25"])
            }
        }
        let host = WebullHostController(file: file, session: session, pairing: pairing, loadPairing: false)
        host.setActive(true)
        await host.connect(service: "https://webull.test", environment: "production", customer: customer)
        let submission = Task { await host.confirm(symbol: "AAPL", asset: "stock", quantity: 2, price: "1.25", environment: "production", acknowledged: true, customer: customer) }
        await fulfillment(of: [sourceStarted, relayReceived], timeout: 5)
        lock.lock(); let pending = source; let cid = sourceID; lock.unlock()
        pending?.send(["client_order_id": cid, "status": "unknown", "filled_quantity": 0])
        await submission.value
        await host.publish()
        for _ in 0..<100 {
            if host.state.outgoing.isEmpty { break }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTAssertTrue(host.state.outgoing.isEmpty)
        host.setActive(false)
        let restarted = WebullHostController(file: file, session: session, pairing: pairing, loadPairing: false)
        restarted.setActive(true)
        await restarted.connect(service: "https://webull.test", environment: "production", customer: customer)
        await restarted.reconcile(customer: customer)
        XCTAssertEqual(restarted.state.trades.values.first?.orders.first?.status, "filled")
        lock.lock(); let observedLookups = lookups; lock.unlock()
        await restarted.reconcile(customer: customer, automatic: true)
        lock.lock(); let afterAutomatic = lookups; lock.unlock()
        XCTAssertEqual(afterAutomatic, observedLookups, "Automatic ticks must not poll settled order history forever")
        lock.lock(); let count = posts; lock.unlock()
        XCTAssertEqual(count, 1)
    }
    @MainActor func testUnconfiguredControllerDoesNotSendAnOrder() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString).appendingPathComponent("journal.json")
        let host = WebullHostController(file: file, loadPairing: false)
        host.setActive(true)
        await host.confirm(symbol: "AAPL", asset: "stock", quantity: 1, price: "1", environment: "production", acknowledged: true, customer: nil)
        XCTAssertTrue(host.state.trades.isEmpty)
    }
    @MainActor func testAuthorizationReadyDoesNotEnableUnfinishedTradingAdapter() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory); WebullHostHTTPStub.handler = nil }
        let config = URLSessionConfiguration.ephemeral; config.protocolClasses = [WebullHostHTTPStub.self]
        let session = URLSession(configuration: config); defer { session.invalidateAndCancel() }
        WebullHostHTTPStub.handler = { stub in
            switch stub.request.url!.path {
            case "/v1/capabilities": stub.send(["available": false, "authorization_available": true, "environments": ["production"], "stocks": ["AAPL"], "options": true])
            case "/v1/connection": stub.send(["state": "connected", "environment": "production", "account_id": "source"])
            case "/v1/connect/status": stub.send(["state": "active", "generation": 1])
            default: XCTFail("Authorization-only service must not receive an order"); stub.send([:], status: 503)
            }
        }
        var customer = CustomerSession(access_token: "customer", refresh_token: "refresh", expires_in: 3600, token_type: "bearer", user: .init(id: UUID().uuidString.lowercased()))
        customer.expiresAt = Date().addingTimeInterval(3600)
        customer.serviceURL = "https://abcdefghijklmnopqrst.supabase.co/functions/v1/crier-oauth"
        let pair = IntentPairing(url: URL(string: "https://relay.test")!, token: String(repeating: "a", count: 43), environment: .paper, role: "host")
        let host = WebullHostController(file: directory.appendingPathComponent("journal.json"), session: session, pairing: pair, loadPairing: false)
        host.setActive(true)
        await host.connect(service: "https://webull.test", environment: "production", customer: customer)
        XCTAssertEqual(host.authorizationState, "active")
        await host.confirm(symbol: "AAPL", asset: "stock", quantity: 1, price: "1", environment: "production", acknowledged: true, customer: customer)
        XCTAssertTrue(host.state.trades.isEmpty)
    }
}
