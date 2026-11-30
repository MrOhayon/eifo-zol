// PriceTag.swift — yellow shelf-tag price and inline price text.
//
// PUBLIC API
//   PriceTag(price: Decimal,
//            originalPrice: Decimal? = nil,   // shown struck through when > price
//            isClub: Bool = false,            // ink band "מחיר מועדון" on top
//            unitPrice: Decimal? = nil,       // per kg / liter, from the API `unit_price`
//            unitName: String? = nil,         // "ק״ג" / "ליטר" (PriceUnit.name); unitPrice is hidden without it
//            size: PriceTag.Size = .regular)  // .compact (list rows), .regular, .large (product hero)
//
//   PriceText(_ price: Decimal, originalPrice: Decimal? = nil,
//             font: Font = Theme.Typography.priceSmall, color: Color = Theme.Colors.ink)
//     Inline "₪12.50" (no tag), optional struck-through original after it.
//
//   Examples:
//     PriceTag(price: storePrice.bestPublicPrice, originalPrice: storePrice.price, size: .compact)
//     PriceTag(price: clubPrice, originalPrice: storePrice.price, isClub: true)
//     PriceTag(price: p, unitPrice: unit, unitName: Theme.unitName(forUnitType: product.unitType), size: .large)
//     PriceText(line.lineTotal)
//
// Layout: the digits are always laid out left-to-right ("₪12.90", contract format) even
// inside the RTL app. The band ("מבצע" in red when originalPrice > price, "מחיר מועדון"
// in ink when isClub) spans the tag's full width. One VoiceOver element, Hebrew label,
// e.g. "מחיר מועדון, 9 שקלים ו־90 אגורות, במקום 12 שקלים ו־50 אגורות".

import SwiftUI

struct PriceTag: View {
    enum Size {
        case compact
        case regular
        case large
    }

    private let price: Decimal
    private let originalPrice: Decimal?
    private let isClub: Bool
    private let unitPrice: Decimal?
    private let unitName: String?
    private let size: Size

    init(
        price: Decimal,
        originalPrice: Decimal? = nil,
        isClub: Bool = false,
        unitPrice: Decimal? = nil,
        unitName: String? = nil,
        size: Size = .regular
    ) {
        self.price = price
        self.originalPrice = originalPrice
        self.isClub = isClub
        self.unitPrice = unitPrice
        self.unitName = unitName
        self.size = size
    }

    @ScaledMetric(relativeTo: .body) private var paddingScale: CGFloat = 1

    /// Original price only when it is really higher than the shown price.
    private var shownOriginal: Decimal? {
        guard let originalPrice, originalPrice > price else { return nil }
        return originalPrice
    }

    private var bandText: String? {
        if isClub { return "מחיר מועדון" }
        if shownOriginal != nil { return "מבצע" }
        return nil
    }

    private var bandFill: Color {
        isClub ? Theme.Colors.clubFill : Theme.Colors.sale
    }

    private var bandForeground: Color {
        isClub ? Theme.Colors.accent : Theme.Colors.onSale
    }

    private var horizontalPadding: CGFloat {
        switch size {
        case .compact: return 8 * paddingScale
        case .regular: return 10 * paddingScale
        case .large: return 14 * paddingScale
        }
    }

    private var verticalPadding: CGFloat {
        switch size {
        case .compact: return 4 * paddingScale
        case .regular: return 6 * paddingScale
        case .large: return 10 * paddingScale
        }
    }

    private var symbolFont: Font {
        switch size {
        case .compact: return Font.system(.caption, design: .default, weight: .bold)
        case .regular: return Font.system(.subheadline, design: .default, weight: .bold)
        case .large: return Font.system(.title3, design: .default, weight: .bold)
        }
    }

    private var shekelFont: Font {
        switch size {
        case .compact: return Font.system(.title3, design: .default, weight: .heavy).monospacedDigit()
        case .regular: return Font.system(.title, design: .default, weight: .heavy).monospacedDigit()
        case .large: return Font.system(.largeTitle, design: .default, weight: .black).monospacedDigit()
        }
    }

    private var agorotFont: Font {
        switch size {
        case .compact: return Font.system(.footnote, design: .default, weight: .heavy).monospacedDigit()
        case .regular: return Font.system(.headline, design: .default, weight: .heavy).monospacedDigit()
        case .large: return Font.system(.title2, design: .default, weight: .heavy).monospacedDigit()
        }
    }

    private var captionFont: Font {
        switch size {
        case .compact: return Font.system(.caption2, design: .default, weight: .medium).monospacedDigit()
        case .regular: return Font.system(.caption, design: .default, weight: .medium).monospacedDigit()
        case .large: return Font.system(.subheadline, design: .default, weight: .medium).monospacedDigit()
        }
    }

