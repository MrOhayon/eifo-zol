import Foundation
import Observation

/// How the app decides "where am I" for prices and baskets.
enum LocationMode: String, CaseIterable, Codable, Hashable, Sendable, Identifiable {
    case gps
    case city

    var id: String { rawValue }

    var title: String {
        switch self {
        case .gps: return "מיקום נוכחי (GPS)"
        case .city: return "עיר שבחרתי"
        }
    }
}

/// UserDefaults keys of AppSettings (file-level so nonisolated code can read them).
private enum Keys {
    static let serverURL = "settings.serverURL"
    static let locationMode = "settings.locationMode"
    static let cityName = "settings.cityName"
    static let cityCode = "settings.cityCode"
    static let radiusKm = "settings.radiusKm"
    static let channels = "settings.channels"
    static let clubChains = "settings.clubChains"
}

/// User preferences, persisted in UserDefaults. Inject with `.environment(settings)` and read with
/// `@Environment(AppSettings.self) private var settings` (use `@Bindable var settings = settings`
/// inside a view body to bind controls).
@MainActor
@Observable
final class AppSettings {
    /// Placeholder used when the build did not inject a server (EIFOZOL_SERVER_URL build setting → Info.plist).
    nonisolated static let placeholderServerURLString = "https://api.example.com"

