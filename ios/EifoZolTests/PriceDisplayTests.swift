import XCTest
@testable import EifoZol

/// Display rules on top of the decoded API models: multi-buy conditions, unit prices and
/// their unit, store distances and directions, and the profile PATCH body.
final class PriceDisplayTests: XCTestCase {
    private let decoder = JSONDecoder.eifoZol()

    private func fixture(_ name: String) throws -> Data {
        let bundle = Bundle(for: PriceDisplayTests.self)
        let url = try XCTUnwrap(
            bundle.url(forResource: name, withExtension: "json", subdirectory: "Fixtures")
                ?? bundle.url(forResource: name, withExtension: "json"),
            "missing fixture \(name).json"
        )
        return try Data(contentsOf: url)
    }

    private func dec(_ text: String) -> Decimal {
        Decimal(string: text, locale: Locale(identifier: "en_US_POSIX"))!
    }

    private func productDetail() throws -> ProductDetail {
        try decoder.decode(ProductDetail.self, from: fixture("product_detail"))
    }

    private func store(_ json: String) throws -> Store {
        try decoder.decode(Store.self, from: Data(json.utf8))
    }

    // MARK: - Multi-buy promotions

    func testMultiBuyBestPriceCarriesItsCondition() throws {
        let detail = try productDetail()
        // Rami Levy: list 22.70, "2ב38" -> 19.00 per unit only when buying 2.
        let rami = try XCTUnwrap(detail.prices.first { $0.store.id == 566 })
        XCTAssertEqual(rami.bestPublicPrice, dec("19.00"))
        XCTAssertEqual(rami.bestPublicPromo?.id, 3803)
        XCTAssertEqual(rami.bestPublicMinQty, dec("2"))
        XCTAssertEqual(rami.singleUnitPrice, dec("22.70"), "one unit costs the list price")
        XCTAssertEqual(rami.unitPrice(matching: rami.bestPublicPrice), dec("190"), "227/kg scaled to 19.00")
        XCTAssertEqual(rami.unitPrice(matching: rami.price), dec("227"))
    }

    func testSingleUnitPromotionHasNoCondition() throws {
        let detail = try productDetail()
        // Yohananof: list 22.90, promo 19.90 from one unit.
        let yohananof = try XCTUnwrap(detail.prices.first { $0.store.id == 807 })
        XCTAssertEqual(yohananof.bestPublicPromo?.id, 8089)
        XCTAssertNil(yohananof.bestPublicMinQty)
        XCTAssertEqual(yohananof.singleUnitPrice, dec("19.90"))
        // Mahsani: no promotion at all.
        let mahsani = try XCTUnwrap(detail.prices.first { $0.store.id == 665 })
        XCTAssertNil(mahsani.bestPublicPromo)
        XCTAssertNil(mahsani.bestPublicMinQty)
        XCTAssertEqual(mahsani.singleUnitPrice, mahsani.price)
    }

    func testCheapestSingleUnitDiffersFromCheapestMultiBuy() throws {
        let detail = try productDetail()
        let cheapestSingle = try XCTUnwrap(detail.prices.min { $0.singleUnitPrice < $1.singleUnitPrice })
        XCTAssertEqual(cheapestSingle.store.id, 807, "Yohananof is cheaper for one unit")
        XCTAssertEqual(detail.prices.map(\.price).min(), dec("22.70"), "list-price minimum used by favorites")
    }

    // MARK: - Unit price unit

    func testPriceUnitFromProductUnitType() {
        XCTAssertEqual(PriceUnit(unitType: "גרם"), .kilogram)
        XCTAssertEqual(PriceUnit(unitType: "קילוגרם"), .kilogram)
        XCTAssertEqual(PriceUnit(unitType: "מיליליטר"), .liter)
        XCTAssertEqual(PriceUnit(unitType: "ליטר"), .liter)
        XCTAssertNil(PriceUnit(unitType: "יחידות"))
        XCTAssertNil(PriceUnit(unitType: "מטרים"))
        XCTAssertNil(PriceUnit(unitType: "ס\"מ"))
        XCTAssertNil(PriceUnit(unitType: ""))
        XCTAssertNil(PriceUnit(unitType: nil))
        XCTAssertEqual(Theme.unitName(forUnitType: "גרם"), "ק״ג")
        XCTAssertNil(Theme.unitName(forUnitType: "יחידות"))
    }

