import SwiftUI

/// One store's price for the product: the store with its best public price tag, a separate
/// club-price row ("מחיר מועדון") when a club deal beats it, the store's promotions, and the
/// unit price and price date.
struct ProductStorePriceRow: View {
    let storePrice: StorePrice
    /// The product's `unit_type`, used to label the per-kg / per-liter unit price.
    let unitType: String?
    let isClubMember: Bool
    let isCheapest: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
            StoreRow(store: storePrice.store) {
                VStack(alignment: .center, spacing: Theme.Spacing.xxs) {
                    PriceTag(
                        price: storePrice.bestPublicPrice,
                        originalPrice: storePrice.price,
                        size: .compact
                    )
                    if let minQty = storePrice.bestPublicMinQty {
                        // A multi-buy per-unit price: say so, and what one unit costs.
                        Text("בקנייה של \(QuantityFormatter.string(minQty))")
                            .font(Theme.Typography.captionEmphasis)
                            .foregroundStyle(Theme.Colors.ink)
                            .lineLimit(1)
                            .fixedSize()
                        Text("יחידה " + PriceFormatter.string(storePrice.singleUnitPrice))
                            .font(Theme.Typography.caption.monospacedDigit())
                            .foregroundStyle(Theme.Colors.muted)
                            .lineLimit(1)
                            .fixedSize()
                    }
                }
            }

            if storePrice.hasClubDeal, let clubPrice = storePrice.bestClubPrice {
                clubRow(clubPrice)
            }

            if !storePrice.promotions.isEmpty {
                VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                    ForEach(storePrice.promotions) { promo in
                        ProductPromoRow(promo: promo)
                    }
                }
            }

            footer
        }
        .padding(.vertical, Theme.Spacing.m)
    }

    private func clubRow(_ clubPrice: Decimal) -> some View {
        let chain = storePrice.store.chainName
        return HStack(alignment: .center, spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text("מחיר מועדון")
                    .font(Theme.Typography.captionEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                Text(isClubMember ? "אתם חברי המועדון של \(chain)" : "לחברי המועדון של \(chain)")
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                    .lineLimit(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            PriceTag(price: clubPrice, originalPrice: storePrice.price, isClub: true, size: .compact)
        }
        .padding(Theme.Spacing.s)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.chip, style: .continuous)
                .fill(Theme.Colors.panel)
        )
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var footer: some View {
        // Per-unit figure of the shown (best public) price, only with a known kg / liter unit.
        let unitText: String? = {
            guard let unit = storePrice.priceUnit(productUnitType: unitType),
                  let value = storePrice.unitPrice(matching: storePrice.bestPublicPrice) else { return nil }
            return PriceFormatter.unitPrice(value, unit: unit)
        }()
        let dateText = storePrice.observedAt.map { "מחיר מ־" + DateFormatting.day($0) }
        if isCheapest || unitText != nil || dateText != nil {
            HStack(spacing: Theme.Spacing.s) {
                if isCheapest {
                    StatusBadge("הכי זול", systemImage: "arrow.down", tone: .tag)
                }
                if let unitText {
                    Text(unitText)
                        .monospacedDigit()
                        .lineLimit(1)
                }
                if let unitText, let dateText, !unitText.isEmpty, !dateText.isEmpty {
                    Text("·")
                        .accessibilityHidden(true)
                }
                if let dateText {
                    Text(dateText)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .font(Theme.Typography.caption)
            .foregroundStyle(Theme.Colors.muted)
        }
    }
}

/// One promotion of a store: description, conditions, validity and a club badge.
struct ProductPromoRow: View {
    let promo: Promo

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
            Image(systemName: "tag.fill")
                .font(Theme.Typography.caption)
                .foregroundStyle(Theme.Colors.sale)
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.xs) {
                    Text(title)
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.ink)
                        .lineLimit(3)
                    if promo.clubOnly {
                        ClubBadge()
                    }
                }
                if let details {
                    Text(details)
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityElement(children: .combine)
    }

    private var title: String {
        let text = promo.description.trimmingCharacters(in: .whitespacesAndNewlines)
        return text.isEmpty ? "מבצע" : text
    }

    /// "בקנייה של 2 ומעלה · ₪12.00 ליחידה · בתוקף עד 31.12.2026"
    private var details: String? {
        var parts: [String] = []
        if promo.minQty > 1 {
            parts.append("בקנייה של \(QuantityFormatter.string(promo.minQty)) ומעלה")
        }
        if let discounted = promo.discountedPrice {
            parts.append(PriceFormatter.string(discounted) + " ליחידה")
        }
        if let validUntil = DateFormatting.validUntil(promo.endsAt) {
            parts.append(validUntil)
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }
}