    /// Default server: the `EifoZolServerURL` Info.plist value set at build time, else the placeholder.
    nonisolated static let defaultServerURLString: String = {
        let raw = (Bundle.main.object(forInfoDictionaryKey: "EifoZolServerURL") as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard !raw.isEmpty, !raw.contains("$("),
              let url = URL(string: raw), let scheme = url.scheme?.lowercased(),
              scheme == "https" || scheme == "http", url.host() != nil
        else { return placeholderServerURLString }
        return raw.hasSuffix("/") ? String(raw.dropLast()) : raw
    }()
    nonisolated static let defaultRadiusKm: Double = 10
    nonisolated static let radiusRange: ClosedRange<Double> = 1...50

    nonisolated static var defaultServerURL: URL {
        guard let url = URL(string: defaultServerURLString) else {
            preconditionFailure("Invalid default server URL literal")
        }
        return url
    }

    @ObservationIgnored private let defaults: UserDefaults

    // Tracked storage. The public properties below are computed wrappers that persist on set;
    // observation works because their getters read these tracked stored properties.
    private var storedServerURLString: String
    private var storedLocationMode: LocationMode
    private var storedCityName: String?
    private var storedCityCode: Int?
    private var storedRadiusKm: Double
    private var storedChannels: Set<StoreChannel>
    private var storedClubChains: Set<Int>

    /// Normalised server base URL string, e.g. "https://api.example.com" or "http://192.168.1.20:8000".
    /// Change it through `applyServerURL(_:)` so invalid input is rejected.
    var serverURLString: String { storedServerURLString }

    var locationMode: LocationMode {
        get { storedLocationMode }
        set {
            storedLocationMode = newValue
            defaults.set(newValue.rawValue, forKey: Keys.locationMode)
        }
    }

    /// Hebrew city name as the server knows it (`City.nameHe`); nil = not chosen.
    var cityName: String? {
        get { storedCityName }
        set {
            let value = newValue.flatMap { $0.isEmpty ? nil : $0 }
            storedCityName = value
            defaults.set(value, forKey: Keys.cityName)
        }
    }

    /// CBS code of the chosen city (for UI selection state only).
    var cityCode: Int? {
        get { storedCityCode }
        set {
            storedCityCode = newValue
            defaults.set(newValue, forKey: Keys.cityCode)
        }
    }

    /// Search radius in km, clamped to 1...50.
    var radiusKm: Double {
        get { storedRadiusKm }
        set {
            let clamped = Self.clampRadius(newValue)
            storedRadiusKm = clamped
            defaults.set(clamped, forKey: Keys.radiusKm)
        }
    }

    /// Enabled channels; never empty (an empty set is ignored).
    var channels: Set<StoreChannel> {
        get { storedChannels }
        set {
            guard !newValue.isEmpty else { return }
            storedChannels = newValue
            defaults.set(newValue.map(\.rawValue).sorted(), forKey: Keys.channels)
        }
    }

    /// Chain ids (`Chain.id`) whose club prices the user is entitled to.
    var clubChains: Set<Int> {
        get { storedClubChains }
        set {
            storedClubChains = newValue
            defaults.set(newValue.sorted(), forKey: Keys.clubChains)
        }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        storedServerURLString = Self.persistedServerURL(defaults: defaults).absoluteString
        storedLocationMode = defaults.string(forKey: Keys.locationMode).flatMap(LocationMode.init(rawValue:)) ?? .gps
        storedCityName = defaults.string(forKey: Keys.cityName).flatMap { $0.isEmpty ? nil : $0 }
        storedCityCode = defaults.object(forKey: Keys.cityCode) as? Int
        if let storedRadius = defaults.object(forKey: Keys.radiusKm) as? Double {
            storedRadiusKm = Self.clampRadius(storedRadius)
        } else {
            storedRadiusKm = Self.defaultRadiusKm
        }
        let channelList = (defaults.stringArray(forKey: Keys.channels) ?? []).compactMap(StoreChannel.init(rawValue:))
        storedChannels = channelList.isEmpty ? Set(StoreChannel.allCases) : Set(channelList)
        storedClubChains = Set((defaults.array(forKey: Keys.clubChains) as? [Int]) ?? [])
    }

    private static func clampRadius(_ value: Double) -> Double {
        guard value.isFinite else { return defaultRadiusKm }
        return min(max(value, radiusRange.lowerBound), radiusRange.upperBound)
    }

    // MARK: - Server

    var serverURL: URL {
        URL(string: serverURLString) ?? Self.defaultServerURL
    }

    var isUsingDefaultServer: Bool {
        serverURL == Self.defaultServerURL
    }

    /// Validates and stores a server URL typed by the user. Returns false (and keeps the old value)
    /// when the input is not a valid http(s) URL.
    @discardableResult
    func applyServerURL(_ input: String) -> Bool {
        guard let url = APIClient.normalizedServerURL(from: input) else { return false }
        storedServerURLString = url.absoluteString
        defaults.set(url.absoluteString, forKey: Keys.serverURL)
        return true
    }

    func resetServerURL() {
        storedServerURLString = Self.defaultServerURLString
        defaults.removeObject(forKey: Keys.serverURL)
    }

    /// Reads the persisted server URL without an AppSettings instance (used to create `APIClient.shared`).
    nonisolated static func persistedServerURL(defaults: UserDefaults = .standard) -> URL {
        if let stored = defaults.string(forKey: Keys.serverURL),
           let url = APIClient.normalizedServerURL(from: stored) {
            return url
        }
        return defaultServerURL
    }

    // MARK: - Location & filters

    /// Channels in a stable order (store, online).
    var orderedChannels: [StoreChannel] {
        StoreChannel.allCases.filter { channels.contains($0) }
    }

    var clubChainIDs: [Int] { clubChains.sorted() }

    /// True when the user can get location-scoped results (GPS mode, or a chosen city).
    var hasLocationChoice: Bool {
        switch locationMode {
        case .gps: return true
        case .city: return cityName != nil
        }
    }

    /// Short Hebrew description, e.g. "ירושלים · 10 ק״מ" or "מיקום נוכחי · 10 ק״מ".
    var locationSummary: String {
        let radius = DistanceFormatter.radius(radiusKm)
        switch locationMode {
        case .gps:
            return "מיקום נוכחי · \(radius)"
        case .city:
            if let cityName { return "\(cityName) · \(radius)" }
            return "לא נבחרה עיר"
        }
    }

    /// Builds the API location filter.
    /// - Parameter currentLocation: the GPS fix (pass nil in city mode or when unavailable).
    ///   In GPS mode without a fix, the chosen city (if any) is used as a fallback.
    func locationQuery(currentLocation: Coordinate?) -> LocationQuery {
        var query = LocationQuery(radiusKm: radiusKm, channels: orderedChannels)
        switch locationMode {
        case .gps:
            if let currentLocation {
                query.coordinate = currentLocation
            } else {
                query.city = cityName
            }
        case .city:
            query.city = cityName
        }
        // Channels are always sent explicitly: POST /lists/{id}/basket and GET /favorites
        // fill omitted fields from the saved server profile, which may be stale.
        return query
    }

    func selectCity(_ city: City) {
        cityName = city.nameHe
        cityCode = city.code
    }

    func clearCity() {
        cityName = nil
        cityCode = nil
    }

    func setChannel(_ channel: StoreChannel, enabled: Bool) {
        var updated = channels
        if enabled {
            updated.insert(channel)
        } else {
            updated.remove(channel)
        }
        guard !updated.isEmpty else { return }
        channels = updated
    }

    func isClubMember(of chainID: Int) -> Bool {
        clubChains.contains(chainID)
    }

    func setClubMember(_ isMember: Bool, chainID: Int) {
        if isMember {
            clubChains.insert(chainID)
        } else {
            clubChains.remove(chainID)
        }
    }

    /// Profile fields to mirror on the server (`PATCH /v1/me`). A cleared city is sent as
    /// `"home_city": null`, so the server stops pricing list baskets and favorites for it.
    var profileUpdate: UserProfileUpdate {
        UserProfileUpdate(
            homeCity: cityName,
            radiusKm: radiusKm,
            clubChains: clubChainIDs,
            channels: orderedChannels,
            clearsHomeCity: true
        )
    }
}
