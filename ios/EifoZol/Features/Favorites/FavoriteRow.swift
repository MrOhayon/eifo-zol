import SwiftUI

/// One favorite: name, target price, "מתחת ליעד" badge and the current minimum price tag.
struct FavoriteRow: View {
    let favorite: Favorite

    private var title: String {
        favorite.nameHe.isEmpty ? favorite.barcode : favorite.nameHe
    }

    private var targetText: String {
        if let target = favorite.targetPrice {
            return "מחיר יעד: " + PriceFormatter.string(target)
        }
        return "ללא מחיר יעד"
    }

    var body: some View {
        HStack(alignment: .center, spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(title)
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)

                Text(targetText)
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)

                if favorite.belowTarget {
                    StatusBadge("מתחת ליעד", systemImage: "arrow.down", tone: .success)
                        .padding(.top, Theme.Spacing.xxs)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            VStack(alignment: .trailing, spacing: Theme.Spacing.xxs) {
                if let price = favorite.currentMinPrice {
                    PriceTag(price: price, size: .compact)
                    Text("המחיר הנמוך כעת")
                        .font(Theme.Typography.caption)
                        .foregroundStyle(Theme.Colors.muted)
                } else {
                    Text("אין מחיר כרגע")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .fixedSize(horizontal: true, vertical: false)
        }
        .padding(.vertical, Theme.Spacing.xs)
        .frame(minHeight: Theme.Metrics.minHitTarget)
        .accessibilityElement(children: .combine)
        .accessibilityHint("פתיחת מסך המוצר")
    }
}

#Preview("Favorite rows") {
    List {
        FavoriteRow(favorite: Favorite(
            barcode: "7290017023212",
            nameHe: "חלב תנובה 3% בקרטון 1 ליטר",
            targetPrice: Decimal(string: "6.50"),
            currentMinPrice: Decimal(string: "6.20"),
            belowTarget: true
        ))
        FavoriteRow(favorite: Favorite(
            barcode: "7290000066318",
            nameHe: "קפה נמס עלית 200 גרם",
            targetPrice: nil,
            currentMinPrice: Decimal(string: "24.90"),
            belowTarget: false
        ))
        FavoriteRow(favorite: Favorite(
            barcode: "int:7290027600007:123",
            nameHe: "",
            targetPrice: Decimal(string: "10"),
            currentMinPrice: nil,
            belowTarget: false
        ))
    }
    .themeHebrewPreview()
}
