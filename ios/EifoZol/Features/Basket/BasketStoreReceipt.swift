import SwiftUI

/// One ranked store of a basket result, drawn as a supermarket receipt:
/// per-line breakdown with the applied promotion, missing items, penalty, total,
/// and a "נווט" button (Apple Maps) or a link to the chain's website for online stores.
struct BasketStoreReceipt: View {
    let rank: Int
    let basket: BasketStore
    let bestScore: Decimal
    let itemsCount: Int
    let names: [String: String]
    let isExpanded: Bool
    let onToggle: () -> Void

    @Environment(\.openURL) private var openURL

    init(
        rank: Int,
        basket: BasketStore,
        bestScore: Decimal,
        itemsCount: Int,
        names: [String: String],
        isExpanded: Bool,
        onToggle: @escaping () -> Void
    ) {
        self.rank = rank
        self.basket = basket
        self.bestScore = bestScore
        self.itemsCount = itemsCount
        self.names = names
        self.isExpanded = isExpanded
        self.onToggle = onToggle
    }

    private var store: Store { basket.store }
    private var isBest: Bool { rank == 1 }
    private var missingCount: Int { basket.missing.count }
    /// Items the request asked for (falls back to what this store reports).
    private var requestedCount: Int { max(itemsCount, basket.availableCount + missingCount) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
            badges

            ReceiptCard(title: store.displayName, subtitle: subtitle, showsBarcode: isBest) {
                if isExpanded {
                    ForEach(basket.lines) { line in
                        lineView(line)
                    }
                    ForEach(basket.missing, id: \.self) { barcode in
                        ReceiptLine(BasketInsights.name(of: barcode, in: names), value: "חסר", tone: .missing)
                    }
                    ReceiptDivider()
                }

                ReceiptLine("מוצרים בסל", value: "\(basket.availableCount) מתוך \(requestedCount)")

                let promoSavings = BasketInsights.promoSavings(of: basket)
                if promoSavings > 0 {
                    ReceiptLine("חיסכון במבצעים", amount: promoSavings, tone: .sale)
                }

                if missingCount > 0 {
                    ReceiptLine(
                        missingCount == 1 ? "קנס דירוג על מוצר חסר" : "קנס דירוג על \(missingCount) מוצרים חסרים",
                        detail: PriceFormatter.string(BasketInsights.penaltyPerItem(of: basket)) + " לכל מוצר · לא נוסף לתשלום",
                        amount: BasketInsights.penaltyTotal(of: basket),
                        tone: .muted
                    )
                }

                ReceiptTotal("סה״כ לתשלום", amount: basket.total)

                if !isBest, basket.score > bestScore {
                    Text(differenceText)
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }

            actions
        }
        .accessibilityElement(children: .contain)
    }

    // MARK: - Pieces

    private var badges: some View {
        HStack(spacing: Theme.Spacing.xs) {
            if isBest {
                StatusBadge("הכי זול", systemImage: "trophy.fill", tone: .tag)
            } else {
                StatusBadge("מקום \(rank)", tone: .neutral)
            }
            if store.isOnline {
                StatusBadge("באתר", systemImage: "shippingbox", tone: .outline)
            }
            if missingCount > 0 {
                StatusBadge(
                    missingCount == 1 ? "חסר מוצר אחד" : "חסרים \(missingCount) מוצרים",
                    systemImage: "exclamationmark.circle",
                    tone: .outline
                )
            } else {
                StatusBadge("כל המוצרים", systemImage: "checkmark.circle", tone: .outline)
            }
            Spacer(minLength: 0)
        }
    }