    func testRowUnitWinsOverProductUnitType() throws {
        let json = """
        {"store":{"id":1,"chain_id":1,"channel":"store"},"price":"10.00","unit_price":"20.0000",
         "unit_price_unit":"l","promotions":[],"best_public_price":"10.00"}
        """
        let row = try decoder.decode(StorePrice.self, from: Data(json.utf8))
        XCTAssertEqual(row.priceUnit(productUnitType: "גרם"), .liter)
        let legacy = try XCTUnwrap(try productDetail().prices.first)
        XCTAssertEqual(legacy.priceUnit(productUnitType: "גרם"), .kilogram)
        XCTAssertNil(legacy.priceUnit(productUnitType: "יחידות"), "no label -> unit price hidden")
        XCTAssertEqual(PriceFormatter.unitPrice(dec("9.5"), unit: .liter), "₪9.50 לליטר")
    }

    // MARK: - Distance

    func testCityLevelDistancesAreApproximate() throws {
        let sameCity = try store(#"{"id":1,"chain_id":1,"channel":"store","lat":31.78,"lon":35.22,"distance_km":0.0}"#)
        XCTAssertFalse(sameCity.hasPreciseLocation)
        XCTAssertNil(sameCity.distanceText, "0 km to the city centre says nothing")
        let farCity = try store(#"{"id":2,"chain_id":1,"channel":"store","lat":31.78,"lon":35.22,"geom_source":"city","distance_km":12.3}"#)
        XCTAssertEqual(farCity.distanceText, "כ־12 ק״מ")
        let precise = try store(#"{"id":3,"chain_id":1,"channel":"store","lat":31.78,"lon":35.22,"geom_source":"address","distance_km":0.0}"#)
        XCTAssertTrue(precise.hasPreciseLocation)
        XCTAssertEqual(precise.distanceText, "0 מ׳", "no fake 10 m clamp")
        XCTAssertEqual(DistanceFormatter.string(km: 0.348), "350 מ׳")
        let online = try store(#"{"id":4,"chain_id":1,"channel":"online","distance_km":3.0}"#)
        XCTAssertNil(online.distanceText)
    }

    // MARK: - Directions

    func testDirectionsUseAddressForCityLevelGeom() throws {
        let rami = try XCTUnwrap(try productDetail().prices.first { $0.store.id == 566 }).store
        XCTAssertNotNil(rami.coordinate)
        XCTAssertEqual(BasketDirections.destination(for: rami), "האומן,15, ירושלים")
        let url = try XCTUnwrap(BasketDirections.mapsURL(for: rami))
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        XCTAssertEqual(items.first { $0.name == "daddr" }?.value, "האומן,15, ירושלים")

        let geocoded = try store(#"{"id":5,"chain_id":1,"channel":"store","address":"יפו 1","city":"ירושלים","lat":31.781,"lon":35.2175,"geom_source":"address"}"#)
        XCTAssertEqual(BasketDirections.destination(for: geocoded), "31.781000,35.217500")

        let noAddress = try store(#"{"id":6,"chain_id":1,"channel":"store","city":"ירושלים","lat":31.783812,"lon":35.220469,"geom_source":"city"}"#)
        XCTAssertEqual(BasketDirections.destination(for: noAddress), "31.783812,35.220469")

        let online = try XCTUnwrap(try productDetail().prices.first { $0.store.id == 707 }).store
        XCTAssertNil(BasketDirections.mapsURL(for: online))
    }

    // MARK: - Profile PATCH

    private func jsonObject<T: Encodable>(_ value: T) throws -> [String: Any] {
        let data = try JSONEncoder.eifoZol().encode(value)
        return try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    func testClearedCityIsSentAsNull() throws {
        let cleared = try jsonObject(UserProfileUpdate(radiusKm: 10, channels: [.store], clearsHomeCity: true))
        XCTAssertTrue(cleared.keys.contains("home_city"))
        XCTAssertTrue(cleared["home_city"] is NSNull)
        XCTAssertEqual(cleared["radius_km"] as? Int, 10)

        let city = try jsonObject(UserProfileUpdate(homeCity: "ירושלים", clearsHomeCity: true))
        XCTAssertEqual(city["home_city"] as? String, "ירושלים")

        let partial = try jsonObject(UserProfileUpdate(radiusKm: 5))
        XCTAssertFalse(partial.keys.contains("home_city"), "without the flag a nil city is omitted")
    }
}