    private var bandFont: Font {
        switch size {
        case .compact: return Font.system(.caption2, design: .default, weight: .bold)
        case .regular: return Font.system(.caption, design: .default, weight: .bold)
        case .large: return Font.system(.subheadline, design: .default, weight: .bold)
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            if let bandText {
                Text(bandText)
                    .font(bandFont)
                    .foregroundStyle(bandForeground)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                    .padding(.horizontal, horizontalPadding)
                    .padding(.vertical, 2 * paddingScale)
                    .frame(maxWidth: .infinity)
                    .background(bandFill)
            }

            VStack(alignment: .center, spacing: 1) {
                if let shownOriginal {
                    Text(Theme.priceString(shownOriginal))
                        .font(captionFont)
                        .foregroundStyle(Theme.Colors.tagInk.opacity(0.75))
                        .strikethrough(true, color: Theme.Colors.tagInk.opacity(0.75))
                        .lineLimit(1)
                }

                digits

                if let unitPrice, let unitName = shownUnitName {
                    Text(Theme.priceString(unitPrice) + " ל" + unitName)
                        .font(captionFont)
                        .foregroundStyle(Theme.Colors.tagInk.opacity(0.8))
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                }
            }
            .padding(.horizontal, horizontalPadding)
            .padding(.vertical, verticalPadding)
            .frame(maxWidth: .infinity)
        }
        .background(Theme.Colors.tag)
        .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.tag, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.tag, style: .continuous)
                .strokeBorder(Theme.Colors.tagEdge, lineWidth: Theme.Metrics.hairline)
        )
        .fixedSize()
        .dynamicTypeSize(...DynamicTypeSize.accessibility3)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText)
    }

    /// "₪" small, shekels big, ".90" medium; always left-to-right.
    private var digits: some View {
        let parts = Theme.shekelParts(price)
        let agorot = parts.agorot < 10 ? "0\(parts.agorot)" : "\(parts.agorot)"
        return HStack(alignment: .firstTextBaseline, spacing: 1) {
            Text("₪")
                .font(symbolFont)
            Text(Theme.wholeShekelString(parts.shekels))
                .font(shekelFont)
            Text("." + agorot)
                .font(agorotFont)
        }
        .foregroundStyle(Theme.Colors.tagInk)
        .lineLimit(1)
        .environment(\.layoutDirection, .leftToRight)
    }

    /// The unit-price unit; without one the unit price is not shown (a bare
    /// "ליחידת מידה" figure would be ambiguous).
    private var shownUnitName: String? {
        guard let unitName, !unitName.isEmpty else { return nil }
        return unitName
    }

    private var accessibilityText: String {
        var parts: [String] = []
        if let bandText { parts.append(bandText) }
        parts.append(Theme.priceAccessibilityLabel(price))
        if let shownOriginal {
            parts.append("במקום " + Theme.priceAccessibilityLabel(shownOriginal))
        }
        if let unitPrice, let unit = shownUnitName {
            parts.append(Theme.priceAccessibilityLabel(unitPrice) + " ל" + unit)
        }
        return parts.joined(separator: ", ")
    }
}

struct PriceText: View {
    private let price: Decimal
    private let originalPrice: Decimal?
    private let font: Font
    private let color: Color

    init(
        _ price: Decimal,
        originalPrice: Decimal? = nil,
        font: Font = Theme.Typography.priceSmall,
        color: Color = Theme.Colors.ink
    ) {
        self.price = price
        self.originalPrice = originalPrice
        self.font = font
        self.color = color
    }

    private var shownOriginal: Decimal? {
        guard let originalPrice, originalPrice > price else { return nil }
        return originalPrice
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.xs) {
            Text(Theme.priceString(price))
                .font(font)
                .foregroundStyle(color)
            if let shownOriginal {
                Text(Theme.priceString(shownOriginal))
                    .font(Theme.Typography.caption.monospacedDigit())
                    .foregroundStyle(Theme.Colors.muted)
                    .strikethrough(true, color: Theme.Colors.muted)
            }
        }
        .lineLimit(1)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText)
    }

    private var accessibilityText: String {
        var text = Theme.priceAccessibilityLabel(price)
        if let shownOriginal {
            text += ", במקום " + Theme.priceAccessibilityLabel(shownOriginal)
        }
        return text
    }
}

// MARK: - Preview

#Preview("Price tags") {
    ScrollView {
        VStack(alignment: .leading, spacing: Theme.Spacing.l) {
            HStack(alignment: .top, spacing: Theme.Spacing.m) {
                PriceTag(price: Decimal(string: "12.9") ?? 0, size: .compact)
                PriceTag(price: Decimal(string: "9.9") ?? 0, originalPrice: Decimal(string: "12.5"), size: .compact)
                PriceTag(price: Decimal(string: "8.5") ?? 0, isClub: true, size: .compact)
            }
            HStack(alignment: .top, spacing: Theme.Spacing.m) {
                PriceTag(price: Decimal(string: "24") ?? 0)
                PriceTag(
                    price: Decimal(string: "11.9") ?? 0,
                    originalPrice: Decimal(string: "14.5"),
                    isClub: true,
                    unitPrice: Decimal(string: "9.0152"),
                    unitName: "ליטר"
                )
            }
            PriceTag(
                price: Decimal(string: "1249.9") ?? 0,
                originalPrice: Decimal(string: "1399"),
                unitPrice: Decimal(string: "49.996"),
                unitName: "ק״ג",
                size: .large
            )
            PriceText(Decimal(string: "24") ?? 0, originalPrice: Decimal(string: "25.8"))
        }
        .padding(Theme.Spacing.screen)
    }
    .themeScreenBackground()
    .themeHebrewPreview()
}