    @ViewBuilder
    private func lineView(_ line: BasketLine) -> some View {
        let regular = BasketInsights.regularTotal(of: line)
        VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
            ReceiptLine(
                line.nameHe.isEmpty ? BasketInsights.name(of: line.barcode, in: names) : line.nameHe,
                detail: QuantityFormatter.times(line.qty) + " · " + PriceFormatter.string(line.unitPrice) + " ליחידה",
                amount: line.lineTotal,
                originalAmount: regular > line.lineTotal ? regular : nil,
                tone: line.promoApplied == nil ? .normal : .sale
            )
            if let promo = line.promoApplied {
                HStack(spacing: Theme.Spacing.xs) {
                    if promo.clubOnly {
                        ClubBadge()
                    } else {
                        SaleBadge()
                    }
                    if !promo.description.isEmpty {
                        Text(promo.description)
                            .font(Theme.Typography.caption)
                            .foregroundStyle(Theme.Colors.muted)
                            .lineLimit(2)
                    }
                    Spacer(minLength: 0)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    private var actions: some View {
        HStack(spacing: Theme.Spacing.s) {
            Button(action: onToggle) {
                ButtonLabel(
                    title: isExpanded ? "הסתרת הפירוט" : "פירוט (\(basket.lines.count + missingCount))",
                    systemImage: isExpanded ? "chevron.up" : "list.bullet"
                )
            }
            .buttonStyle(.themeSecondaryCompact)
            .accessibilityHint(isExpanded ? "מסתיר את רשימת המוצרים בקבלה" : "מציג את המחיר של כל מוצר בסניף")

            if let directions = BasketDirections.mapsURL(for: store) {
                Button {
                    openURL(directions)
                } label: {
                    ButtonLabel(title: "נווט", systemImage: "arrow.triangle.turn.up.right.diamond.fill")
                }
                .buttonStyle(.themePrimaryCompact)
                .accessibilityHint("פותח ניווט במפות של אפל")
            } else if let website = BasketDirections.websiteURL(for: store) {
                Button {
                    openURL(website)
                } label: {
                    ButtonLabel(title: "לאתר", systemImage: "safari")
                }
                .buttonStyle(.themePrimaryCompact)
                .accessibilityHint("פותח את אתר הקניות של הרשת")
            }
            Spacer(minLength: 0)
        }
    }

    /// "רחוב יפו 1 · ירושלים · 2.4 ק״מ" or "קנייה באתר".
    private var subtitle: String? {
        if store.isOnline { return "קנייה באתר" }
        var parts: [String] = []
        if let address = store.address?.trimmingCharacters(in: .whitespacesAndNewlines), !address.isEmpty {
            parts.append(address)
        }
        if let city = store.city?.trimmingCharacters(in: .whitespacesAndNewlines), !city.isEmpty,
           !(store.address ?? "").contains(city) {
            parts.append(city)
        }
        if let distance = store.distanceText {
            parts.append(distance)
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private var differenceText: String {
        let difference = PriceFormatter.string(basket.score - bestScore)
        if missingCount > 0 {
            return "יקר ב־\(difference) מהמקום הראשון (כולל קנס על מוצרים חסרים)"
        }
        return "יקר ב־\(difference) מהמקום הראשון"
    }
}

/// Apple Maps directions and online-store links for a basket store.
enum BasketDirections {
    private static let posix = Locale(identifier: "en_US_POSIX")

    /// Driving directions in Apple Maps. The destination is, in order:
    /// the coordinates when they are the store's geocoded address (`geom_source` "address");
    /// the address text ("האומן 15, ירושלים"), because a city-level geom is only the city
    /// centre; the city-level coordinates; the city name. nil for online stores and stores
    /// without any location.
    static func mapsURL(for store: Store) -> URL? {
        guard let destination = destination(for: store) else { return nil }
        var components = URLComponents()
        components.scheme = "https"
        components.host = "maps.apple.com"
        components.path = "/"
        components.queryItems = [
            URLQueryItem(name: "daddr", value: destination),
            URLQueryItem(name: "dirflg", value: "d"),
        ]
        return components.url
    }

    /// The `daddr` value of `mapsURL(for:)`.
    static func destination(for store: Store) -> String? {
        guard !store.isOnline else { return nil }
        if store.hasPreciseLocation, let coordinate = store.coordinate {
            return coordinateText(coordinate)
        }
        let address = store.address?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let city = store.city?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !address.isEmpty {
            if city.isEmpty || address.contains(city) {
                return address
            }
            return address + ", " + city
        }
        if let coordinate = store.coordinate {
            return coordinateText(coordinate)
        }
        return city.isEmpty ? nil : city
    }

    private static func coordinateText(_ coordinate: Coordinate) -> String {
        let lat = String(format: "%.6f", locale: posix, coordinate.latitude)
        let lon = String(format: "%.6f", locale: posix, coordinate.longitude)
        return lat + "," + lon
    }

    /// Online stores publish their website in the Address field (data-notes); nil when it is not a URL.
    static func websiteURL(for store: Store) -> URL? {
        guard store.isOnline,
              let raw = store.address?.trimmingCharacters(in: .whitespacesAndNewlines),
              !raw.isEmpty, !raw.contains(" ") else { return nil }
        let lower = raw.lowercased()
        let text = lower.hasPrefix("http://") || lower.hasPrefix("https://") ? raw : "https://" + raw
        guard let url = URL(string: text),
              let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = url.host, host.contains(".") else { return nil }
        return url
    }
}
