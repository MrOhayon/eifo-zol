// StoreRow.swift — one store in a list (chain monogram, names, location, trailing slot).
//
// PUBLIC API
//   StoreRow(chainId: Int, chainName: String, storeName: String,
//            city: String? = nil, address: String? = nil,
//            isOnline: Bool = false, distanceKm: Double? = nil,
//            distanceIsApproximate: Bool = false,           // city-centre location: "כ־12 ק״מ"
//            @ViewBuilder trailing: () -> Trailing)          // e.g. a PriceTag
//   StoreRow(chainId:chainName:storeName:city:address:isOnline:distanceKm:distanceIsApproximate:)   // no trailing
//   StoreRow(store: Store, @ViewBuilder trailing:)    // from the models' `Store`
//   StoreRow(store: Store)                             // no trailing
//
//   Examples:
//     StoreRow(store: storePrice.store) {
//         PriceTag(price: storePrice.bestPublicPrice, originalPrice: storePrice.price, size: .compact)
//     }
//     StoreRow(chainId: 2, chainName: "רמי לוי", storeName: "רמי לוי תלפיות",
//              city: "ירושלים", distanceKm: 2.4)
//
// Plain content, no background and no chevron: put it inside a List row, a Button or a
// NavigationLink. Height is at least 44pt. At accessibility text sizes the trailing slot
// moves below the text. VoiceOver reads it as one element: chain, store, place, distance,
// then the trailing content (e.g. the price tag's label).

import SwiftUI

struct StoreRow<Trailing: View>: View {
    private let chainId: Int
    private let chainName: String
    private let storeName: String
    private let city: String?
    private let address: String?
    private let isOnline: Bool
    private let distanceKm: Double?
    private let distanceIsApproximate: Bool
    private let trailing: Trailing

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(
        chainId: Int,
        chainName: String,
        storeName: String,
        city: String? = nil,
        address: String? = nil,
        isOnline: Bool = false,
        distanceKm: Double? = nil,
        distanceIsApproximate: Bool = false,
        @ViewBuilder trailing: () -> Trailing
    ) {
        self.chainId = chainId
        self.chainName = chainName
        self.storeName = storeName
        self.city = city
        self.address = address
        self.isOnline = isOnline
        self.distanceKm = distanceKm
        self.distanceIsApproximate = distanceIsApproximate
        self.trailing = trailing()
    }

    private var distanceText: String? {
        guard !isOnline else { return nil }
        return DistanceFormatter.string(km: distanceKm, approximate: distanceIsApproximate)
    }

    private var distanceAccessibilityText: String? {
        guard !isOnline else { return nil }
        return DistanceFormatter.accessibilityLabel(km: distanceKm, approximate: distanceIsApproximate)
    }

    /// Store name without a repeated chain prefix ("שופרסל דיל תלפיות" stays as is when
    /// the chain is "שופרסל"; only an exact duplicate of the chain name is hidden).
    private var showsStoreName: Bool {
        let trimmed = storeName.trimmingCharacters(in: .whitespacesAndNewlines)
        return !trimmed.isEmpty && trimmed != chainName
    }

    private var placeText: String? {
        if isOnline { return "קנייה באתר הרשת" }
        let parts = [address, city]
            .compactMap { $0?.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return parts.isEmpty ? nil : parts.joined(separator: ", ")
    }

    private var layout: AnyLayout {
        dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: Theme.Spacing.s))
            : AnyLayout(HStackLayout(alignment: .center, spacing: Theme.Spacing.m))
    }

    var body: some View {
        layout {
            HStack(alignment: .center, spacing: Theme.Spacing.m) {
                ChainBadge(chainId: chainId, name: chainName, style: .monogram)
                    .accessibilityHidden(true)

                VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                    Text(chainName)
                        .font(Theme.Typography.headline)
                        .foregroundStyle(Theme.Colors.ink)
                        .lineLimit(2)

                    if showsStoreName {
                        Text(storeName)
                            .font(Theme.Typography.subheadline)
                            .foregroundStyle(Theme.Colors.ink)
                            .lineLimit(2)
                    }

                    metaLine
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            trailing
        }
        .padding(.vertical, Theme.Spacing.s)
        .frame(minHeight: Theme.Metrics.minHitTarget)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var metaLine: some View {
        let place = placeText
        let distance = distanceText
        if place != nil || distance != nil {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.xs) {
                Image(systemName: isOnline ? "shippingbox" : "mappin.and.ellipse")
                    .imageScale(.small)
                    .accessibilityHidden(true)
                if let place {
                    Text(place)
                        .lineLimit(2)
                }
                if let distance {
                    if place != nil {
                        Text("·")
                            .accessibilityHidden(true)
                    }
                    Text(distance)
                        .monospacedDigit()
                        .fixedSize()
                        .accessibilityLabel("מרחק " + (distanceAccessibilityText ?? distance))
                }
            }
            .font(Theme.Typography.footnote)
            .foregroundStyle(Theme.Colors.muted)
        }
    }
}

extension StoreRow where Trailing == EmptyView {
    init(
        chainId: Int,
        chainName: String,
        storeName: String,
        city: String? = nil,
        address: String? = nil,
        isOnline: Bool = false,
        distanceKm: Double? = nil,
        distanceIsApproximate: Bool = false
    ) {
        self.init(
            chainId: chainId,
            chainName: chainName,
            storeName: storeName,
            city: city,
            address: address,
            isOnline: isOnline,
            distanceKm: distanceKm,
            distanceIsApproximate: distanceIsApproximate,
            trailing: { EmptyView() }
        )
    }
}

extension StoreRow {
    /// Row for a models `Store` (Core/Models/CatalogModels.swift).
    init(store: Store, @ViewBuilder trailing: () -> Trailing) {
        self.init(
            chainId: store.chainId,
            chainName: store.chainName,
            storeName: store.name,
            city: store.city,
            address: store.address,
            isOnline: store.channel == .online,
            distanceKm: store.distanceKm,
            distanceIsApproximate: !store.hasPreciseLocation,
            trailing: trailing
        )
    }
}

extension StoreRow where Trailing == EmptyView {
    /// Row for a models `Store` without trailing content.
    init(store: Store) {
        self.init(store: store, trailing: { EmptyView() })
    }
}

// MARK: - Preview

#Preview("Store rows") {
    List {
        StoreRow(
            chainId: 2,
            chainName: "רמי לוי",
            storeName: "רמי לוי תלפיות",
            city: "ירושלים",
            address: "האומן 12",
            distanceKm: 2.43
        ) {
            PriceTag(price: Decimal(string: "9.9") ?? 0, originalPrice: Decimal(string: "12.5"), size: .compact)
        }
        StoreRow(
            chainId: 1,
            chainName: "שופרסל",
            storeName: "שופרסל אונליין",
            isOnline: true
        ) {
            PriceTag(price: Decimal(string: "11.9") ?? 0, isClub: true, size: .compact)
        }
        StoreRow(
            chainId: 5,
            chainName: "יינות ביתן וקרפור",
            storeName: "קרפור מרקט רחוב ארוך מאוד בשם שדרות יהודית ושמעון",
            city: "תל אביב - יפו",
            distanceKm: 0.35
        )
    }
    .listStyle(.plain)
    .themeHebrewPreview()
}
