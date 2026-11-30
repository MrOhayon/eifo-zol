import XCTest
@testable import EifoZol

/// Decodes real API responses (captured from the local backend loaded with the 2026-11-29
/// sample files of all six chains) with the app's own decoder, `JSONDecoder.eifoZol()`.
/// Regenerate the fixtures when the API JSON changes; see Fixtures/README.md.
final class APIFixtureDecodingTests: XCTestCase {
    private let decoder = JSONDecoder.eifoZol()

    private func fixture(_ name: String) throws -> Data {
        let bundle = Bundle(for: APIFixtureDecodingTests.self)
        let url = try XCTUnwrap(
            bundle.url(forResource: name, withExtension: "json", subdirectory: "Fixtures")
                ?? bundle.url(forResource: name, withExtension: "json"),
            "missing fixture \(name).json"
        )
        return try Data(contentsOf: url)
    }

    private func decode<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
        try decoder.decode(T.self, from: fixture(name))
    }

    private func dec(_ text: String) -> Decimal {
        Decimal(string: text, locale: Locale(identifier: "en_US_POSIX"))!
    }

    // MARK: - Public catalog

    func testHealth() throws {
        let health = try decode(HealthStatus.self, "health")
        XCTAssertTrue(health.isOK)
        let ingest = try XCTUnwrap(health.lastIngestAt, "microsecond UTC timestamp must parse")
        XCTAssertEqual(ingest.timeIntervalSince1970, 1_795_990_137.531, accuracy: 0.01)
    }

    func testChains() throws {
        let chains = try decode([Chain].self, "chains")
        XCTAssertEqual(chains.count, 6)
        let shufersal = try XCTUnwrap(chains.first { $0.slug == "SHUFERSAL" })
        XCTAssertEqual(shufersal.chainCode, "7290027600007")
        XCTAssertEqual(shufersal.storeCount, 418)
        XCTAssertEqual(shufersal.nameHe, "שופרסל")
    }

    func testCities() throws {
        let cities = try decode([City].self, "cities")
        let jerusalem = try XCTUnwrap(cities.first)
        XCTAssertEqual(jerusalem.code, 3000)
        XCTAssertEqual(jerusalem.nameHe, "ירושלים")
        XCTAssertNotNil(jerusalem.coordinate)
        XCTAssertGreaterThan(jerusalem.storeCount, 0)
    }

    func testStoresSortedByDistance() throws {
        let stores = try decode([Store].self, "stores")
        XCTAssertFalse(stores.isEmpty)
        let distances = stores.compactMap(\.distanceKm)
        XCTAssertEqual(distances, distances.sorted())
        XCTAssertTrue(stores.allSatisfy { !$0.chainName.isEmpty && !$0.storeCode.isEmpty })
    }

    // MARK: - Search and product

    func testSearch() throws {
        let response = try decode(SearchResponse.self, "search")
        XCTAssertEqual(response.total, 172)
        let first = try XCTUnwrap(response.items.first)
        XCTAssertEqual(first.itemType, 1)
        XCTAssertNil(first.chainId)
        XCTAssertEqual(first.minPrice, dec("19.90"))
        XCTAssertEqual(first.maxPrice, dec("21.90"))
        XCTAssertEqual(first.unitQty, dec("180"))
        XCTAssertEqual(first.unitType, "גרם")
    }

    func testProductDetail() throws {
        let detail = try decode(ProductDetail.self, "product_detail")
        XCTAssertEqual(detail.product.barcode, "3046920028004")
        XCTAssertEqual(detail.product.unitQty, dec("100"))
        XCTAssertFalse(detail.product.isWeighted)
        XCTAssertEqual(detail.prices.count, 7)
        let best = detail.prices.map(\.bestPublicPrice)
        XCTAssertEqual(best, best.sorted(), "server sorts by best_public_price")
        let rami = try XCTUnwrap(detail.prices.first)
        XCTAssertEqual(rami.price, dec("22.70"))
        XCTAssertEqual(rami.unitPrice, dec("227.0000"))
        XCTAssertEqual(rami.bestPublicPrice, dec("19.00"))
        XCTAssertNotNil(rami.observedAt)
        let promo = try XCTUnwrap(rami.promotions.first)
        XCTAssertEqual(promo.minQty, dec("2"))
        XCTAssertEqual(promo.discountedPrice, dec("19.00"), "per unit, 2 for 38")
        XCTAssertFalse(promo.clubOnly)
        XCTAssertNotNil(promo.endsAt)
        let yearly = try XCTUnwrap(detail.yearlyMin)
        XCTAssertEqual(yearly.price, dec("22.70"))
        XCTAssertTrue(detail.hasBothChannels, "6 physical stores + Mahsani online")
        XCTAssertEqual(detail.onlinePrices.count, 1)
    }

    func testProductDetailClubPriceIsSeparate() throws {
        let detail = try decode(ProductDetail.self, "product_detail_club")
        let clubRows = detail.prices.filter(\.hasClubDeal)
        XCTAssertEqual(clubRows.count, 1)
        let shufersal = try XCTUnwrap(clubRows.first)
        XCTAssertEqual(shufersal.bestClubPrice, dec("10.00"))
        XCTAssertEqual(shufersal.bestPublicPrice, dec("16.90"))
        XCTAssertTrue(shufersal.promotions.contains { $0.clubOnly })
        XCTAssertTrue(detail.prices.filter { !$0.hasClubDeal }.allSatisfy { $0.bestClubPrice == nil })
    }

    func testPriceHistory() throws {
        let history = try decode(PriceHistory.self, "product_history")
        XCTAssertEqual(history.barcode, "3046920028004")
        XCTAssertEqual(history.series.count, 6)
        for series in history.series {
            XCTAssertFalse(series.points.isEmpty)
            let dates = series.points.map(\.date)
            XCTAssertEqual(dates, dates.sorted())
        }
        let point = try XCTUnwrap(history.series.first?.points.first)
        XCTAssertEqual(point.day, "2026-11-29")
        XCTAssertNotNil(history.yearlyMin)
    }

    // MARK: - Basket

    private func assertBasketInvariants(_ response: BasketResponse, file: StaticString = #filePath, line: UInt = #line) {
        let scores = response.stores.map(\.score)
        XCTAssertEqual(scores, scores.sorted(), "sorted by score", file: file, line: line)
        for store in response.stores {
            let sum = store.lines.reduce(Decimal(0)) { $0 + $1.lineTotal }
            XCTAssertEqual(sum, store.total, "total = sum of lines at \(store.store.id)", file: file, line: line)
            XCTAssertEqual(
                store.score, store.total + store.penalty * Decimal(store.missing.count),
                "score = total + penalty (per item) × missing", file: file, line: line
            )
            XCTAssertEqual(store.availableCount, store.lines.count, file: file, line: line)
        }
    }

    func testBasket() throws {
        let response = try decode(BasketResponse.self, "basket")
        XCTAssertEqual(response.itemsCount, 6)
        XCTAssertEqual(response.stores.count, 7)
        assertBasketInvariants(response)
        let cheapest = try XCTUnwrap(response.cheapest)
        XCTAssertEqual(cheapest.total, dec("105.30"))
        XCTAssertTrue(cheapest.isComplete)
        let rice = try XCTUnwrap(cheapest.lines.first { $0.barcode == "5011157630281" })
        XCTAssertEqual(rice.qty, dec("2"))
        XCTAssertEqual(rice.lineTotal, dec("29.80"))
        XCTAssertEqual(rice.promoApplied?.discountedPrice, dec("14.90"))
        let online = try XCTUnwrap(response.stores.last)
        XCTAssertTrue(online.store.isOnline)
        XCTAssertEqual(online.missing.count, 1)
        XCTAssertEqual(online.penalty, dec("25.00"))
    }

    func testClubBasketUsesClubPrice() throws {
        let response = try decode(BasketResponse.self, "basket_club")
        assertBasketInvariants(response)
        let first = try XCTUnwrap(response.cheapest)
        XCTAssertEqual(first.total, dec("10.00"))
        XCTAssertEqual(first.lines.first?.promoApplied?.clubOnly, true)
    }

    func testListBasket() throws {
        let response = try decode(BasketResponse.self, "list_basket")
        XCTAssertEqual(response.itemsCount, 6)
        assertBasketInvariants(response)
    }

    func testBasketCacheRoundTrip() throws {
        let response = try decode(BasketResponse.self, "basket")
        let data = try JSONEncoder.eifoZol().encode(response)
        let again = try decoder.decode(BasketResponse.self, from: data)
        XCTAssertEqual(again.stores.map(\.total), response.stores.map(\.total))
        XCTAssertEqual(again.stores.map(\.store.id), response.stores.map(\.store.id))
        XCTAssertEqual(
            again.stores.flatMap(\.lines).map(\.promoApplied?.id),
            response.stores.flatMap(\.lines).map(\.promoApplied?.id)
        )
    }

    // MARK: - Account, favorites, lists

    func testDeviceAuth() throws {
        let auth = try decode(DeviceAuthResponse.self, "auth_device")
        XCTAssertEqual(auth.userId, "49412b12-34fd-4f62-9ada-bb290fa83881")
        XCTAssertTrue(auth.token.hasPrefix(auth.userId + "."))
    }

    func testMe() throws {
        let me = try decode(UserProfile.self, "me")
        XCTAssertNil(me.homeCity)
        XCTAssertEqual(me.radiusKm, 10)
        XCTAssertEqual(me.channels, [.store, .online])
        let patched = try decode(UserProfile.self, "me_patched")
        XCTAssertEqual(patched.homeCity, "תל אביב - יפו")
        XCTAssertEqual(patched.radiusKm, 15)
        XCTAssertEqual(patched.clubChains, [3])
        XCTAssertEqual(patched.channels, [.store])
    }

    func testFavorites() throws {
        let favorites = try decode([Favorite].self, "favorites")
        XCTAssertEqual(favorites.count, 2)
        XCTAssertNil(favorites[0].targetPrice)
        XCTAssertFalse(favorites[0].belowTarget)
        XCTAssertEqual(favorites[1].targetPrice, dec("23.00"))
        XCTAssertEqual(favorites[1].currentMinPrice, dec("22.70"))
        XCTAssertTrue(favorites[1].belowTarget)
        let put = try decode(Favorite.self, "favorite_put")
        XCTAssertEqual(put.barcode, "3046920028004")
    }

    func testLists() throws {
        let lists = try decode([ShoppingListSummary].self, "lists")
        XCTAssertEqual(lists.first?.itemsCount, 6)
        let created = try decode(ShoppingListSummary.self, "list_created")
        XCTAssertEqual(created.itemsCount, 0)
        XCTAssertEqual(created.id, lists.first?.id)
        let detail = try decode(ShoppingListDetail.self, "list_detail")
        XCTAssertEqual(detail.items.count, 6)
        XCTAssertEqual(detail.basketItems.first?.qty, dec("2"))
        let item = try decode(ShoppingListItem.self, "list_item")
        XCTAssertEqual(item.qty, dec("1"))
    }

    // MARK: - Request bodies

    private func jsonObject<T: Encodable>(_ value: T) throws -> [String: Any] {
        let data = try JSONEncoder.eifoZol().encode(value)
        return try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    func testBasketRequestBody() throws {
        let location = LocationQuery(city: "ירושלים", radiusKm: 10, channels: [.store, .online])
        let body = BasketRequestBody(
            items: [BasketItemInput(barcode: "7290000042435", qty: dec("2"))],
            location: location,
            clubChains: [1, 3]
        )
        let json = try jsonObject(body)
        XCTAssertEqual(json["city"] as? String, "ירושלים")
        XCTAssertEqual(json["radius_km"] as? Int, 10)
        XCTAssertEqual(json["channels"] as? [String], ["store", "online"])
        XCTAssertEqual(json["club_chains"] as? [Int], [1, 3])
        let items = try XCTUnwrap(json["items"] as? [[String: Any]])
        XCTAssertEqual(items.first?["qty"] as? String, "2")
        XCTAssertNil(json["lat"])

        let listBody = try jsonObject(BasketRequestBody(items: nil, location: location, clubChains: []))
        XCTAssertNil(listBody["items"])
    }

    func testFavoriteUpdateSendsNull() throws {
        let data = try JSONEncoder.eifoZol().encode(FavoriteUpdate(targetPrice: nil))
        XCTAssertEqual(String(data: data, encoding: .utf8), #"{"target_price":null}"#)
        let priced = try jsonObject(FavoriteUpdate(targetPrice: dec("9.9")))
        XCTAssertEqual(priced["target_price"] as? String, "9.90")
    }

    func testLocationQueryItems() {
        let query = LocationQuery(
            coordinate: Coordinate(latitude: 31.7838, longitude: 35.2205),
            city: "ירושלים",
            radiusKm: 7.5,
            channels: [.online, .store]
        )
        let items = Dictionary(uniqueKeysWithValues: query.queryItems.map { ($0.name, $0.value ?? "") })
        XCTAssertEqual(items["lat"], "31.783800")
        XCTAssertEqual(items["lon"], "35.220500")
        XCTAssertNil(items["city"], "lat/lon wins over city")
        XCTAssertEqual(items["radius_km"], "7.5")
        XCTAssertEqual(items["channels"], "store,online")
    }
}
