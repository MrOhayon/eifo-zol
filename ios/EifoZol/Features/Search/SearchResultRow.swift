import SwiftUI

/// One search hit: name, manufacturer and size on the leading side, the cheapest price
/// in range (shelf tag) and the price range on the trailing side.
struct SearchResultRow: View {
    let item: SearchItem

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var layout: AnyLayout {
        dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: Theme.Spacing.s))
            : AnyLayout(HStackLayout(alignment: .center, spacing: Theme.Spacing.m))
    }

    var body: some View {
        layout {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(SearchResultRow.displayName(for: item))
                    .font(Theme.Typography.headline)
                    .foregroundStyle(Theme.Colors.ink)
                    .lineLimit(2)

                if let details = detailsLine {
                    Text(details)
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.muted)
                        .lineLimit(1)
                }

                HStack(spacing: Theme.Spacing.xs) {
                    Text(availabilityText)
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                        .lineLimit(1)
                    if item.isInternalCode {
                        StatusBadge("מוצר של הרשת", tone: .outline)
                    }
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)

            priceColumn
        }
        .padding(.vertical, Theme.Spacing.xs)
        .frame(minHeight: Theme.Metrics.minHitTarget)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var priceColumn: some View {
        if let minPrice = item.minPrice {
            VStack(alignment: .trailing, spacing: Theme.Spacing.xxs) {
                PriceTag(price: minPrice, size: .compact)
                if let maxPrice = item.maxPrice, maxPrice > minPrice {
                    Text(PriceFormatter.range(min: minPrice, max: maxPrice))
                        .font(Theme.Typography.caption.monospacedDigit())
                        .foregroundStyle(Theme.Colors.muted)
                        .lineLimit(1)
                        .environment(\.layoutDirection, .leftToRight)
                        .accessibilityLabel(
                            "טווח מחירים מ־" + Theme.priceAccessibilityLabel(minPrice)
                                + " עד " + Theme.priceAccessibilityLabel(maxPrice)
                        )
                }
            }
            .fixedSize()
        } else {
            StatusBadge("אין מחיר באזור", systemImage: "mappin.slash", tone: .outline)
        }
    }

    /// "תנובה · 1 ליטר"
    private var detailsLine: String? {
        var parts: [String] = []
        if let manufacturer = item.manufacturer?.trimmingCharacters(in: .whitespacesAndNewlines),
           !manufacturer.isEmpty {
            parts.append(manufacturer)
        }
        if let size = SearchResultRow.sizeText(unitQty: item.unitQty, unitType: item.unitType) {
            parts.append(size)
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private var availabilityText: String {
        guard item.minPrice != nil else { return "לא נמכר בחנויות באזור שבחרת" }
        switch item.storeCount {
        case ...0: return "יש מחיר באזור"
        case 1: return "נמכר בחנות אחת"
        default: return "נמכר ב־\(item.storeCount) חנויות"
        }
    }

    // MARK: - Shared formatting (also used by the product screen)

    /// Product name, or its code when the chain published no name.
    static func displayName(for item: SearchItem) -> String {
        let name = item.nameHe.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? "מוצר " + ProductCodeFormatting.visibleCode(item.barcode) : name
    }

    /// "1.5 ליטר", "500 גרם"; nil when the size is unknown.
    static func sizeText(unitQty: Decimal?, unitType: String?) -> String? {
        let type = unitType?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard let unitQty, unitQty > 0, !type.isEmpty, type != "לא ידוע" else { return nil }
        return QuantityFormatter.string(unitQty) + " " + type
    }
}

/// Display helpers for product codes (`int:<chain_code>:<ItemCode>` for chain-internal items).
enum ProductCodeFormatting {
    /// The code a shopper would recognise: the barcode itself, or the chain's ItemCode.
    static func visibleCode(_ barcode: String) -> String {
        guard barcode.hasPrefix("int:") else { return barcode }
        let parts = barcode.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count >= 3 else { return barcode }
        return parts[2...].joined(separator: ":")
    }

    static func isInternal(_ barcode: String) -> Bool {
        barcode.hasPrefix("int:")
    }
}
