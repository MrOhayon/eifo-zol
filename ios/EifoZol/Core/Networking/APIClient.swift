import Foundation
import SwiftUI
import UIKit

/// The single networking entry point of the app (contracts §5, all endpoints except ingest).
///
/// - Base URL comes from `AppSettings.serverURL`; the app calls `setBaseURL(_:)` when it changes.
/// - Authenticated endpoints bootstrap an anonymous device user on first use
///   (`POST /v1/auth/device`), keep the token in the Keychain per server, and on a 401
///   re-register once and retry.
/// - Every thrown error is an `APIError` (Hebrew `errorDescription`).
actor APIClient {
    /// Shared instance, also the `\.apiClient` environment default.
    /// Starts with the server URL persisted by `AppSettings`, so early requests hit the right server.
    static let shared = APIClient(baseURL: AppSettings.persistedServerURL())

    private(set) var baseURL: URL
    private let session: URLSession
    private let credentials: DeviceCredentialStore
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder
    private let preferredDeviceID: @Sendable () async -> String?

    private var authTask: Task<String, Error>?
    private var authTaskServer: URL?
    /// In-memory copy of the Keychain tokens, keyed by server URL.
    private var tokenCache: [URL: String] = [:]

    init(
        baseURL: URL,
        session: URLSession? = nil,
        credentials: DeviceCredentialStore = DeviceCredentialStore(),
        preferredDeviceID: (@Sendable () async -> String?)? = nil
    ) {
        self.baseURL = baseURL
        if let session {
            self.session = session
        } else {
            let configuration = URLSessionConfiguration.default
            configuration.timeoutIntervalForRequest = 20
            configuration.timeoutIntervalForResource = 60
            configuration.waitsForConnectivity = false
            configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
            configuration.httpAdditionalHeaders = [
                "Accept": "application/json",
                "Accept-Language": "he-IL,he;q=0.9",
            ]
            self.session = URLSession(configuration: configuration)
        }
        self.credentials = credentials
        self.decoder = JSONDecoder.eifoZol()
        self.encoder = JSONEncoder.eifoZol()
        if let preferredDeviceID {
            self.preferredDeviceID = preferredDeviceID
        } else {
            self.preferredDeviceID = { @Sendable () async -> String? in
                await MainActor.run { UIDevice.current.identifierForVendor?.uuidString }
            }
        }
    }

    // MARK: - Configuration

    /// Points the client at another server. Pending device registration for the old server is dropped.
    func setBaseURL(_ url: URL) {
        guard url != baseURL else { return }
        baseURL = url
        authTask = nil
        authTaskServer = nil
    }

    /// Registers the device with the current server if it has no token yet.
    /// Call at launch; failures are thrown but harmless (authenticated calls retry).
    func authenticate() async throws {
        do {
            _ = try await validToken(for: baseURL)
        } catch {
            throw APIError.wrap(error)
        }
    }

    /// Forgets this server's token; the next authenticated call registers again.
    func resetToken() {
        credentials.removeToken(for: baseURL)
        tokenCache[baseURL] = nil
        authTask = nil
        authTaskServer = nil
    }

    // MARK: - Public endpoints

    /// `GET /v1/health`
    func health() async throws -> HealthStatus {
        try await send(Endpoint(.get, ["health"]))
    }

    /// `GET /v1/chains`
    func chains() async throws -> [Chain] {
        try await send(Endpoint(.get, ["chains"]))
    }

    /// `GET /v1/cities?q=&limit=&all=` — only cities with stores unless `includeAll`.
    func cities(query: String? = nil, limit: Int = 20, includeAll: Bool = false) async throws -> [City] {
        var items: [URLQueryItem] = []
        if let query = query?.trimmingCharacters(in: .whitespacesAndNewlines), !query.isEmpty {
            items.append(URLQueryItem(name: "q", value: query))
        }
        items.append(URLQueryItem(name: "limit", value: String(Self.clampLimit(limit))))
        if includeAll {
            items.append(URLQueryItem(name: "all", value: "true"))
        }
        return try await send(Endpoint(.get, ["cities"], query: items))
    }

    /// `GET /v1/stores?{location}` — sorted by distance.
    func stores(location: LocationQuery, limit: Int? = nil, offset: Int? = nil) async throws -> [Store] {
        var items = location.queryItems
        items += Self.pageItems(limit: limit, offset: offset)
        return try await send(Endpoint(.get, ["stores"], query: items))
    }

    /// `GET /v1/search?q=&{location}&limit&offset` — text or barcode.
    func search(
        _ text: String,
        location: LocationQuery,
        limit: Int = 20,
        offset: Int = 0
    ) async throws -> SearchResponse {
        var items = [URLQueryItem(name: "q", value: text.trimmingCharacters(in: .whitespacesAndNewlines))]
        items += location.queryItems
        items += Self.pageItems(limit: limit, offset: offset)
        return try await send(Endpoint(.get, ["search"], query: items))
    }

    /// `GET /v1/products/{barcode}?{location}&club_chains=` — throws `.notFound` for unknown barcodes.
    func product(barcode: String, location: LocationQuery, clubChains: [Int] = []) async throws -> ProductDetail {
        var items = location.queryItems
        if !clubChains.isEmpty {
            items.append(URLQueryItem(name: "club_chains", value: clubChains.map { String($0) }.joined(separator: ",")))
        }
        return try await send(Endpoint(.get, ["products", barcode], query: items))
    }

    /// `GET /v1/products/{barcode}/history?days=`
    func productHistory(barcode: String, days: Int = 365) async throws -> PriceHistory {
        let items = [URLQueryItem(name: "days", value: String(max(1, days)))]
        return try await send(Endpoint(.get, ["products", barcode, "history"], query: items))
    }

    /// `POST /v1/basket`
    func basket(items: [BasketItemInput], location: LocationQuery, clubChains: [Int] = []) async throws -> BasketResponse {
        let body = BasketRequestBody(items: items, location: location, clubChains: clubChains)
        return try await send(Endpoint(.post, ["basket"], body: try encode(body)))
    }

    // MARK: - Authenticated: profile

    /// `GET /v1/me`
    func me() async throws -> UserProfile {
        try await send(Endpoint(.get, ["me"], authenticated: true))
    }

    /// `PATCH /v1/me` — only non-nil fields are sent.
    func updateMe(_ update: UserProfileUpdate) async throws -> UserProfile {
        try await send(Endpoint(.patch, ["me"], body: try encode(update), authenticated: true))
    }

    // MARK: - Authenticated: favorites

    /// `GET /v1/favorites?{location}` — `current_min_price` / `below_target` are computed over
    /// the stores in `location`; nil = the server falls back to the saved `/me` profile.
    func favorites(location: LocationQuery? = nil) async throws -> [Favorite] {
        try await send(Endpoint(.get, ["favorites"], query: location?.queryItems ?? [], authenticated: true))
    }

    /// `PUT /v1/favorites/{barcode}` — adds or updates; nil target clears it.
    func setFavorite(barcode: String, targetPrice: Decimal?) async throws {
        let body = try encode(FavoriteUpdate(targetPrice: targetPrice))
        try await sendDiscardingBody(Endpoint(.put, ["favorites", barcode], body: body, authenticated: true))
    }

    /// `DELETE /v1/favorites/{barcode}`
    func removeFavorite(barcode: String) async throws {
        try await sendDiscardingBody(Endpoint(.delete, ["favorites", barcode], authenticated: true))
    }

    // MARK: - Authenticated: lists

    /// `GET /v1/lists`
    func lists() async throws -> [ShoppingListSummary] {
        try await send(Endpoint(.get, ["lists"], authenticated: true))
    }

    /// `POST /v1/lists` — returns the created list (id + name).
    func createList(name: String) async throws -> ShoppingListSummary {
        let body = try encode(ListNameBody(name: name))
        return try await send(Endpoint(.post, ["lists"], body: body, authenticated: true))
    }

    /// `GET /v1/lists/{id}`
    func list(id: String) async throws -> ShoppingListDetail {
        try await send(Endpoint(.get, ["lists", id], authenticated: true))
    }

    /// `PATCH /v1/lists/{id}`
    func renameList(id: String, name: String) async throws {
        let body = try encode(ListNameBody(name: name))
        try await sendDiscardingBody(Endpoint(.patch, ["lists", id], body: body, authenticated: true))
    }

    /// `DELETE /v1/lists/{id}`
    func deleteList(id: String) async throws {
        try await sendDiscardingBody(Endpoint(.delete, ["lists", id], authenticated: true))
    }

    /// `PUT /v1/lists/{id}/items/{barcode}` — adds the item or sets its quantity.
    func setListItem(listID: String, barcode: String, qty: Decimal) async throws {
        let body = try encode(ListItemQtyBody(qty: qty))
        try await sendDiscardingBody(Endpoint(.put, ["lists", listID, "items", barcode], body: body, authenticated: true))
    }

    /// `DELETE /v1/lists/{id}/items/{barcode}`
    func removeListItem(listID: String, barcode: String) async throws {
        try await sendDiscardingBody(Endpoint(.delete, ["lists", listID, "items", barcode], authenticated: true))
    }

    /// `POST /v1/lists/{id}/basket` — "where is it cheapest" for a saved list.
    func listBasket(listID: String, location: LocationQuery, clubChains: [Int] = []) async throws -> BasketResponse {
        let body = BasketRequestBody(items: nil, location: location, clubChains: clubChains)
        return try await send(Endpoint(.post, ["lists", listID, "basket"], body: try encode(body), authenticated: true))
    }

    // MARK: - Request plumbing

    private enum Method: String {
        case get = "GET"
        case post = "POST"
        case put = "PUT"
        case patch = "PATCH"
        case delete = "DELETE"
    }

    private struct Endpoint {
        var method: Method
        /// Path segments after `/v1`, unescaped (escaped one by one).
        var segments: [String]
        var query: [URLQueryItem]
        var body: Data?
        var authenticated: Bool

        init(
            _ method: Method,
            _ segments: [String],
            query: [URLQueryItem] = [],
            body: Data? = nil,
            authenticated: Bool = false
        ) {
            self.method = method
            self.segments = segments
            self.query = query
            self.body = body
            self.authenticated = authenticated
        }
    }

    private func encode<T: Encodable>(_ value: T) throws -> Data {
        do {
            return try encoder.encode(value)
        } catch {
            throw APIError.invalidRequest("Encoding failed: \(error)")
        }
    }

    private func send<T: Decodable>(_ endpoint: Endpoint) async throws -> T {
        let data = try await perform(endpoint)
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.wrap(error)
        }
    }

    private func sendDiscardingBody(_ endpoint: Endpoint) async throws {
        _ = try await perform(endpoint)
    }

    private func perform(_ endpoint: Endpoint) async throws -> Data {
        let base = baseURL
        do {
            var token: String?
            if endpoint.authenticated {
                token = try await validToken(for: base)
            }
            var (data, response) = try await execute(endpoint, base: base, token: token)
            if response.statusCode == 401, endpoint.authenticated {
                credentials.removeToken(for: base)
                tokenCache[base] = nil
                let fresh = try await refreshToken(for: base)
                (data, response) = try await execute(endpoint, base: base, token: fresh)
            }
            try Self.validate(data: data, response: response)
            return data
        } catch {
            throw APIError.wrap(error)
        }
    }

    private func execute(_ endpoint: Endpoint, base: URL, token: String?) async throws -> (Data, HTTPURLResponse) {
        try Task.checkCancellation()
        let request = try Self.makeRequest(endpoint, base: base, token: token)
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw APIError.unexpectedStatus(-1, "Non-HTTP response")
        }
        return (data, http)
    }

    // MARK: - Device auth

    private func validToken(for base: URL) async throws -> String {
        if let cached = tokenCache[base] {
            return cached
        }
        if let token = credentials.token(for: base), !token.isEmpty {
            tokenCache[base] = token
            return token
        }
        return try await refreshToken(for: base)
    }

    /// Registers the device once even when many requests need a token at the same time.
    private func refreshToken(for base: URL) async throws -> String {
        if let running = authTask, authTaskServer == base {
            return try await running.value
        }
        let task = Task<String, Error> { try await self.registerDevice(base: base) }
        authTask = task
        authTaskServer = base
        do {
            let token = try await task.value
            if authTask == task {
                authTask = nil
                authTaskServer = nil
            }
            return token
        } catch {
            if authTask == task {
                authTask = nil
                authTaskServer = nil
            }
            throw error
        }
    }

    private func registerDevice(base: URL) async throws -> String {
        let preferred = await preferredDeviceID()
        let deviceID = credentials.deviceID(preferred: preferred)
        let body = try encode(DeviceAuthBody(deviceId: deviceID))
        let endpoint = Endpoint(.post, ["auth", "device"], body: body)
        let (data, response) = try await execute(endpoint, base: base, token: nil)
        try Self.validate(data: data, response: response)
        let auth: DeviceAuthResponse
        do {
            auth = try decoder.decode(DeviceAuthResponse.self, from: data)
        } catch {
            throw APIError.wrap(error)
        }
        guard !auth.token.isEmpty else { throw APIError.unauthorized }
        credentials.setToken(auth.token, for: base)
        tokenCache[base] = auth.token
        return auth.token
    }

    // MARK: - Static helpers

    /// RFC 3986 unreserved characters, ASCII only (CharacterSet.alphanumerics would let Hebrew through).
    private static let unreserved = CharacterSet(
        charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    )
    /// Path segment characters: unreserved plus sub-delims allowed in a segment (no "/", "?", "#").
    private static let segmentAllowed = unreserved.union(CharacterSet(charactersIn: ":@!$&'()*+,;="))

    private static func makeRequest(_ endpoint: Endpoint, base: URL, token: String?) throws -> URLRequest {
        guard var components = URLComponents(url: base, resolvingAgainstBaseURL: false),
              let scheme = components.scheme?.lowercased(), scheme == "http" || scheme == "https",
              components.host?.isEmpty == false else {
            throw APIError.invalidServerURL(base.absoluteString)
        }
        var basePath = components.percentEncodedPath
        while basePath.hasSuffix("/") { basePath.removeLast() }
        let encodedSegments = (["v1"] + endpoint.segments).map { segment in
            segment.addingPercentEncoding(withAllowedCharacters: segmentAllowed) ?? segment
        }
        components.percentEncodedPath = basePath + "/" + encodedSegments.joined(separator: "/")
        if endpoint.query.isEmpty {
            components.percentEncodedQuery = nil
        } else {
            // Encode strictly ourselves: URLComponents leaves "+" unescaped, which the server reads as a space.
            components.percentEncodedQuery = endpoint.query.map { item in
                let name = item.name.addingPercentEncoding(withAllowedCharacters: unreserved) ?? item.name
                let value = (item.value ?? "").addingPercentEncoding(withAllowedCharacters: unreserved) ?? ""
                return name + "=" + value
            }.joined(separator: "&")
        }
        components.fragment = nil
        guard let url = components.url else {
            throw APIError.invalidServerURL(base.absoluteString)
        }
        var request = URLRequest(url: url)
        request.httpMethod = endpoint.method.rawValue
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body = endpoint.body {
            request.httpBody = body
            request.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        }
        if let token {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return request
    }

    private static func validate(data: Data, response: HTTPURLResponse) throws {
        let status = response.statusCode
        guard !(200..<300).contains(status) else { return }
        let detail = serverDetail(from: data)
        switch status {
        case 401, 403:
            throw APIError.unauthorized
        case 404:
            throw APIError.notFound(detail)
        case 400, 409, 413, 422:
            throw APIError.invalidRequest(detail)
        case 500...599:
            throw APIError.server(status: status, detail: detail)
        default:
            throw APIError.unexpectedStatus(status, detail)
        }
    }

    /// Extracts FastAPI's `{"detail": "..."}` (or the 422 list form) as a log string.
    private static func serverDetail(from data: Data) -> String? {
        guard !data.isEmpty else { return nil }
        if let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let detail = object["detail"] {
            if let text = detail as? String { return text }
            if JSONSerialization.isValidJSONObject(detail),
               let encoded = try? JSONSerialization.data(withJSONObject: detail),
               let text = String(data: encoded, encoding: .utf8) {
                return text
            }
            return String(describing: detail)
        }
        return String(data: data.prefix(500), encoding: .utf8)
    }

    private static func clampLimit(_ limit: Int) -> Int {
        min(max(limit, 1), 100)
    }

    private static func pageItems(limit: Int?, offset: Int?) -> [URLQueryItem] {
        var items: [URLQueryItem] = []
        if let limit {
            items.append(URLQueryItem(name: "limit", value: String(clampLimit(limit))))
        }
        if let offset, offset > 0 {
            items.append(URLQueryItem(name: "offset", value: String(offset)))
        }
        return items
    }

    /// Turns user input ("192.168.1.20:8000", "https://host/") into a server base URL.
    /// Bare hosts get `https://`, except local addresses which get `http://`.
    static func normalizedServerURL(from input: String) -> URL? {
        var text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !text.contains(" ") else { return nil }
        if !text.lowercased().hasPrefix("http://") && !text.lowercased().hasPrefix("https://") {
            let host = text.split(separator: "/").first.map { String($0) } ?? text
            let hostOnly = host.split(separator: ":").first.map { String($0) } ?? host
            text = (isLocalHost(hostOnly) ? "http://" : "https://") + text
        }
        while text.hasSuffix("/") { text.removeLast() }
        guard let components = URLComponents(string: text),
              let scheme = components.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = components.host, !host.isEmpty,
              components.query == nil,
              let url = components.url else {
            return nil
        }
        return url
    }

    private static func isLocalHost(_ host: String) -> Bool {
        let lower = host.lowercased()
        if lower == "localhost" || lower.hasSuffix(".local") || !lower.contains(".") { return true }
        let octets = lower.split(separator: ".").compactMap { Int($0) }
        guard octets.count == 4, octets.allSatisfy({ (0...255).contains($0) }) else { return false }
        switch (octets[0], octets[1]) {
        case (10, _), (127, _), (192, 168), (169, 254): return true
        case (172, 16...31): return true
        default: return false
        }
    }
}

// MARK: - SwiftUI environment

private struct APIClientKey: EnvironmentKey {
    static let defaultValue: APIClient = .shared
}

extension EnvironmentValues {
    /// `@Environment(\.apiClient) private var api`
    var apiClient: APIClient {
        get { self[APIClientKey.self] }
        set { self[APIClientKey.self] = newValue }
    }
}
