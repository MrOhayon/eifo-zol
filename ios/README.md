# איפה זול? — iOS app

SwiftUI, iOS 17+, Swift 5 language mode, no third-party packages. The Xcode project is generated
from `project.yml` by [XcodeGen](https://github.com/yonaskolb/XcodeGen); `EifoZol.xcodeproj` and
`EifoZol/Resources/Info.plist` are generated files and are not committed.

## Getting the app on an iPhone (no Mac, no paid developer account)
1. Push to `main` (anything under `ios/`) or run the **iOS** workflow manually (Actions → iOS → Run workflow).
2. Download the artifact `EifoZol-ipa-<run>` from the run page and unzip it to get `EifoZol.ipa`.
3. Install with **Sideloadly** on the Windows PC, signing with a free Apple ID.
   The free certificate expires after 7 days: re-sideload weekly (data in the app is kept).
4. On the iPhone: Settings → General → VPN & Device Management → trust the Apple ID.
   iOS 16+ also needs Settings → Privacy & Security → Developer Mode → On (one time).

## Pointing the app at another server
Settings tab → server URL. Default `https://api.example.com`.
For a server on the home PC, type e.g. `192.168.1.20:8000` (local addresses get `http://`);
iOS asks for local-network permission the first time.

## Layout
```
ios/project.yml                 XcodeGen spec (bundle id app.eifozol.ios, iOS 17, he)
ios/EifoZol/App/                EifoZolApp (@main, environment wiring), RootView (TabView), AppNavigation
ios/EifoZol/Core/Networking/    APIClient (actor), APIError, JSON coding helpers (Decimal strings, ISO dates)
ios/EifoZol/Core/Models/        Codable API models (contracts §5) + LocationQuery
ios/EifoZol/Core/Auth/          KeychainStore, DeviceCredentialStore (device id + per-server token)
ios/EifoZol/Core/Settings/      AppSettings (@Observable, UserDefaults)
ios/EifoZol/Core/Location/      LocationService (@Observable, CoreLocation when-in-use)
ios/EifoZol/Core/Formatting/    PriceFormatter, QuantityFormatter, DistanceFormatter, DateFormatting
ios/EifoZol/Core/Cache/         SwiftData models RecentSearch, CachedFavorite, CachedBasket + CacheStore
ios/EifoZol/Features/<Tab>/     SearchTab, ScanTab, ListsTab, FavoritesTab, SettingsTab (+ their views)
ios/EifoZol/Resources/          Assets.xcassets (AppIcon, AccentColor), he.lproj/InfoPlist.strings
```

## Core API for feature code
Every tab is `struct XTab: View` with a parameterless `init()` and its own `NavigationStack`.
The app injects these into the environment of every tab:

```swift
@Environment(AppSettings.self) private var settings        // @Bindable var settings = settings to bind
@Environment(LocationService.self) private var location
@Environment(AppNavigation.self) private var navigation    // navigation.selectedTab = .lists
@Environment(\.apiClient) private var api                  // actor APIClient
@Environment(\.modelContext) private var modelContext      // SwiftData cache
```
Layout direction is forced to `.rightToLeft` and `\.locale` to `he_IL` at the root.

### Location filter
```swift
let coordinate = settings.locationMode == .gps ? await location.currentLocationIfAvailable() : nil
let query: LocationQuery = settings.locationQuery(currentLocation: coordinate)
let clubs: [Int] = settings.clubChainIDs
```
`LocationService.currentLocation() async throws -> Coordinate` asks for permission when needed and
throws `LocationError` (Hebrew message). `LocationQuery.anywhere` = no location filter.

### APIClient (all `async throws`, errors are `APIError`)
| Endpoint | Method |
|---|---|
| `GET /v1/health` | `health() -> HealthStatus` |
| `GET /v1/chains` | `chains() -> [Chain]` |
| `GET /v1/cities` | `cities(query: String?, limit: Int = 20, includeAll: Bool = false) -> [City]` |
| `GET /v1/stores` | `stores(location: LocationQuery, limit: Int? = nil, offset: Int? = nil) -> [Store]` |
| `GET /v1/search` | `search(_ text: String, location: LocationQuery, limit: Int = 20, offset: Int = 0) -> SearchResponse` |
| `GET /v1/products/{barcode}` | `product(barcode: String, location: LocationQuery, clubChains: [Int] = []) -> ProductDetail` |
| `GET /v1/products/{barcode}/history` | `productHistory(barcode: String, days: Int = 365) -> PriceHistory` |
| `POST /v1/basket` | `basket(items: [BasketItemInput], location: LocationQuery, clubChains: [Int] = []) -> BasketResponse` |
| `POST /v1/auth/device` | automatic; `authenticate()` forces it, `resetToken()` forgets it |
| `GET /v1/me` | `me() -> UserProfile` |
| `PATCH /v1/me` | `updateMe(_ update: UserProfileUpdate) -> UserProfile` (`settings.profileUpdate` builds one) |
| `GET /v1/favorites` | `favorites(location: LocationQuery? = nil) -> [Favorite]` (pass the current filter) |
| `PUT /v1/favorites/{barcode}` | `setFavorite(barcode: String, targetPrice: Decimal?)` |
| `DELETE /v1/favorites/{barcode}` | `removeFavorite(barcode: String)` |
| `GET /v1/lists` | `lists() -> [ShoppingListSummary]` |
| `POST /v1/lists` | `createList(name: String) -> ShoppingListSummary` |
| `GET /v1/lists/{id}` | `list(id: String) -> ShoppingListDetail` |
| `PATCH /v1/lists/{id}` | `renameList(id: String, name: String)` |
| `DELETE /v1/lists/{id}` | `deleteList(id: String)` |
| `PUT /v1/lists/{id}/items/{barcode}` | `setListItem(listID: String, barcode: String, qty: Decimal)` |
| `DELETE /v1/lists/{id}/items/{barcode}` | `removeListItem(listID: String, barcode: String)` |
| `POST /v1/lists/{id}/basket` | `listBasket(listID: String, location: LocationQuery, clubChains: [Int] = []) -> BasketResponse` |

Errors: `APIError` is `LocalizedError` with Hebrew `errorDescription`; `error.userMessage` works on any
`Error`. Ignore `APIError.cancelled` (`isCancelled`); show cache on `isConnectivityProblem`;
`isNotFound` for unknown barcodes.

### Models (all `Codable, Hashable, Sendable`; prices are `Decimal`, dates are `Date`)
`HealthStatus`, `Chain`, `City`, `Store` (`channel: StoreChannel` = `.store`/`.online`, `displayName`,
`distanceKm`), `SearchResponse`/`SearchItem`, `ProductDetail` (`product: Product`, `prices: [StorePrice]`,
`yearlyMin: YearlyMin?`, `storePrices`/`onlinePrices`/`hasBothChannels`), `StorePrice` (`bestPublicPrice`,
`bestClubPrice`, `hasClubDeal`, `promotions: [Promo]`), `Promo`, `PriceHistory` → `[PriceHistorySeries]` →
`[PriceHistoryPoint]` (`date: Date` = midnight UTC of `day`), `BasketItemInput`, `BasketResponse` →
`[BasketStore]` → `[BasketLine]`, `UserProfile`, `UserProfileUpdate`, `Favorite`, `ShoppingListSummary`,
`ShoppingListDetail` (`basketItems`), `ShoppingListItem`, `Coordinate`.

### Formatting
`PriceFormatter.string(12.5)` → `₪12.50`; `string(nil)` → `—`; `range(min:max:)`;
`unitPrice(_:unit:)` → `₪9.47 לליטר` (`PriceUnit(unitType:)` / `StorePrice.priceUnit(productUnitType:)`;
no unit → the unit price is hidden); `parse("12,5")` → `12.5`.
`QuantityFormatter.string(_:)`, `DistanceFormatter.string(km:approximate:)` → `2.4 ק״מ` / `כ־12 ק״מ`
(use `Store.distanceText`: city-level store locations are approximate), `DistanceFormatter.radius(_:)`,
`DateFormatting.day/dayTime/monthShort/relative/updated/validUntil`.

### Cache (SwiftData, main actor)
`CacheStore.recordSearch(_:in:)`, `recentSearches(in:)`, `clearRecentSearches(in:)`,
`replaceFavorites(with:in:)` (call after every successful `favorites()` — the Favorites tab badge counts
cached favorites with `belowTarget`), `cachedFavorites(in:)`, `saveBasket(_:key:in:)`,
`basket(key:in:)`, `basketKey(listID:)`, `adHocBasketKey`. Views can also `@Query` `RecentSearch`,
`CachedFavorite`, `CachedBasket` directly.

### Module-wide feature names (do not redeclare)
- Search/Product: `SearchTab`, `SearchResultsModel`, `SearchResultRow`, `SearchRequestKey`, `SearchProductRoute`,
  `ProductDetailView(barcode:placeholderName:)`, `ProductDetailModel`, `ProductPriceHistoryChart`,
  `ProductStorePriceRow`, `ProductTargetPriceSheet`, `ProductLoadKey`, `ProductPromoRow`.
- Scan: `ScanTab`, `BarcodeScannerView`, `ManualBarcodeEntryView`, `ScanNotice`, `ScannedBarcode`, `TorchController`.
- Lists/Basket: `ListsRoute`, `ListsTabModel`, `ListsTab`, `ListsText`, `ListsBarcodeText`, `ListDetailModel`,
  `ListDetailScreen`, `ListAddItemSheet`, `BasketFilterKey`, `BasketResultsModel`, `BasketInsights`,
  `BasketResultsView`, `BasketStoreReceipt`, `BasketDirections`.
- Favorites/Settings/Onboarding: `FavoritesTab`, `FavoritesModel`, `FavoriteRow`, `FavoriteTargetEditor`,
  `FavoritesProductRoute`, `SettingsTab`, `CitySearchView`, `ClubChainsSettingsView`, `ServerSettingsView`,
  `ProfileSyncer`, `OnboardingView`, `OnboardingGate` (`.onboardingGate()`, mounted in `EifoZolApp`), `OnboardingState`.

## Tests
`EifoZolTests` (XCTest, hosted in the app) decodes the real API responses in `EifoZolTests/Fixtures/`
with `JSONDecoder.eifoZol()` and checks request-body encoding. Run with
`xcodebuild test -scheme EifoZol -destination 'platform=iOS Simulator,name=<iPhone>'`.

## CI
`.github/workflows/ios.yml` on `macos-15`: `brew install xcodegen` → `xcodegen generate` → simulator
build (compile check) → unit tests on the first available iPhone simulator →
unsigned Release device build (`CODE_SIGNING_ALLOWED=NO`) →
`Payload/EifoZol.app` zipped to `EifoZol.ipa` → uploaded as an artifact.
